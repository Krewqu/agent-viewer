"""Main GUI – Tkinter-based control panel for the Agent Viewer."""

from __future__ import annotations

import logging
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from typing import Optional

from PIL import ImageTk

from .analyzer import (
    BaseAnalyzer,
    Analyzer,
    AnalysisResult,
    DEFAULT_SYSTEM_PROMPT,
    create_analyzer,
    PROVIDERS,
)
from .capture import Region, capture_region, image_to_base64
from .controls import ActionResult
from .orchestrator import AgentOrchestrator, AgentMode, AgentState, StepRecord
from .region_selector import select_region_blocking

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Colour palette
# ---------------------------------------------------------------------------
BG = "#1e1e2e"
BG_SECONDARY = "#282840"
FG = "#cdd6f4"
FG_DIM = "#6c7086"
ACCENT = "#89b4fa"
SUCCESS = "#a6e3a1"
WARNING = "#f9e2af"
ERROR = "#f38ba8"
BUTTON_BG = "#45475a"


class AgentViewerApp:
    """Main application window."""

    TICK_MS = 500  # how often to call orchestrator.tick()

    def __init__(self, config: dict, system_prompt: str = ""):
        self.config = config
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT

        self.region: Optional[Region] = None
        self.analyzer: Optional[BaseAnalyzer] = None
        self.orchestrator: Optional[AgentOrchestrator] = None
        self._tick_in_progress = False

        self._build_ui()

    # -----------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------

    def _build_ui(self) -> None:
        self.root = tk.Tk()
        self.root.title("Agent Viewer")
        self.root.geometry("900x720")
        self.root.configure(bg=BG)
        self.root.minsize(760, 560)

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=FG, font=("Segoe UI", 10))
        style.configure("Header.TLabel", background=BG, foreground=ACCENT, font=("Segoe UI", 13, "bold"))
        style.configure("TButton", background=BUTTON_BG, foreground=FG, font=("Segoe UI", 10))
        style.map("TButton", background=[("active", ACCENT)])
        style.configure("Accent.TButton", background=ACCENT, foreground="#1e1e2e", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", SUCCESS)])

        # --- Top bar ---
        top = ttk.Frame(self.root)
        top.pack(fill=tk.X, padx=10, pady=(10, 5))

        ttk.Label(top, text="Agent Viewer", style="Header.TLabel").pack(side=tk.LEFT)

        self.status_var = tk.StringVar(value="IDLE")
        self.status_label = ttk.Label(top, textvariable=self.status_var, foreground=FG_DIM)
        self.status_label.pack(side=tk.RIGHT, padx=(0, 10))
        ttk.Label(top, text="Status:", foreground=FG_DIM).pack(side=tk.RIGHT)

        # --- Region bar ---
        region_frame = ttk.Frame(self.root)
        region_frame.pack(fill=tk.X, padx=10, pady=5)

        self.region_var = tk.StringVar(value="No region selected")
        ttk.Label(region_frame, text="Capture Region:").pack(side=tk.LEFT)
        ttk.Label(region_frame, textvariable=self.region_var, foreground=ACCENT).pack(side=tk.LEFT, padx=(5, 10))
        ttk.Button(region_frame, text="Select Region", command=self._select_region).pack(side=tk.LEFT, padx=2)
        ttk.Button(region_frame, text="Full Screen", command=self._select_full_screen).pack(side=tk.LEFT, padx=2)
        ttk.Button(region_frame, text="Preview", command=self._preview_region).pack(side=tk.LEFT, padx=2)

        # --- Mode / controls bar ---
        ctrl_frame = ttk.Frame(self.root)
        ctrl_frame.pack(fill=tk.X, padx=10, pady=5)

        ttk.Label(ctrl_frame, text="Provider:").pack(side=tk.LEFT)
        self.provider_var = tk.StringVar(value=self.config.get("provider", "anthropic"))
        provider_combo = ttk.Combobox(
            ctrl_frame,
            textvariable=self.provider_var,
            values=list(PROVIDERS.keys()),
            state="readonly",
            width=12,
        )
        provider_combo.pack(side=tk.LEFT, padx=(5, 15))

        ttk.Label(ctrl_frame, text="Mode:").pack(side=tk.LEFT)
        self.mode_var = tk.StringVar(value=AgentMode.STEP_BY_STEP.value)
        mode_combo = ttk.Combobox(
            ctrl_frame,
            textvariable=self.mode_var,
            values=[m.value for m in AgentMode],
            state="readonly",
            width=16,
        )
        mode_combo.pack(side=tk.LEFT, padx=(5, 15))

        self.start_btn = ttk.Button(ctrl_frame, text="▶ Start", style="Accent.TButton", command=self._start_agent)
        self.start_btn.pack(side=tk.LEFT, padx=2)

        self.pause_btn = ttk.Button(ctrl_frame, text="⏸ Pause", command=self._pause_agent, state=tk.DISABLED)
        self.pause_btn.pack(side=tk.LEFT, padx=2)

        self.stop_btn = ttk.Button(ctrl_frame, text="⏹ Stop", command=self._stop_agent, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT, padx=2)

        ttk.Button(ctrl_frame, text="📷 Single Capture", command=self._single_capture).pack(side=tk.LEFT, padx=(15, 2))

        # --- Main content: paned window with preview + log ---
        paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # Preview / analysis area
        analysis_frame = ttk.Frame(paned)
        paned.add(analysis_frame, weight=1)

        self.analysis_text = scrolledtext.ScrolledText(
            analysis_frame,
            bg=BG_SECONDARY,
            fg=FG,
            font=("Cascadia Code", 10),
            insertbackground=FG,
            wrap=tk.WORD,
            height=12,
            state=tk.DISABLED,
            relief=tk.FLAT,
            borderwidth=1,
        )
        self.analysis_text.pack(fill=tk.BOTH, expand=True)

        # Log area
        log_frame = ttk.Frame(paned)
        paned.add(log_frame, weight=1)

        log_header = ttk.Frame(log_frame)
        log_header.pack(fill=tk.X)
        ttk.Label(log_header, text="Log", foreground=FG_DIM).pack(side=tk.LEFT)
        ttk.Button(log_header, text="Clear", command=self._clear_log).pack(side=tk.RIGHT)

        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            bg=BG_SECONDARY,
            fg=FG_DIM,
            font=("Cascadia Code", 9),
            insertbackground=FG,
            wrap=tk.WORD,
            height=8,
            state=tk.DISABLED,
            relief=tk.FLAT,
            borderwidth=1,
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)

        # --- Bottom: approval / input bar ---
        self.approval_frame = ttk.Frame(self.root)
        self.approval_frame.pack(fill=tk.X, padx=10, pady=(0, 10))

        self.input_var = tk.StringVar()
        self.input_entry = ttk.Entry(self.approval_frame, textvariable=self.input_var, font=("Segoe UI", 10))
        self.input_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.input_entry.bind("<Return>", lambda e: self._send_input())

        self.approve_btn = ttk.Button(
            self.approval_frame, text="✓ Approve", style="Accent.TButton",
            command=self._approve, state=tk.DISABLED,
        )
        self.approve_btn.pack(side=tk.LEFT, padx=2)

        self.reject_btn = ttk.Button(
            self.approval_frame, text="✗ Reject",
            command=self._reject, state=tk.DISABLED,
        )
        self.reject_btn.pack(side=tk.LEFT, padx=2)

        self.send_btn = ttk.Button(
            self.approval_frame, text="Send",
            command=self._send_input, state=tk.DISABLED,
        )
        self.send_btn.pack(side=tk.LEFT, padx=2)

    # -----------------------------------------------------------------
    # Region selection
    # -----------------------------------------------------------------

    def _select_region(self) -> None:
        self.root.withdraw()
        time.sleep(0.3)  # let the window hide

        def _do():
            region = select_region_blocking()
            self.root.after(0, lambda: self._region_selected(region))

        threading.Thread(target=_do, daemon=True).start()

    def _region_selected(self, region: Optional[Region]) -> None:
        self.root.deiconify()
        if region:
            self.region = region
            self.region_var.set(str(region))
            self._log(f"Region selected: {region}")
        else:
            self._log("Region selection cancelled.")

    def _select_full_screen(self) -> None:
        from .capture import get_full_screen_region

        self.region = get_full_screen_region()
        self.region_var.set(str(self.region))
        self._log(f"Full screen region: {self.region}")

    def _preview_region(self) -> None:
        if self.region is None:
            messagebox.showwarning("No Region", "Select a capture region first.")
            return
        img = capture_region(self.region)
        # Show in a popup
        preview = tk.Toplevel(self.root)
        preview.title("Region Preview")
        preview.configure(bg=BG)
        # Scale to fit
        max_w, max_h = 800, 600
        w, h = img.size
        if w > max_w or h > max_h:
            ratio = min(max_w / w, max_h / h)
            img = img.resize((int(w * ratio), int(h * ratio)))
        photo = ImageTk.PhotoImage(img)
        label = tk.Label(preview, image=photo, bg=BG)
        label.image = photo  # prevent GC
        label.pack(padx=5, pady=5)

    # -----------------------------------------------------------------
    # Analyzer factory
    # -----------------------------------------------------------------

    def _create_analyzer(self) -> BaseAnalyzer:
        """Create an analyzer for the currently selected provider."""
        provider = self.provider_var.get()
        kwargs: dict = {"model": self.config.get("model", "")}

        if provider == "anthropic":
            kwargs["api_key"] = self.config.get("api_key", "")
            if not kwargs["api_key"]:
                raise ValueError("No Anthropic API key configured.")
        elif provider == "openai":
            kwargs["api_key"] = self.config.get("openai_api_key", "") or self.config.get("api_key", "")
            base_url = self.config.get("openai_base_url", "")
            if base_url:
                kwargs["base_url"] = base_url
            if not kwargs.get("model"):
                kwargs["model"] = "gpt-4o"
        elif provider == "vscode-lm":
            kwargs["endpoint"] = self.config.get("vscode_lm_endpoint", "http://127.0.0.1:23119/v1")

        self._log(f"Using provider: {provider}")
        return create_analyzer(provider, system_prompt=self.system_prompt, **kwargs)

    # -----------------------------------------------------------------
    # Agent lifecycle
    # -----------------------------------------------------------------

    def _start_agent(self) -> None:
        if self.region is None:
            messagebox.showwarning("No Region", "Please select a capture region first.")
            return

        try:
            self.analyzer = self._create_analyzer()
        except Exception as exc:
            messagebox.showerror("Provider Error", str(exc))
            return

        mode = AgentMode(self.mode_var.get())
        self.orchestrator = AgentOrchestrator(
            analyzer=self.analyzer,
            region=self.region,
            mode=mode,
            confidence_threshold=float(self.config.get("confidence_threshold", 0.70)),
            loop_interval=float(self.config.get("loop_interval", 2.0)),
            max_steps=int(self.config.get("max_steps", 100)),
        )

        # Wire callbacks
        self.orchestrator.on_state_change = self._on_state_change
        self.orchestrator.on_step_complete = self._on_step_complete
        self.orchestrator.on_approval_needed = self._on_approval_needed
        self.orchestrator.on_user_input_needed = self._on_user_input_needed
        self.orchestrator.on_log = self._log

        self.orchestrator.start()
        self.start_btn.configure(state=tk.DISABLED)
        self.pause_btn.configure(state=tk.NORMAL)
        self.stop_btn.configure(state=tk.NORMAL)

        self._schedule_tick()

    def _pause_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.pause()
            self.start_btn.configure(state=tk.NORMAL)
            self.start_btn.configure(text="▶ Resume", command=self._resume_agent)
            self.pause_btn.configure(state=tk.DISABLED)

    def _resume_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.resume()
            self.start_btn.configure(state=tk.DISABLED)
            self.start_btn.configure(text="▶ Start", command=self._start_agent)
            self.pause_btn.configure(state=tk.NORMAL)
            self._schedule_tick()

    def _stop_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.stop()
        self.start_btn.configure(state=tk.NORMAL, text="▶ Start")
        self.start_btn.configure(command=self._start_agent)
        self.pause_btn.configure(state=tk.DISABLED)
        self.stop_btn.configure(state=tk.DISABLED)
        self.approve_btn.configure(state=tk.DISABLED)
        self.reject_btn.configure(state=tk.DISABLED)
        self.send_btn.configure(state=tk.DISABLED)

    def _schedule_tick(self) -> None:
        """Schedule the next orchestrator tick on the main thread."""
        if self.orchestrator and self.orchestrator.is_running:
            # Guard: skip if previous tick is still in progress
            if not self._tick_in_progress:
                self._tick_in_progress = True

                def _bg_tick():
                    try:
                        self.orchestrator.tick()
                    finally:
                        self._tick_in_progress = False

                threading.Thread(target=_bg_tick, daemon=True).start()
            self.root.after(self.TICK_MS, self._schedule_tick)

    # -----------------------------------------------------------------
    # Single capture (no agent loop)
    # -----------------------------------------------------------------

    def _single_capture(self) -> None:
        if self.region is None:
            messagebox.showwarning("No Region", "Select a capture region first.")
            return

        self._log("Performing single capture & analysis\u2026")

        def _run():
            try:
                analyzer = self._create_analyzer()
            except Exception as exc:
                self.root.after(0, lambda: messagebox.showerror("Provider Error", str(exc)))
                return
            img = capture_region(self.region)
            result = analyzer.analyze_screenshot(img)
            self.root.after(0, lambda: self._show_analysis(result))

        threading.Thread(target=_run, daemon=True).start()

    # -----------------------------------------------------------------
    # Orchestrator callbacks
    # -----------------------------------------------------------------

    def _on_state_change(self, state: AgentState, detail: str) -> None:
        self.root.after(0, lambda: self.status_var.set(f"{state.value.upper()} {detail}".strip()))

    def _on_step_complete(self, record: StepRecord) -> None:
        def _update():
            if record.analysis:
                self._show_analysis(record.analysis)
            if record.error:
                self._log(f"ERROR: {record.error}")

        self.root.after(0, _update)

    def _on_approval_needed(self, analysis: AnalysisResult) -> None:
        def _update():
            self._show_analysis(analysis)
            self.approve_btn.configure(state=tk.NORMAL)
            self.reject_btn.configure(state=tk.NORMAL)

        self.root.after(0, _update)

    def _on_user_input_needed(self, question: str) -> None:
        def _update():
            self._show_text(f"🤖 AI ASKS:\n\n{question}\n\nType your answer below and press Send.")
            self.send_btn.configure(state=tk.NORMAL)
            self.input_entry.focus_set()

        self.root.after(0, _update)

    # -----------------------------------------------------------------
    # Approval / input handling
    # -----------------------------------------------------------------

    def _approve(self) -> None:
        self.approve_btn.configure(state=tk.DISABLED)
        self.reject_btn.configure(state=tk.DISABLED)
        if self.orchestrator:
            threading.Thread(target=self.orchestrator.approve_actions, daemon=True).start()

    def _reject(self) -> None:
        self.approve_btn.configure(state=tk.DISABLED)
        self.reject_btn.configure(state=tk.DISABLED)
        if self.orchestrator:
            self.orchestrator.reject_actions("User rejected.")

    def _send_input(self) -> None:
        text = self.input_var.get().strip()
        if not text:
            return
        self.input_var.set("")
        self.send_btn.configure(state=tk.DISABLED)
        if self.orchestrator:
            threading.Thread(
                target=self.orchestrator.provide_user_input,
                args=(text,),
                daemon=True,
            ).start()

    # -----------------------------------------------------------------
    # Display helpers
    # -----------------------------------------------------------------

    def _show_analysis(self, result: AnalysisResult) -> None:
        lines = []
        if result.observation:
            lines.append(f"👁 OBSERVATION:\n{result.observation}\n")
        if result.diagnosis:
            lines.append(f"🔍 DIAGNOSIS:\n{result.diagnosis}\n")
        if result.proposed_actions:
            actions_str = "\n".join(
                f"  {i+1}. [{a.get('action','')}] {a.get('description', '')}"
                for i, a in enumerate(result.proposed_actions)
            )
            lines.append(f"🛠 PROPOSED ACTIONS:\n{actions_str}\n")
        lines.append(f"Confidence: {result.confidence:.0%}")
        if result.needs_user_input:
            lines.append(f"\n❓ {result.user_question}")
        self._show_text("\n".join(lines))

    def _show_text(self, text: str) -> None:
        self.analysis_text.configure(state=tk.NORMAL)
        self.analysis_text.delete("1.0", tk.END)
        self.analysis_text.insert(tk.END, text)
        self.analysis_text.configure(state=tk.DISABLED)

    def _log(self, message: str) -> None:
        def _update():
            self.log_text.configure(state=tk.NORMAL)
            ts = time.strftime("%H:%M:%S")
            self.log_text.insert(tk.END, f"[{ts}] {message}\n")
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)

        if threading.current_thread() is threading.main_thread():
            _update()
        else:
            self.root.after(0, _update)

    def _clear_log(self) -> None:
        self.log_text.configure(state=tk.NORMAL)
        self.log_text.delete("1.0", tk.END)
        self.log_text.configure(state=tk.DISABLED)

    # -----------------------------------------------------------------
    # Run
    # -----------------------------------------------------------------

    def run(self) -> None:
        """Start the Tkinter main loop."""
        self.root.mainloop()

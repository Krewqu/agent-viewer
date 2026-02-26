"""Lightweight HTTP control server for Agent Viewer.

Runs alongside the agent and exposes a REST API so external UIs
(like the VS Code webview panel) can control the agent without Tkinter.

Endpoints
---------
GET  /status          → agent state, region, provider, step count
GET  /screenshot      → current region screenshot as base64 PNG
POST /region          → set capture region {left, top, width, height}
POST /region/full     → set region to full screen
POST /region/select   → launch interactive mouse-drag selector (multi-monitor)
POST /start           → start agent {provider, mode, ...}
POST /stop            → stop agent
POST /pause           → pause agent
POST /resume          → resume agent
POST /approve         → approve proposed actions
POST /reject          → reject proposed actions
POST /input           → send user input text {text}
POST /capture         → single capture & analysis
POST /action          → execute a control action {action, x, y, ...}
POST /auto            → full auto: scan → analyze → execute → verify
GET  /history         → list of step records
GET  /providers       → available providers & current config
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from http.server import HTTPServer, BaseHTTPRequestHandler
from typing import Any, Dict, Optional

from .analyzer import (
    BaseAnalyzer,
    AnalysisResult,
    DEFAULT_SYSTEM_PROMPT,
    create_analyzer,
    PROVIDERS,
)
import mss

from .capture import Region, capture_region, capture_full_screen, get_full_screen_region, image_to_base64
from .controls import execute_action, ActionResult, configure_mouse_safety, get_mouse_safety_config, focus_window as _focus_window, get_active_window_title, list_windows as _list_windows, get_clipboard as _get_clipboard, set_clipboard as _set_clipboard, read_text as _read_text
from .orchestrator import AgentOrchestrator, AgentMode, AgentState, StepRecord
from .region_selector import select_region_blocking

logger = logging.getLogger(__name__)

DEFAULT_PORT = 23120  # one above the bridge port

# Image size sent to the LM – adaptive for wide/ultrawide monitors.
# Small images = faster AI responses, but coordinates are less precise.
_LM_IMAGE_MAX_DEFAULT = (1280, 900)
_LM_IMAGE_MAX_WIDE = (1920, 1080)       # ≥2560px monitors
_LM_IMAGE_MAX_ULTRAWIDE = (2560, 1080)  # ≥3440px monitors (21:9)


def _lm_image_max(region_width: int = 0) -> tuple[int, int]:
    """Choose the LM image max resolution based on the capture region width.

    Wide/ultrawide monitors need higher resolution images so that small
    UI targets (buttons, links) remain large enough in pixel-space for
    the AI to point at them accurately.
    """
    if region_width >= 3400:
        return _LM_IMAGE_MAX_ULTRAWIDE
    if region_width >= 2500:
        return _LM_IMAGE_MAX_WIDE
    return _LM_IMAGE_MAX_DEFAULT

# Allowed CORS origins (localhost only)
_ALLOWED_ORIGINS = {
    "http://127.0.0.1", "http://localhost",
    "https://127.0.0.1", "https://localhost",
    "vscode-webview://",  # VS Code webview panels
}


def _origin_allowed(origin: str | None) -> bool:
    """Check whether an Origin header is from localhost or a VS Code webview."""
    if not origin:
        return True  # same-origin requests (no Origin header)
    # VS Code webview origins look like "vscode-webview://some-random-id"
    if origin.startswith("vscode-webview://"):
        return True
    for prefix in _ALLOWED_ORIGINS:
        if origin == prefix or origin.startswith(prefix + ":") or origin.startswith(prefix + "/"):
            return True
    return False


class AgentControlServer:
    """Manages the agent and exposes an HTTP control API."""

    def __init__(self, config: dict, system_prompt: str = "", port: int = DEFAULT_PORT):
        self.config = config
        self.system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self.port = port

        # Optional auth token – set via AGENT_VIEWER_TOKEN env var or config
        self.auth_token: str = (
            os.environ.get("AGENT_VIEWER_TOKEN", "")
            or config.get("auth_token", "")
        )

        self.region: Optional[Region] = None
        self.analyzer: Optional[BaseAnalyzer] = None
        self.orchestrator: Optional[AgentOrchestrator] = None

        self._log_lines: list[str] = []
        self._last_analysis: Optional[AnalysisResult] = None
        self._auto_steps: list[dict] = []  # results from last /auto run
        self._auto_running: bool = False
        self._httpd: Optional[HTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._agent_thread: Optional[threading.Thread] = None
        self._agent_stop_event = threading.Event()
        self._tick_lock = threading.Lock()

    # ── Public ────────────────────────────────────────────────────────

    def start_server(self) -> None:
        """Start the HTTP control server in a background thread."""
        handler = _make_handler(self)
        self._httpd = HTTPServer(("127.0.0.1", self.port), handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        self._log(f"Control server listening on http://127.0.0.1:{self.port}")

    def stop_server(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd = None

    def run_forever(self) -> None:
        """Start server and block until interrupted."""
        self.start_server()
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            self._log("Shutting down…")
            self.stop_agent()
            self.stop_server()

    # ── Agent control ─────────────────────────────────────────────────

    def set_region(self, left: int, top: int, width: int, height: int) -> Region:
        self.region = Region(left=left, top=top, width=width, height=height)
        self._log(f"Region set: {self.region}")
        return self.region

    def set_full_screen(self) -> Region:
        self.region = get_full_screen_region()
        self._log(f"Full screen: {self.region}")
        return self.region

    def select_region_interactive(self) -> Optional[Region]:
        """Launch the transparent overlay region selector (blocks until done)."""
        self._log("Launching interactive region selector…")
        region = select_region_blocking()
        if region:
            self.region = region
            self._log(f"Region selected interactively: {self.region}")
        else:
            self._log("Region selection cancelled.")
        return region

    def start_agent(self, provider: str = "", mode: str = "step_by_step") -> str:
        if self.region is None:
            return "error:no_region"

        # Validate mode
        try:
            agent_mode = AgentMode(mode)
        except ValueError:
            return f"error:invalid_mode:{mode}"

        # Stop any existing agent first (prevents thread-race)
        self.stop_agent()

        provider = provider or self.config.get("provider", "anthropic")
        try:
            self.analyzer = self._create_analyzer(provider)
        except Exception as e:
            return f"error:{e}"

        self.orchestrator = AgentOrchestrator(
            analyzer=self.analyzer,
            region=self.region,
            mode=agent_mode,
            confidence_threshold=float(self.config.get("confidence_threshold", 0.70)),
            loop_interval=float(self.config.get("loop_interval", 2.0)),
            max_steps=int(self.config.get("max_steps", 100)),
        )
        self.orchestrator.on_log = self._log
        self.orchestrator.on_approval_needed = self._on_approval
        self.orchestrator.on_user_input_needed = self._on_input_needed
        self.orchestrator.on_step_complete = self._on_step_complete
        self.orchestrator.start()

        # Run ticks in a background thread
        self._agent_stop_event.clear()
        self._agent_thread = threading.Thread(target=self._agent_loop, daemon=True)
        self._agent_thread.start()
        return "ok"

    def stop_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.stop()
        # Signal the agent loop thread to exit and wait for it
        self._agent_stop_event.set()
        if self._agent_thread and self._agent_thread.is_alive():
            self._agent_thread.join(timeout=5)
        self._agent_thread = None
        self._log("Agent stopped.")

    def pause_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.pause()

    def resume_agent(self) -> None:
        if self.orchestrator:
            self.orchestrator.resume()
            if self._agent_thread is None or not self._agent_thread.is_alive():
                self._agent_stop_event.clear()
                self._agent_thread = threading.Thread(target=self._agent_loop, daemon=True)
                self._agent_thread.start()

    def approve_actions(self, indices: list[int] | None = None) -> None:
        if self.orchestrator:
            self.orchestrator.approve_actions(indices)

    def reject_actions(self, reason: str = "") -> None:
        if self.orchestrator:
            self.orchestrator.reject_actions(reason)

    def provide_input(self, text: str) -> None:
        if self.orchestrator:
            threading.Thread(
                target=self.orchestrator.provide_user_input,
                args=(text,),
                daemon=True,
            ).start()

    def _convert_coords(self, actions: list, img_w: int, img_h: int, region: Region) -> list:
        """Convert image-pixel coordinates in proposed_actions to absolute screen coords."""
        converted = []
        for act in actions:
            act = dict(act)  # shallow copy
            if "x" in act and "y" in act:
                ix, iy = float(act["x"]), float(act["y"])
                act["x"] = int(region.left + ix * (region.width / img_w))
                act["y"] = int(region.top + iy * (region.height / img_h))
            # drag_to has start/end
            for prefix in ("start_", "end_"):
                xk, yk = f"{prefix}x", f"{prefix}y"
                if xk in act and yk in act:
                    act[xk] = int(region.left + float(act[xk]) * (region.width / img_w))
                    act[yk] = int(region.top + float(act[yk]) * (region.height / img_h))
            converted.append(act)
        return converted

    def verified_click(self, x: int, y: int, button: str = "left",
                       radius: int = 80, settle: float = 0.5) -> dict:
        """Click at (x, y) in screen coords and verify the UI changed.

        Captures a small region around the click point before and after,
        then compares them.  Returns a dict with success + whether the
        UI visibly changed.
        """
        virt = get_full_screen_region()
        # Build a small capture region around the click point
        left = max(x - radius, virt.left)
        top = max(y - radius, virt.top)
        width = min(radius * 2, virt.left + virt.width - left)
        height = min(radius * 2, virt.top + virt.height - top)
        probe = Region(left=left, top=top, width=width, height=height)

        # Before snapshot
        before_img = capture_region(probe)

        # Execute the click
        ar = execute_action("click", x=x, y=y, button=button)
        time.sleep(settle)

        # After snapshot
        after_img = capture_region(probe)

        # Compare: compute per-pixel difference
        import numpy as np  # type: ignore
        b = np.array(before_img, dtype=np.float32)
        a = np.array(after_img, dtype=np.float32)
        diff = np.mean(np.abs(a - b))
        changed = diff > 5.0  # threshold: average pixel change > 5 out of 255

        self._log(
            f"Verified click ({x},{y}): {'UI changed' if changed else 'no change detected'} "
            f"(diff={diff:.1f})"
        )
        return {
            "click_success": ar.success,
            "click_details": ar.details,
            "ui_changed": changed,
            "pixel_diff": round(diff, 2),
        }

    def single_capture(self) -> Optional[AnalysisResult]:
        if self.region is None:
            return None
        provider = self.config.get("provider", "anthropic")
        analyzer = self._create_analyzer(provider)
        img = capture_region(self.region)
        orig_w, orig_h = img.size
        # Downscale for LM speed – coords come back in downscaled-image space
        # Adaptive: wider regions get higher resolution so small targets stay clickable
        from .capture import _downscale
        small = _downscale(img, _lm_image_max(self.region.width))
        sm_w, sm_h = small.size
        region_ctx = (
            f"Image size: {sm_w}x{sm_h} pixels.\n"
            f"All x/y coordinates in proposed_actions MUST be in IMAGE PIXEL coordinates "
            f"(0,0 is top-left of the image, {sm_w-1},{sm_h-1} is bottom-right).\n"
            f"Point at the CENTER of buttons/controls."
        )
        result = analyzer.analyze_screenshot(small, extra_context=region_ctx)
        # Convert image coords → absolute screen coords
        if result.proposed_actions:
            result.proposed_actions = self._convert_coords(
                result.proposed_actions, sm_w, sm_h, self.region
            )
        self._last_analysis = result
        return result

    def smart_scan(self, target_hint: str = "") -> Optional[AnalysisResult]:
        """Two-pass smart scan: capture all monitors, locate the target app, then analyze."""
        provider = self.config.get("provider", "anthropic")

        # ── Pass 1: capture full virtual screen at lower res ──
        self._log("Smart scan: capturing full virtual screen…")
        full_img = capture_full_screen()
        virt = get_full_screen_region()

        locator = self._create_analyzer(provider)
        # Override system prompt for the locator pass
        locator.system_prompt = (
            "You are a screen analysis assistant. The user will show you a screenshot of their "
            "full desktop (possibly spanning multiple monitors).\n"
            "Your task: identify the bounding box of the ENTIRE application window "
            "(including title bar, ribbon, content area, status bar — the full window) "
            "for the user's task.\n\n"
            + (f"The user is looking for: {target_hint}\n\n" if target_hint else "")
            + f"The image you see is {full_img.size[0]}x{full_img.size[1]} pixels.\n"
            f"The full virtual screen spans: left={virt.left}, top={virt.top}, "
            f"width={virt.width}, height={virt.height}.\n"
            f"To convert your image pixel (ix, iy) to screen coords:\n"
            f"  screen_x = {virt.left} + ix * ({virt.width} / {full_img.size[0]})\n"
            f"  screen_y = {virt.top} + iy * ({virt.height} / {full_img.size[1]})\n\n"
            "IMPORTANT: Include the ENTIRE window from top edge to bottom edge, and left edge to right edge. "
            "Do NOT just identify the title bar — include ALL content below it.\n\n"
            "Respond ONLY with a JSON block:\n"
            '```json\n{\n  "app_name": "detected application name",\n'
            '  "region": {"left": <int>, "top": <int>, "width": <int>, "height": <int>},\n'
            '  "description": "brief description of what you see"\n}\n```\n'
            "The region values MUST be in absolute screen pixel coordinates (use the formula above)."
        )
        locate_result = locator.analyze_screenshot(
            full_img,
            user_message=(
                "Find the FULL application window on this desktop screenshot. "
                "Include the entire window from title bar to bottom edge. "
                + (f"I'm looking for: {target_hint}" if target_hint else
                   "Look for the most prominent application (e.g. Power BI, Excel, a browser, etc.).")
            ),
        )

        # Parse the located region from the raw response
        import re as _re
        located_region = None
        json_match = _re.search(r'```json\s*(\{.*?\})\s*```', locate_result.raw_text, _re.DOTALL)
        if not json_match:
            json_match = _re.search(r'\{[^{}]*"region"[^{}]*\{[^{}]*\}[^{}]*\}', locate_result.raw_text, _re.DOTALL)
        if json_match:
            try:
                loc_data = json.loads(json_match.group(1) if json_match.lastindex else json_match.group())
                r = loc_data.get("region", {})
                if all(k in r for k in ("left", "top", "width", "height")):
                    located_region = Region(
                        left=int(r["left"]), top=int(r["top"]),
                        width=int(r["width"]), height=int(r["height"]),
                    )
                    app_name = loc_data.get("app_name", "unknown")
                    self._log(f"Smart scan: found '{app_name}' at {located_region}")
            except (json.JSONDecodeError, ValueError, TypeError) as e:
                self._log(f"Smart scan: failed to parse located region: {e}")

        if located_region is None:
            self._log("Smart scan: could not locate target app, falling back to full screen.")
            located_region = virt

        # Sanity check: snap to full monitor if detected region is too small.
        # The model often only detects the title bar or a portion of the window.
        # We expand proportionally (50-80 % of monitor) instead of snapping to full width.
        with mss.mss() as sct:
            # Find which monitor the CENTER of the detected region is on
            rcx = located_region.left + located_region.width // 2
            rcy = located_region.top + located_region.height // 2
            for mon in sct.monitors[1:]:  # skip virtual
                ml, mt = mon["left"], mon["top"]
                mr, mb = ml + mon["width"], mt + mon["height"]
                if ml <= rcx < mr and mt <= rcy < mb:
                    # Region is on this monitor
                    new_left, new_top = located_region.left, located_region.top
                    new_w, new_h = located_region.width, located_region.height
                    expanded = False

                    # Width expansion: at least 50% of monitor, up to 80%
                    if located_region.width < mon["width"] * 0.6:
                        target_w = max(located_region.width * 2,
                                       int(mon["width"] * 0.5))
                        target_w = min(target_w, int(mon["width"] * 0.8))
                        target_w = max(target_w, located_region.width)
                        new_left = rcx - target_w // 2
                        new_left = max(new_left, ml)
                        new_left = min(new_left, mr - target_w)
                        new_w = target_w
                        self._log(
                            f"Smart scan: width ({located_region.width}px) small "
                            f"for monitor ({mon['width']}px), expanding to {new_w}px."
                        )
                        expanded = True

                    # Height expansion: at least 60% of monitor, up to 85%
                    if located_region.height < mon["height"] * 0.4:
                        target_h = max(located_region.height * 3,
                                       int(mon["height"] * 0.6))
                        target_h = min(target_h, int(mon["height"] * 0.85))
                        target_h = max(target_h, located_region.height)
                        new_h = min(target_h, mb - new_top)
                        self._log(
                            f"Smart scan: height ({located_region.height}px) "
                            f"small for monitor ({mon['height']}px), expanding "
                            f"to {new_h}px."
                        )
                        expanded = True

                    if expanded:
                        located_region = Region(
                            left=new_left, top=new_top,
                            width=new_w, height=new_h,
                        )
                    break

        # Clamp to virtual screen bounds
        located_region = Region(
            left=max(located_region.left, virt.left),
            top=max(located_region.top, virt.top),
            width=min(located_region.width, virt.left + virt.width - max(located_region.left, virt.left)),
            height=min(located_region.height, virt.top + virt.height - max(located_region.top, virt.top)),
        )
        if located_region.width < 50 or located_region.height < 50:
            self._log("Smart scan: detected region too small, using full screen.")
            located_region = virt

        # Update the server's active region
        self.region = located_region

        # ── Pass 2: capture just that region & analyze (downscaled for speed) ──
        self._log(f"Smart scan: re-capturing region {located_region}…")
        focused_img = capture_region(located_region)
        from .capture import _downscale
        small = _downscale(focused_img, _lm_image_max(located_region.width))
        sm_w, sm_h = small.size
        detail_analyzer = self._create_analyzer(provider)
        region_ctx = (
            f"Image size: {sm_w}x{sm_h} pixels.\n"
            f"All x/y coordinates in proposed_actions MUST be in IMAGE PIXEL coordinates "
            f"(0,0 is top-left of the image, {sm_w-1},{sm_h-1} is bottom-right).\n"
            f"Point at the CENTER of buttons/controls."
        )
        result = detail_analyzer.analyze_screenshot(small, extra_context=region_ctx)
        if result.proposed_actions:
            result.proposed_actions = self._convert_coords(
                result.proposed_actions, sm_w, sm_h, located_region
            )
        self._last_analysis = result
        return result

    def auto_act(self, target: str = "", goal: str = "",
                 max_steps: int = 5,
                 confidence_threshold: float = 0.0,
                 max_actions_per_step: int = 3,
                 observe_first: bool = False) -> list[dict]:
        """Full autonomous loop: scan → analyze → execute action(s) → re-verify.

        Policy
        ------
        * **observe_first** – when True the first step is observation-only.
          Default changed to False so callers get immediate action.
        * **confidence_threshold** – actions below this confidence are
          skipped.  Default lowered to 0.40 (the previous 0.65 blocked
          nearly every action from vscode-lm).
        * **max_actions_per_step** – execute up to N actions per step
          before re-capturing.  Raised to 3 so multi-action plans
          (e.g. focus window → click address bar → type URL) work in
          one step.

        Returns a list of step dicts describing what happened.
        """
        self._auto_running = True
        self._auto_steps = []
        steps = self._auto_steps
        conf_thresh = confidence_threshold or float(
            self.config.get("auto_confidence_threshold", 0.40)
        )

        for step_i in range(max_steps):
            # ── Observe ──
            if self.region is None:
                self._log(f"Auto step {step_i+1}: scanning for '{target or 'any app'}'…")
                result = self.smart_scan(target_hint=target)
            else:
                self._log(f"Auto step {step_i+1}: capturing region…")
                result = self.single_capture()

            if result is None:
                steps.append({"step": step_i+1, "error": "capture failed"})
                break

            step_rec: dict = {
                "step": step_i+1,
                "observation": result.observation,
                "diagnosis": result.diagnosis,
                "confidence": result.confidence,
                "actions_proposed": result.proposed_actions,
                "actions_executed": [],
            }

            # ── Check if we need user input ──
            if result.needs_user_input:
                step_rec["needs_user_input"] = True
                step_rec["user_question"] = result.user_question
                steps.append(step_rec)
                break

            # ── Check goal completion (if goal text supplied) ──
            if goal and result.confidence >= 0.9 and not result.proposed_actions:
                step_rec["goal_reached"] = True
                steps.append(step_rec)
                break

            # ── Observe-only first step: never click on step 1 ──
            if observe_first and step_i == 0:
                step_rec["note"] = "observation-only (first step)"
                steps.append(step_rec)
                import time as _time
                _time.sleep(float(self.config.get("auto_settle_secs", 1.0)))
                continue

            # ── No actions proposed ──
            if not result.proposed_actions:
                step_rec["note"] = "no actions proposed"
                steps.append(step_rec)
                break

            # ── Confidence gate ──
            if result.confidence < conf_thresh:
                step_rec["note"] = (
                    f"confidence {result.confidence:.2f} < threshold "
                    f"{conf_thresh:.2f} — actions SKIPPED"
                )
                self._log(f"  ⚠ {step_rec['note']}")
                steps.append(step_rec)
                break  # don't blindly click when unsure

            # ── Execute up to max_actions_per_step actions ──
            executed = 0
            for act in result.proposed_actions:
                if executed >= max_actions_per_step:
                    break
                action_name = act.get("action")
                if not action_name:
                    continue
                kwargs = {k: v for k, v in act.items()
                          if k not in ("action", "description")}
                try:
                    ar = execute_action(action_name, **kwargs)
                    self._log(f"  ✓ {ar.action}: {ar.details}")
                    step_rec["actions_executed"].append({
                        "action": ar.action,
                        "details": ar.details,
                        "success": ar.success,
                    })
                    executed += 1
                except Exception as e:
                    self._log(f"  ✗ {action_name}: {e}")
                    step_rec["actions_executed"].append({
                        "action": action_name, "error": str(e), "success": False,
                    })
                # Small pause between actions
                import time as _time
                _time.sleep(0.3)

            steps.append(step_rec)

            # Wait for UI to settle before next observation
            import time as _time
            _time.sleep(float(self.config.get("auto_settle_secs", 2.0)))

        self._auto_running = False
        return steps

    def get_screenshot_b64(self) -> str:
        if self.region is None:
            self.set_full_screen()
        img = capture_region(self.region)
        return image_to_base64(img, fmt="PNG", max_size=(640, 480))

    def get_status(self) -> dict:
        return {
            "state": self.orchestrator.state.value if self.orchestrator else ("auto" if self._auto_running else "idle"),
            "region": str(self.region) if self.region else None,
            "provider": self.config.get("provider", "anthropic"),
            "mode": self.orchestrator.mode.value if self.orchestrator else self.config.get("mode", "step_by_step"),
            "step": self.orchestrator.step_number if self.orchestrator else 0,
            "running": self.orchestrator.is_running if self.orchestrator else self._auto_running,
            "log": self._log_lines[-30:],  # last 30 lines
            "last_analysis": self._analysis_to_dict(self._last_analysis),
            "auto_steps": self._auto_steps,
            "mouse_safety": get_mouse_safety_config(),
        }

    # ── Internal ──────────────────────────────────────────────────────

    def _create_analyzer(self, provider: str) -> BaseAnalyzer:
        kwargs: dict = {"model": self.config.get("model", "")}
        if provider == "anthropic":
            kwargs["api_key"] = self.config.get("api_key", "")
        elif provider == "openai":
            kwargs["api_key"] = self.config.get("openai_api_key", "") or self.config.get("api_key", "")
            base_url = self.config.get("openai_base_url", "")
            if base_url:
                kwargs["base_url"] = base_url
            if not kwargs.get("model"):
                kwargs["model"] = "gpt-4o"
        elif provider == "vscode-lm":
            kwargs["endpoint"] = self.config.get("vscode_lm_endpoint", "http://127.0.0.1:23119/v1")
        return create_analyzer(provider, system_prompt=self.system_prompt, **kwargs)

    def _agent_loop(self) -> None:
        while (
            not self._agent_stop_event.is_set()
            and self.orchestrator
            and self.orchestrator.is_running
        ):
            if self.orchestrator.state in (AgentState.AWAITING_APPROVAL, AgentState.WAITING_USER_INPUT, AgentState.PAUSED):
                self._agent_stop_event.wait(0.5)
                continue
            with self._tick_lock:
                if self.orchestrator and self.orchestrator.is_running:
                    self.orchestrator.tick()
            self._agent_stop_event.wait(self.orchestrator.loop_interval if self.orchestrator else 1)

    def _on_approval(self, analysis: AnalysisResult) -> None:
        self._last_analysis = analysis
        self._log("Awaiting approval for proposed actions.")

    def _on_input_needed(self, question: str) -> None:
        self._log(f"AI asks: {question}")

    def _on_step_complete(self, record: StepRecord) -> None:
        if record.analysis:
            self._last_analysis = record.analysis

    def _log(self, msg: str) -> None:
        ts = time.strftime("%H:%M:%S")
        line = f"[{ts}] {msg}"
        self._log_lines.append(line)
        if len(self._log_lines) > 200:
            self._log_lines = self._log_lines[-100:]
        logger.info(msg)

    @staticmethod
    def _analysis_to_dict(a: Optional[AnalysisResult]) -> Optional[dict]:
        if a is None:
            return None
        return {
            "observation": a.observation,
            "diagnosis": a.diagnosis,
            "proposed_actions": a.proposed_actions,
            "confidence": a.confidence,
            "needs_user_input": a.needs_user_input,
            "user_question": a.user_question,
            "raw_text": a.raw_text[:2000],
        }


# ═══════════════════════════════════════════════════════════════════════
# HTTP Handler
# ═══════════════════════════════════════════════════════════════════════


def _make_handler(ctrl: AgentControlServer):
    """Create a request handler class bound to the controller."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            logger.debug(format, *args)

        def _check_auth(self) -> bool:
            """Verify origin is localhost + optional Bearer token."""
            origin = self.headers.get("Origin")
            if not _origin_allowed(origin):
                self._json_response({"error": "forbidden: origin not allowed"}, 403)
                return False
            if ctrl.auth_token:
                auth = self.headers.get("Authorization", "")
                if auth != f"Bearer {ctrl.auth_token}":
                    self._json_response({"error": "unauthorized"}, 401)
                    return False
            return True

        def _cors_origin(self) -> str:
            origin = self.headers.get("Origin", "")
            if _origin_allowed(origin) and origin:
                return origin
            return "http://127.0.0.1"

        def _json_response(self, data: Any, code: int = 200):
            body = json.dumps(data, default=str).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", self._cors_origin())
            self.send_header("Vary", "Origin")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", 0))
            if length == 0:
                return {}
            raw = self.rfile.read(length)
            try:
                return json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                return {}

        # ── CORS preflight ────────────────────────────────────────────

        def do_OPTIONS(self):
            origin = self.headers.get("Origin", "")
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin",
                             origin if _origin_allowed(origin) and origin else "http://127.0.0.1")
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()

        # ── GET routes ────────────────────────────────────────────────

        def do_GET(self):
            if not self._check_auth():
                return
            if self.path == "/status":
                self._json_response(ctrl.get_status())
            elif self.path == "/screenshot":
                b64 = ctrl.get_screenshot_b64()
                self._json_response({"image": b64})
            elif self.path == "/providers":
                self._json_response({
                    "available": list(PROVIDERS.keys()),
                    "current": ctrl.config.get("provider", "anthropic"),
                })
            elif self.path == "/history":
                history = []
                if ctrl.orchestrator:
                    for r in ctrl.orchestrator.history[-20:]:
                        history.append({
                            "step": r.step_number,
                            "analysis": ctrl._analysis_to_dict(r.analysis),
                            "error": r.error,
                        })
                self._json_response({"history": history})
            elif self.path == "/active_window":
                title = get_active_window_title()
                self._json_response({"title": title})
            elif self.path == "/list_windows":
                try:
                    windows = _list_windows()
                    self._json_response({"windows": windows})
                except Exception as e:
                    self._json_response({"error": str(e)}, 500)
            elif self.path == "/clipboard":
                try:
                    result = _get_clipboard()
                    self._json_response({"text": result.details})
                except Exception as e:
                    self._json_response({"error": str(e)}, 500)
            else:
                self._json_response({"error": "not found"}, 404)

        # ── POST routes ───────────────────────────────────────────────

        def do_POST(self):
            if not self._check_auth():
                return
            data = self._read_json()

            if self.path == "/region":
                try:
                    left = int(data["left"])
                    top = int(data["top"])
                    width = int(data["width"])
                    height = int(data["height"])
                except (KeyError, TypeError, ValueError) as e:
                    self._json_response({"error": f"Invalid region fields: {e}"}, 400)
                    return
                r = ctrl.set_region(left, top, width, height)
                self._json_response({"region": str(r)})

            elif self.path == "/region/full":
                r = ctrl.set_full_screen()
                self._json_response({"region": str(r)})

            elif self.path == "/region/select":
                # Run selector in a thread so the HTTP response isn't blocked
                def _do_select():
                    r = ctrl.select_region_interactive()
                    # Result stored on ctrl.region already
                _t = threading.Thread(target=_do_select, daemon=True)
                _t.start()
                self._json_response({"result": "selector_launched"})

            elif self.path == "/start":
                provider = data.get("provider", "")
                mode = data.get("mode", "step_by_step")
                if provider:
                    ctrl.config["provider"] = provider
                result = ctrl.start_agent(provider=provider, mode=mode)
                self._json_response({"result": result})

            elif self.path == "/stop":
                ctrl.stop_agent()
                self._json_response({"result": "ok"})

            elif self.path == "/pause":
                ctrl.pause_agent()
                self._json_response({"result": "ok"})

            elif self.path == "/resume":
                ctrl.resume_agent()
                self._json_response({"result": "ok"})

            elif self.path == "/approve":
                indices = data.get("indices", None)
                ctrl.approve_actions(indices)
                self._json_response({"result": "ok"})

            elif self.path == "/reject":
                ctrl.reject_actions(data.get("reason", ""))
                self._json_response({"result": "ok"})

            elif self.path == "/input":
                ctrl.provide_input(data.get("text", ""))
                self._json_response({"result": "ok"})

            elif self.path == "/capture":
                try:
                    result = ctrl.single_capture()
                    self._json_response({
                        "result": "ok",
                        "analysis": ctrl._analysis_to_dict(result),
                    })
                except Exception as e:
                    self._json_response({"result": "error", "error": str(e)}, 500)

            elif self.path == "/scan":
                # Smart scan: full-screen capture → locate app → focused analysis
                target = data.get("target", "")
                try:
                    result = ctrl.smart_scan(target_hint=target)
                    self._json_response({
                        "result": "ok",
                        "region": str(ctrl.region),
                        "analysis": ctrl._analysis_to_dict(result),
                    })
                except Exception as e:
                    self._json_response({"result": "error", "error": str(e)}, 500)

            elif self.path == "/action":
                # Execute a control action: {"action": "click", "x": 100, "y": 200, ...}
                action_name = data.pop("action", None)
                if not action_name:
                    self._json_response({"result": "error", "error": "Missing 'action' field"}, 400)
                else:
                    try:
                        ar = execute_action(action_name, **data)
                        ctrl._log(f"Action executed: {ar.action} → {ar.details}")
                        self._json_response({
                            "result": "ok",
                            "action": ar.action,
                            "success": ar.success,
                            "details": ar.details,
                        })
                    except Exception as e:
                        self._json_response({"result": "error", "error": str(e)}, 500)

            elif self.path == "/focus":
                # Focus a window by title, pid, or exe name
                title = data.get("title", "")
                pid = int(data.get("pid", 0))
                exe = data.get("exe", "")
                if not title and not pid and not exe:
                    self._json_response(
                        {"result": "error", "error": "Provide 'title', 'pid', or 'exe'"},
                        400,
                    )
                else:
                    ar = _focus_window(title=title, pid=pid, exe=exe)
                    ctrl._log(f"Focus window: {ar.details}")
                    self._json_response({
                        "result": "ok" if ar.success else "error",
                        "success": ar.success,
                        "details": ar.details,
                    })

            elif self.path == "/verified_click":
                # Click and verify the UI changed
                try:
                    x = int(data["x"])
                    y = int(data["y"])
                except (KeyError, TypeError, ValueError) as e:
                    self._json_response({"result": "error", "error": f"Missing x/y: {e}"}, 400)
                    return
                button = data.get("button", "left")
                radius = int(data.get("radius", 80))
                settle = float(data.get("settle", 0.5))
                result = ctrl.verified_click(x, y, button=button, radius=radius, settle=settle)
                self._json_response({"result": "ok", **result})

            elif self.path == "/auto":
                # Full auto: scan → analyze → execute → re-verify (async)
                target = data.get("target", "")
                goal = data.get("goal", "")
                max_steps = int(data.get("max_steps", 5))
                observe_first = bool(data.get("observe_first", False))
                confidence_threshold = float(data.get("confidence_threshold", 0))
                max_actions = int(data.get("max_actions_per_step", 3))
                sync = data.get("sync", False)  # set true to block

                auto_kwargs = dict(
                    target=target, goal=goal, max_steps=max_steps,
                    observe_first=observe_first,
                    confidence_threshold=confidence_threshold,
                    max_actions_per_step=max_actions,
                )
                if sync:
                    try:
                        steps = ctrl.auto_act(**auto_kwargs)
                        self._json_response({"result": "ok", "steps": steps, "region": str(ctrl.region)})
                    except Exception as e:
                        self._json_response({"result": "error", "error": str(e)}, 500)
                else:
                    def _run_auto():
                        try:
                            ctrl.auto_act(**auto_kwargs)
                        except Exception as e:
                            ctrl._log(f"Auto error: {e}")
                            ctrl._auto_running = False
                    threading.Thread(target=_run_auto, daemon=True).start()
                    self._json_response({"result": "started", "message": "Auto loop running in background. Poll /status for progress."})

            elif self.path == "/config":
                # Update config values
                for k, v in data.items():
                    ctrl.config[k] = v
                self._json_response({"result": "ok", "config": ctrl.config})

            elif self.path == "/mouse-safety":
                # Configure mouse-safety settings
                result = configure_mouse_safety(
                    enabled=data.get("enabled"),
                    conflict=data.get("conflict"),
                    guard_ms=data.get("guard_ms"),
                    restore=data.get("restore"),
                    max_wait=data.get("max_wait"),
                )
                ctrl._log(f"Mouse safety updated: {result}")
                self._json_response({"result": "ok", **result})

            elif self.path == "/vscode":
                # Proxy to VS Code bridge for programmatic commands
                bridge_url = ctrl.config.get(
                    "vscode_lm_endpoint", "http://127.0.0.1:23119"
                ).rstrip("/")
                vsc_action = data.get("action", "")
                if not vsc_action:
                    self._json_response({"error": "Missing 'action'. Use 'state', 'command', 'file', or 'commands'."}, 400)
                else:
                    import urllib.request
                    url = f"{bridge_url}/v1/vscode/{vsc_action}"
                    # GET endpoints: state, commands. POST endpoints: command, file
                    get_actions = {"state", "commands"}
                    if vsc_action in get_actions:
                        req = urllib.request.Request(url, method="GET")
                    else:
                        # Forward only the relevant payload (strip 'action' key)
                        fwd = {k: v for k, v in data.items() if k != "action"}
                        fwd_body = json.dumps(fwd).encode()
                        req = urllib.request.Request(
                            url, data=fwd_body,
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                    try:
                        with urllib.request.urlopen(req, timeout=30) as resp:
                            resp_data = json.loads(resp.read().decode())
                        self._json_response(resp_data)
                    except Exception as e:
                        self._json_response({"error": str(e)}, 502)

            elif self.path == "/clipboard":
                # POST /clipboard — set clipboard text
                text = data.get("text", "")
                try:
                    _set_clipboard(text)
                    self._json_response({"result": "ok", "length": len(text)})
                except Exception as e:
                    self._json_response({"result": "error", "error": str(e)}, 500)

            elif self.path == "/read_text":
                # POST /read_text — Ctrl+A → Ctrl+C → return clipboard → restore
                try:
                    result = _read_text()
                    self._json_response({"result": "ok", "text": result.details, "length": len(result.details)})
                except Exception as e:
                    self._json_response({"result": "error", "error": str(e)}, 500)

            elif self.path == "/region/clear":
                ctrl.region = None
                ctrl._log("Region cleared.")
                self._json_response({"result": "ok", "region": None})

            else:
                self._json_response({"error": "not found"}, 404)

    return Handler


# ═══════════════════════════════════════════════════════════════════════
# CLI entry – allows ``python -m agent_viewer.server``
# ═══════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    from .__main__ import main
    main()

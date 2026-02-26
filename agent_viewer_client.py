"""Agent Viewer – Python client helper.

Drop this file into any project to get a simple Python client for the
Agent Viewer REST API.  No external dependencies beyond ``requests``.

Usage::

    from agent_viewer_client import AgentViewer

    av = AgentViewer()                 # default: http://127.0.0.1:23120
    av.scan("Power BI Desktop")        # find app, set region
    result = av.capture()              # AI analysis
    print(result["summary"])
    av.click(500, 300)                 # click absolute screen coords
    av.type_text("Hello!")
    av.hotkey("ctrl", "s")
"""

from __future__ import annotations

import requests
from typing import Any, Optional


class AgentViewer:
    """Thin wrapper around the Agent Viewer REST API."""

    def __init__(self, base_url: str = "http://127.0.0.1:23120", token: str = ""):
        self.base = base_url.rstrip("/")
        self.session = requests.Session()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"

    # ── Status ────────────────────────────────────────────────────

    def status(self) -> dict:
        """Get server status."""
        return self._get("/status")

    def is_running(self) -> bool:
        """Check if server is reachable."""
        try:
            self.status()
            return True
        except Exception:
            return False

    # ── Region ────────────────────────────────────────────────────

    def set_region(self, left: int, top: int, width: int, height: int) -> dict:
        return self._post("/region", {"left": left, "top": top, "width": width, "height": height})

    def full_screen(self) -> dict:
        return self._post("/region/full")

    def clear_region(self) -> dict:
        return self._post("/region/clear")

    # ── Capture & Analysis ────────────────────────────────────────

    def capture(self) -> dict:
        """Capture current region and get AI analysis.
        Returns the analysis dict with 'summary', 'proposed_actions', 'confidence'.
        """
        resp = self._post("/capture")
        return resp.get("analysis", resp)

    def scan(self, target: str = "") -> dict:
        """Smart scan: find an app, set region, analyze.
        Returns the analysis dict.
        """
        resp = self._post("/scan", {"target": target})
        return resp.get("analysis", resp)

    def screenshot_b64(self) -> str:
        """Get base64-encoded PNG of current region."""
        return self._get("/screenshot").get("image", "")

    # ── Actions ───────────────────────────────────────────────────

    def click(self, x: int, y: int, button: str = "left") -> dict:
        return self._post("/action", {"action": "click", "x": x, "y": y, "button": button})

    def double_click(self, x: int, y: int) -> dict:
        return self._post("/action", {"action": "double_click", "x": x, "y": y})

    def right_click(self, x: int, y: int) -> dict:
        return self._post("/action", {"action": "right_click", "x": x, "y": y})

    def type_text(self, text: str) -> dict:
        return self._post("/action", {"action": "type_text", "text": text})

    def press_key(self, key: str) -> dict:
        return self._post("/action", {"action": "press_key", "key": key})

    def hotkey(self, *keys: str) -> dict:
        return self._post("/action", {"action": "hotkey", "keys": list(keys)})

    def scroll(self, x: int, y: int, clicks: int) -> dict:
        return self._post("/action", {"action": "scroll", "x": x, "y": y, "clicks": clicks})

    def drag(self, start_x: int, start_y: int, end_x: int, end_y: int, duration: float = 0.5) -> dict:
        return self._post("/action", {
            "action": "drag_to",
            "start_x": start_x, "start_y": start_y,
            "end_x": end_x, "end_y": end_y,
            "duration": duration,
        })

    def move_to(self, x: int, y: int) -> dict:
        return self._post("/action", {"action": "move_to", "x": x, "y": y})

    # ── Automation ────────────────────────────────────────────────

    def auto(self, target: str = "", goal: str = "", max_steps: int = 3, sync: bool = True) -> dict:
        """Run autonomous loop: scan → analyze → act → verify."""
        return self._post("/auto", {
            "target": target, "goal": goal,
            "max_steps": max_steps, "sync": sync,
        })

    # ── Agent Loop Control ────────────────────────────────────────

    def start(self, provider: str = "", mode: str = "step_by_step") -> dict:
        return self._post("/start", {"provider": provider, "mode": mode})

    def stop(self) -> dict:
        return self._post("/stop")

    def pause(self) -> dict:
        return self._post("/pause")

    def resume(self) -> dict:
        return self._post("/resume")

    def approve(self, indices: Optional[list[int]] = None) -> dict:
        return self._post("/approve", {"indices": indices} if indices else {})

    def reject(self, reason: str = "") -> dict:
        return self._post("/reject", {"reason": reason})

    def send_input(self, text: str) -> dict:
        return self._post("/input", {"text": text})

    # ── Config ────────────────────────────────────────────────────

    def configure(self, **kwargs) -> dict:
        return self._post("/config", kwargs)

    def mouse_safety(self, enabled: Optional[bool] = None, conflict: Optional[str] = None,
                     guard_ms: Optional[int] = None, restore: Optional[bool] = None,
                     max_wait: Optional[float] = None) -> dict:
        payload = {k: v for k, v in {
            "enabled": enabled, "conflict": conflict, "guard_ms": guard_ms,
            "restore": restore, "max_wait": max_wait,
        }.items() if v is not None}
        return self._post("/mouse-safety", payload)

    # ── VS Code Bridge ────────────────────────────────────────────

    def vscode_state(self) -> dict:
        return self._post("/vscode", {"action": "state"})

    def vscode_command(self, command: str, **kwargs) -> dict:
        return self._post("/vscode", {"action": "command", "command": command, **kwargs})

    def vscode_file(self, path: str) -> dict:
        return self._post("/vscode", {"action": "file", "path": path})

    def vscode_commands(self) -> dict:
        return self._post("/vscode", {"action": "commands"})

    # ── Internals ─────────────────────────────────────────────────

    def _get(self, path: str) -> dict:
        r = self.session.get(f"{self.base}{path}", timeout=120)
        r.raise_for_status()
        return r.json()

    def _post(self, path: str, data: Any = None) -> dict:
        r = self.session.post(f"{self.base}{path}", json=data or {}, timeout=120)
        r.raise_for_status()
        return r.json()

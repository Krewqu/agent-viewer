"""Transparent overlay for selecting a screen region by dragging.

Supports **multi-monitor** setups on Windows by spanning a single
borderless window across the entire virtual screen (all monitors combined).
"""

from __future__ import annotations

import ctypes
import platform
import sys
import tkinter as tk
from typing import Callable, Optional

import mss

from .capture import Region

# ---------------------------------------------------------------------------
# Windows DPI awareness – needed so coordinates match real pixel positions
# ---------------------------------------------------------------------------
if platform.system() == "Windows":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _virtual_screen_geometry() -> dict:
    """Return {left, top, width, height} of the full virtual screen (all monitors)."""
    with mss.mss() as sct:
        m = sct.monitors[0]  # index 0 = virtual combined monitor
        return {
            "left": m["left"], "top": m["top"],
            "width": m["width"], "height": m["height"],
        }


class RegionSelector:
    """Full-screen semi-transparent overlay that lets the user draw a rectangle.

    Works across **all monitors** by creating an override-redirect window sized
    to the full virtual screen.

    Usage::

        def on_selected(region: Region):
            print(region)

        selector = RegionSelector(on_selected)
        selector.run()  # blocks until the user selects or cancels
    """

    def __init__(
        self,
        on_selected: Callable[[Region], None],
        on_cancel: Optional[Callable[[], None]] = None,
    ):
        self._on_selected = on_selected
        self._on_cancel = on_cancel
        self._start_x = 0
        self._start_y = 0
        self._rect_id: Optional[int] = None
        # Filled by run()
        self._virt_left = 0
        self._virt_top = 0

    # ─── public ───────────────────────────────────────────────────────────

    def run(self) -> None:
        """Show the overlay and block until selection completes."""
        virt = _virtual_screen_geometry()
        self._virt_left = virt["left"]
        self._virt_top = virt["top"]
        vw, vh = virt["width"], virt["height"]

        self.root = tk.Tk()
        self.root.withdraw()  # hide while we configure

        # --- make the window span ALL monitors ---
        # overrideredirect removes title bar / WM decorations
        self.root.overrideredirect(True)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.30)
        self.root.configure(bg="black")
        self.root.geometry(f"{vw}x{vh}+{self._virt_left}+{self._virt_top}")

        self.canvas = tk.Canvas(
            self.root,
            cursor="crosshair",
            bg="black",
            highlightthickness=0,
            width=vw,
            height=vh,
        )
        self.canvas.pack(fill=tk.BOTH, expand=True)

        # ── draw per-monitor outlines so the user can see each screen ──
        with mss.mss() as sct:
            for i, mon in enumerate(sct.monitors[1:], start=1):  # skip virtual
                cx = mon["left"] - self._virt_left
                cy = mon["top"] - self._virt_top
                cw, ch = mon["width"], mon["height"]
                self.canvas.create_rectangle(
                    cx + 2, cy + 2, cx + cw - 2, cy + ch - 2,
                    outline="#555555", width=1, dash=(4, 4),
                )
                self.canvas.create_text(
                    cx + cw // 2, cy + 30,
                    text=f"Monitor {i}  ({mon['width']}\u00d7{mon['height']})",
                    fill="#888888", font=("Segoe UI", 12),
                )

        # Instructions
        label = tk.Label(
            self.root,
            text="Drag to select a screen region  \u2022  Escape to cancel  \u2022  Right-click = Full Screen",
            font=("Segoe UI", 14),
            fg="white",
            bg="black",
        )
        # Place centered horizontally on primary monitor
        label.place(relx=0.5, y=8, anchor="n")

        # ── coordinate info label (follows mouse) ──
        self._coord_label = tk.Label(
            self.root,
            text="",
            font=("Consolas", 10),
            fg="#00ff00",
            bg="black",
        )

        # Bindings
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        self.canvas.bind("<ButtonPress-3>", self._on_right_click)
        self.canvas.bind("<Motion>", self._on_motion)
        self.root.bind("<Escape>", self._on_escape)

        # Show
        self.root.deiconify()
        self.root.focus_force()
        self.root.mainloop()

    # ─── event handlers ───────────────────────────────────────────────────

    def _screen_x(self, event: tk.Event) -> int:
        """Convert canvas-relative x to absolute screen x."""
        return event.x + self._virt_left

    def _screen_y(self, event: tk.Event) -> int:
        """Convert canvas-relative y to absolute screen y."""
        return event.y + self._virt_top

    def _on_motion(self, event: tk.Event) -> None:
        sx, sy = self._screen_x(event), self._screen_y(event)
        self._coord_label.configure(text=f"  ({sx}, {sy})  ")
        self._coord_label.place(x=event.x + 15, y=event.y + 15, anchor="nw")

    def _on_press(self, event: tk.Event) -> None:
        self._start_x = self._screen_x(event)
        self._start_y = self._screen_y(event)
        if self._rect_id is not None:
            self.canvas.delete(self._rect_id)
        self._rect_id = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y,
            outline="lime", width=2,
        )

    def _on_drag(self, event: tk.Event) -> None:
        if self._rect_id is not None:
            # Canvas coords: convert start screen coords back to canvas-relative
            sx = self._start_x - self._virt_left
            sy = self._start_y - self._virt_top
            self.canvas.coords(self._rect_id, sx, sy, event.x, event.y)
            # Update coord label with dimensions
            cur_x, cur_y = self._screen_x(event), self._screen_y(event)
            w = abs(cur_x - self._start_x)
            h = abs(cur_y - self._start_y)
            self._coord_label.configure(text=f"  {w}\u00d7{h}  ({cur_x}, {cur_y})  ")
            self._coord_label.place(x=event.x + 15, y=event.y + 15, anchor="nw")

    def _on_release(self, event: tk.Event) -> None:
        end_x = self._screen_x(event)
        end_y = self._screen_y(event)

        # Normalize so top-left is always the smaller coords
        x1 = min(self._start_x, end_x)
        y1 = min(self._start_y, end_y)
        x2 = max(self._start_x, end_x)
        y2 = max(self._start_y, end_y)

        width = x2 - x1
        height = y2 - y1

        self.root.destroy()

        if width > 10 and height > 10:
            region = Region(left=x1, top=y1, width=width, height=height)
            self._on_selected(region)
        else:
            # Too small – treat as cancel
            if self._on_cancel:
                self._on_cancel()

    def _on_right_click(self, event: tk.Event) -> None:
        """Right-click = select the full monitor under the cursor."""
        sx, sy = self._screen_x(event), self._screen_y(event)
        with mss.mss() as sct:
            for mon in sct.monitors[1:]:
                if (mon["left"] <= sx < mon["left"] + mon["width"]
                        and mon["top"] <= sy < mon["top"] + mon["height"]):
                    self.root.destroy()
                    region = Region(
                        left=mon["left"], top=mon["top"],
                        width=mon["width"], height=mon["height"],
                    )
                    self._on_selected(region)
                    return
        # Fallback: full virtual screen
        self.root.destroy()
        virt = _virtual_screen_geometry()
        self._on_selected(Region(
            left=virt["left"], top=virt["top"],
            width=virt["width"], height=virt["height"],
        ))

    def _on_escape(self, event: tk.Event) -> None:
        self.root.destroy()
        if self._on_cancel:
            self._on_cancel()


def select_region_blocking() -> Optional[Region]:
    """Convenience: show region selector and return the Region (or None if cancelled)."""
    result: list = []

    def on_selected(r: Region):
        result.append(r)

    selector = RegionSelector(on_selected)
    selector.run()

    return result[0] if result else None

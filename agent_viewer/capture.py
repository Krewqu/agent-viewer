"""Screen capture module – captures a region of the screen as a PIL Image or base64 PNG."""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from typing import Optional, Tuple

import mss
import mss.tools
from PIL import Image


@dataclass
class Region:
    """A rectangular screen region (pixels, absolute coords)."""

    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        return self.left + self.width

    @property
    def bottom(self) -> int:
        return self.top + self.height

    def as_mss_monitor(self) -> dict:
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }

    def __str__(self) -> str:
        return f"Region(x={self.left}, y={self.top}, w={self.width}, h={self.height})"


def get_full_screen_region() -> Region:
    """Return a Region covering all monitors combined."""
    with mss.mss() as sct:
        m = sct.monitors[0]  # virtual screen spanning all monitors
        return Region(left=m["left"], top=m["top"], width=m["width"], height=m["height"])


def capture_region(region: Region) -> Image.Image:
    """Capture a screenshot of the given region and return a PIL Image (RGB)."""
    with mss.mss() as sct:
        raw = sct.grab(region.as_mss_monitor())
        img = Image.frombytes("RGB", (raw.width, raw.height), raw.rgb)
    return img


def capture_full_screen() -> Image.Image:
    """Capture the full virtual screen."""
    return capture_region(get_full_screen_region())


def image_to_base64(img: Image.Image, fmt: str = "PNG", max_size: Optional[Tuple[int, int]] = None) -> str:
    """Encode a PIL Image to a base64 string.

    Parameters
    ----------
    img : PIL Image
    fmt : image format (PNG, JPEG, WEBP)
    max_size : optional (max_width, max_height) – the image will be
               down-scaled proportionally if it exceeds either dimension.
    """
    if max_size is not None:
        img = _downscale(img, max_size)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def image_to_bytes(img: Image.Image, fmt: str = "PNG", max_size: Optional[Tuple[int, int]] = None) -> bytes:
    """Encode a PIL Image to raw bytes."""
    if max_size is not None:
        img = _downscale(img, max_size)
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


def _downscale(img: Image.Image, max_size: Tuple[int, int]) -> Image.Image:
    """Down-scale proportionally so neither dimension exceeds max_size."""
    max_w, max_h = max_size
    w, h = img.size
    if w <= max_w and h <= max_h:
        return img
    ratio = min(max_w / w, max_h / h)
    new_w, new_h = int(w * ratio), int(h * ratio)
    return img.resize((new_w, new_h), Image.LANCZOS)

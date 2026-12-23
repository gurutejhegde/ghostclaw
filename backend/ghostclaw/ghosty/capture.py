"""Change-gated screen capture and frame ring buffer for Ghosty."""

from __future__ import annotations

import asyncio
import io
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from PIL import Image, ImageChops, ImageDraw, ImageStat

THUMB = (96, 60)


@dataclass
class ScreenFrame:
    """Single captured or simulated screen frame with timestamp and diff metadata."""

    jpeg: bytes
    width: int
    height: int
    t: float
    seq: int = 0
    changed: bool = True
    diff_score: float = 255.0
    source: str = "simulated"
    summary: str = ""
    meta: dict[str, object] = field(default_factory=dict)


def fit_size(width: int, height: int, max_edge: int) -> tuple[int, int]:
    """Size with the long edge capped at max_edge, aspect kept, never upscaled."""
    long_edge = max(width, height)
    if long_edge <= max_edge:
        return width, height
    scale = max_edge / long_edge
    return max(1, round(width * scale)), max(1, round(height * scale))


def downscale(img: Image.Image, max_edge: int = 1280) -> Image.Image:
    """Downscale an image to fit within max_edge while preserving aspect ratio."""
    size = fit_size(img.width, img.height, max_edge)
    if size == img.size:
        return img
    return img.resize(size, Image.Resampling.BILINEAR)


def encode_jpeg(img: Image.Image, quality: int = 70) -> bytes:
    """Encode a PIL image to RGB JPEG bytes."""
    if img.mode != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=False)
    return buf.getvalue()


def thumbnail(img: Image.Image) -> Image.Image:
    """Create a small grayscale thumbnail for fast perceptual diffing."""
    return img.convert("L").resize(THUMB, Image.Resampling.BILINEAR)


def diff_score(a: Image.Image | None, b: Image.Image) -> float:
    """Mean absolute difference of two grayscale thumbnails, 0..255 (None -> 255.0)."""
    if a is None:
        return 255.0
    return float(ImageStat.Stat(ImageChops.difference(a, b)).mean[0])


class ChangeGate:
    """Keep a frame when it differs enough from the last kept frame or heartbeat elapses."""

    def __init__(self, threshold: float = 1.5, heartbeat_s: float = 2.0) -> None:
        self.threshold = threshold
        self.heartbeat_s = heartbeat_s
        self.last_thumb: Image.Image | None = None
        self.last_kept_t: float | None = None

    def check(self, img: Image.Image, t: float) -> tuple[bool, bool, float]:
        """Return (keep, changed, score)."""
        th = thumbnail(img)
        score = diff_score(self.last_thumb, th)
        changed = score >= self.threshold
        heartbeat = self.last_kept_t is None or (t - self.last_kept_t) >= self.heartbeat_s
        keep = changed or heartbeat
        if keep:
            self.last_thumb = th
            self.last_kept_t = t
        return keep, changed, score


class FrameRing:
    """Thread-safe ring buffer of timestamped ScreenFrames with async waiting."""

    def __init__(self, size: int = 8) -> None:
        self._frames: deque[ScreenFrame] = deque(maxlen=size)
        self._lock = threading.Lock()
        self._waiters: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()
        self._seq = 0
        self.last_changed_t: float | None = None
        self.changes = 0

    def push(self, frame: ScreenFrame, *, seq: int | None = None) -> ScreenFrame:
        with self._lock:
            self._seq = self._seq + 1 if seq is None else seq
            frame.seq = self._seq
            self._frames.append(frame)
            if frame.changed:
                self.last_changed_t = frame.t
                self.changes += 1
            waiters, self._waiters = self._waiters, set()
        self._wake(waiters)
        return frame

    @staticmethod
    def _wake(waiters: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]]) -> None:
        for loop, ready in waiters:
            try:
                loop.call_soon_threadsafe(ready.set)
            except RuntimeError:
                if not loop.is_closed():
                    raise

    def latest(self, n: int = 1) -> list[ScreenFrame]:
        with self._lock:
            return list(self._frames)[-n:] if n > 0 else []

    def newest(self) -> ScreenFrame | None:
        with self._lock:
            return self._frames[-1] if self._frames else None

    @property
    def seq(self) -> int:
        return self._seq

    async def wait_for(
        self, predicate: Callable[[ScreenFrame], bool], timeout: float
    ) -> ScreenFrame | None:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while True:
            with self._lock:
                for f in self._frames:
                    if predicate(f):
                        return f
                remaining = deadline - loop.time()
                if remaining <= 0:
                    return None
                ready = asyncio.Event()
                self._waiters.add((loop, ready))
            try:
                await asyncio.wait_for(ready.wait(), timeout=remaining)
            except TimeoutError:
                return None


def _build_simulated_image(width: int = 1280, height: int = 720) -> Image.Image:
    """Create a deterministic lightweight simulated frame when in simulated mode."""
    img = Image.new("RGB", (width, height), color=(27, 27, 30))
    draw = ImageDraw.Draw(img)
    draw.rectangle((48, 48, width - 48, height - 48), outline=(56, 189, 248), width=2)
    draw.text((72, 72), "GhostClaw Simulated Screen Frame", fill=(236, 236, 241))
    return img


def capture_screen(*, real: bool = False, max_edge: int = 1280) -> tuple[Image.Image, str]:
    """Capture a screen image via `mss` when `real=True`, else return a simulated frame.

    Returns (image, source_label). Never fails silently in real mode without raising RuntimeError.
    """
    if not real:
        return _build_simulated_image(), "simulated"

    from ghostclaw.ghosty.perception import capture_wayland_screenshot

    wayland_shot = capture_wayland_screenshot()
    if wayland_shot is not None:
        img, source = wayland_shot
        return downscale(img, max_edge=max_edge), source

    try:
        import mss

        with mss.MSS() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            raw = sct.grab(monitor)
            img = Image.frombytes("RGB", raw.size, raw.rgb)
            return downscale(img, max_edge=max_edge), "mss"
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Screen capture unavailable: {exc}") from exc

"""Read-only environment diagnostics for Ghosty on Linux (cached for fast polling)."""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from typing import Any

import psutil

from ghostclaw.ghosty.browser import detect_browsers
from ghostclaw.ghosty.perception import DisplayInfo, detect_display_info

_CACHE_TTL_SECONDS = 10.0
_cached_at: float = 0.0
_cached_report: dict[str, Any] | None = None


def _check_ydotoold() -> bool:
    try:
        for proc in psutil.process_iter(["name"]):
            if (proc.info.get("name") or "").lower() == "ydotoold":
                return True
    except (psutil.Error, OSError):
        pass
    return False


def _check_system_pyatspi() -> bool:
    sys_py = "/usr/bin/python3"
    if not os.path.exists(sys_py):
        return False
    try:
        proc = subprocess.run(
            [sys_py, "-c", "import pyatspi"],
            check=False,
            capture_output=True,
            timeout=2.0,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def diagnose_ghosty_env(
    *,
    display: DisplayInfo | None = None,
    cdp_url: str = "http://127.0.0.1:9222",
    force_refresh: bool = False,
) -> dict[str, Any]:
    """Return a concise diagnostic report of Ghosty's desktop, browser, and OCR tooling."""
    global _cached_at, _cached_report  # noqa: PLW0603
    now = time.monotonic()
    if not force_refresh and _cached_report is not None and (now - _cached_at) < _CACHE_TTL_SECONDS:
        return _cached_report

    disp = display or detect_display_info()
    b_disc = detect_browsers(cdp_url=cdp_url)
    session_type = os.environ.get("XDG_SESSION_TYPE", "unknown")
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "unknown")

    report: dict[str, Any] = {
        "session_type": session_type,
        "desktop": desktop,
        "wayland_display": bool(os.environ.get("WAYLAND_DISPLAY")),
        "display": {
            "width": disp.width,
            "height": disp.height,
            "scale": disp.scale,
            "backend": disp.backend,
        },
        "browsers": {
            "installed": b_disc.installed,
            "running": b_disc.running,
            "cdp_available": b_disc.cdp_available,
            "cdp_browser": b_disc.cdp_browser,
        },
        "tools": {
            "tesseract": bool(shutil.which("tesseract")),
            "cosmic_screenshot": bool(shutil.which("cosmic-screenshot")),
            "grim": bool(shutil.which("grim")),
            "ydotool": bool(shutil.which("ydotool")),
            "ydotoold_running": _check_ydotoold(),
            "xdotool": bool(shutil.which("xdotool")),
            "wtype": bool(shutil.which("wtype")),
            "wl_copy": bool(shutil.which("wl-copy")),
            "pyatspi_system": _check_system_pyatspi(),
        },
    }
    _cached_at = now
    _cached_report = report
    return report

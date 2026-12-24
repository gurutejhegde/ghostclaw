"""Native Windows platform controller (Win32 ctypes + psutil; no WSL required).

Safe to import on Linux/macOS — Win32 calls are lazily guarded behind sys.platform == 'win32'.
"""

from __future__ import annotations

import shutil
import subprocess
import sys

import psutil

from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS
from ghostclaw.platform.base import (
    AppProcessInfo,
    PlatformCapabilities,
    WindowActionResult,
    WindowInfo,
)

# Win32 ShowWindow constants
_SW_MINIMIZE = 6
_SW_MAXIMIZE = 3
_SW_RESTORE = 9
_WM_CLOSE = 0x0010


class WindowsPlatformController:
    """Native Windows controller using Win32 user32 APIs and psutil."""

    def __init__(self, *, user32: object | None = None) -> None:
        self._injected_user32 = user32

    def _user32(self):
        if self._injected_user32 is not None:
            return self._injected_user32
        if sys.platform != "win32":
            return None
        import ctypes

        return ctypes.windll.user32

    def detect_capabilities(self) -> PlatformCapabilities:
        available = self._user32() is not None
        notes: list[str] = []
        if not available:
            notes.append("Native Win32 APIs require Windows (or an injected mock in tests).")
        return PlatformCapabilities(
            os_name="windows",
            session_type="win32",
            desktop_env="windows_desktop",
            window_list=available,
            window_control=available,
            window_resize_move=available,
            app_launch=sys.platform == "win32",
            process_inspect=True,
            input_injection=available,
            screenshots=available,
            notifications=bool(sys.platform == "win32" and shutil.which("powershell")),
            media_control=available,
            notes=notes,
        )

    def list_windows(self) -> list[WindowInfo]:
        u32 = self._user32()
        if u32 is None:
            return []
        if hasattr(u32, "list_windows_mock"):
            return list(u32.list_windows_mock())

        import ctypes

        windows: list[WindowInfo] = []
        active_hwnd = int(u32.GetForegroundWindow() or 0)

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not u32.IsWindowVisible(hwnd):
                return True
            length = u32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            u32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            if not title:
                return True
            pid = ctypes.c_ulong()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            app_name = ""
            if pid.value:
                try:
                    app_name = psutil.Process(int(pid.value)).name()
                except (psutil.Error, OSError):
                    app_name = ""

            class _RECT(ctypes.Structure):
                _fields_ = [
                    ("left", ctypes.c_long),
                    ("top", ctypes.c_long),
                    ("right", ctypes.c_long),
                    ("bottom", ctypes.c_long),
                ]

            rect = _RECT()
            u32.GetWindowRect(hwnd, ctypes.byref(rect))
            windows.append(
                WindowInfo(
                    window_id=str(hwnd),
                    title=title,
                    app_name=app_name,
                    pid=int(pid.value) if pid.value else None,
                    x=int(rect.left),
                    y=int(rect.top),
                    width=max(0, int(rect.right - rect.left)),
                    height=max(0, int(rect.bottom - rect.top)),
                    is_active=int(hwnd) == active_hwnd,
                    is_minimized=bool(u32.IsIconic(hwnd)),
                )
            )
            return True

        u32.EnumWindows(_enum_cb, 0)
        return windows

    def get_active_window(self) -> WindowInfo | None:
        return next((w for w in self.list_windows() if w.is_active), None)

    def _find_hwnd(self, target: str) -> tuple[int, WindowInfo] | None:
        q = target.strip().lower()
        for w in self.list_windows():
            if (
                w.window_id.lower() == q
                or q in w.title.lower()
                or (w.app_name and q in w.app_name.lower())
            ):
                try:
                    return int(w.window_id), w
                except ValueError:
                    return None
        return None

    def _no_win32(self, action: str, target: str) -> WindowActionResult:
        return WindowActionResult(
            ok=False,
            supported=False,
            action=action,
            target=target,
            message=f"Win32 API unavailable on this host for '{action}'.",
        )

    def focus_window(self, window_id_or_title: str) -> WindowActionResult:
        u32 = self._user32()
        if u32 is None:
            return self._no_win32("focus_window", window_id_or_title)
        found = self._find_hwnd(window_id_or_title)
        if not found:
            return WindowActionResult(
                ok=False,
                action="focus_window",
                target=window_id_or_title,
                message=f"No window matched '{window_id_or_title}'.",
            )
        hwnd, win = found
        u32.ShowWindow(hwnd, _SW_RESTORE)
        ok = bool(u32.SetForegroundWindow(hwnd))
        return WindowActionResult(
            ok=ok,
            action="focus_window",
            target=win.title,
            message=f"Focused '{win.title}'." if ok else f"Could not focus '{win.title}'.",
        )

    def _show_window(self, action: str, target: str, cmd: int) -> WindowActionResult:
        u32 = self._user32()
        if u32 is None:
            return self._no_win32(action, target)
        found = self._find_hwnd(target)
        if not found:
            return WindowActionResult(
                ok=False, action=action, target=target, message=f"No window matched '{target}'."
            )
        hwnd, win = found
        u32.ShowWindow(hwnd, cmd)
        return WindowActionResult(
            ok=True, action=action, target=win.title, message=f"{action} applied to '{win.title}'."
        )

    def minimize_window(self, window_id_or_title: str) -> WindowActionResult:
        return self._show_window("minimize_window", window_id_or_title, _SW_MINIMIZE)

    def maximize_window(self, window_id_or_title: str) -> WindowActionResult:
        return self._show_window("maximize_window", window_id_or_title, _SW_MAXIMIZE)

    def restore_window(self, window_id_or_title: str) -> WindowActionResult:
        return self._show_window("restore_window", window_id_or_title, _SW_RESTORE)

    def close_window(self, window_id_or_title: str) -> WindowActionResult:
        u32 = self._user32()
        if u32 is None:
            return self._no_win32("close_window", window_id_or_title)
        found = self._find_hwnd(window_id_or_title)
        if not found:
            return WindowActionResult(
                ok=False,
                action="close_window",
                target=window_id_or_title,
                message=f"No window matched '{window_id_or_title}'.",
            )
        hwnd, win = found
        u32.PostMessageW(hwnd, _WM_CLOSE, 0, 0)
        return WindowActionResult(
            ok=True,
            action="close_window",
            target=win.title,
            message=f"Sent close request to '{win.title}'.",
        )

    def resize_move_window(
        self,
        window_id_or_title: str,
        *,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> WindowActionResult:
        u32 = self._user32()
        if u32 is None:
            return self._no_win32("resize_move_window", window_id_or_title)
        found = self._find_hwnd(window_id_or_title)
        if not found:
            return WindowActionResult(
                ok=False,
                action="resize_move_window",
                target=window_id_or_title,
                message=f"No window matched '{window_id_or_title}'.",
            )
        hwnd, win = found
        nx = win.x if x is None else x
        ny = win.y if y is None else y
        nw = win.width if width is None else max(100, width)
        nh = win.height if height is None else max(80, height)
        ok = bool(u32.MoveWindow(hwnd, nx, ny, nw, nh, True))
        return WindowActionResult(
            ok=ok,
            action="resize_move_window",
            target=win.title,
            message=f"Moved/resized '{win.title}'." if ok else f"Failed to move '{win.title}'.",
        )

    def list_running_apps(self, query: str | None = None) -> list[AppProcessInfo]:
        q = (query or "").strip().lower()
        out: list[AppProcessInfo] = []
        try:
            for proc in psutil.process_iter(["pid", "name", "status"]):
                name = str(proc.info.get("name") or "")
                pid = int(proc.info.get("pid") or 0)
                if not name or pid <= 0 or (q and q not in name.lower()):
                    continue
                out.append(
                    AppProcessInfo(
                        name=name, pid=pid, status=str(proc.info.get("status") or "running")
                    )
                )
        except (psutil.Error, OSError):
            pass
        return out[:200]

    def is_app_running(self, app_name: str) -> bool:
        return bool(self.list_running_apps(query=app_name))

    def focus_app(self, app_name: str) -> WindowActionResult:
        return self.focus_window(app_name)

    def close_app(self, app_name: str, *, force: bool = False) -> WindowActionResult:
        q = app_name.strip().lower()
        if q not in DEFAULT_ALLOWED_APPS and not any(a in q for a in DEFAULT_ALLOWED_APPS):
            return WindowActionResult(
                ok=False,
                action="close_app",
                target=app_name,
                message=f"'{app_name}' is not in GhostClaw's allowlist.",
            )
        closed = 0
        for proc in psutil.process_iter(["pid", "name"]):
            if q in str(proc.info.get("name") or "").lower():
                try:
                    proc.kill() if force else proc.terminate()
                    closed += 1
                except (psutil.Error, OSError):
                    continue
        return WindowActionResult(
            ok=closed > 0,
            action="close_app",
            target=app_name,
            message=f"Closed {closed} process(es) matching '{app_name}'.",
            details={"closed_count": closed, "force": force},
        )

    def notify(self, title: str, message: str) -> WindowActionResult:
        ps = shutil.which("powershell")
        if sys.platform != "win32" or not ps:
            return self._no_win32("notify", title)
        script = (
            "[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms');"
            "$n = New-Object System.Windows.Forms.NotifyIcon;"
            "$n.Icon = [System.Drawing.SystemIcons]::Information;"
            "$n.Visible = $true;"
            f"$n.ShowBalloonTip(4000, '{title.replace(chr(39), '')[:60]}', "
            f"'{message.replace(chr(39), '')[:200]}', 'Info')"
        )
        proc = subprocess.run(
            [ps, "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
        return WindowActionResult(
            ok=proc.returncode == 0,
            action="notify",
            target=title,
            message="Notification sent." if proc.returncode == 0 else proc.stderr.strip(),
        )

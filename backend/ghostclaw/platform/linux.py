"""Linux platform controller supporting X11 and honest Wayland capability detection."""

from __future__ import annotations

import os
import shutil
import subprocess

import psutil

from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS
from ghostclaw.platform.base import (
    AppProcessInfo,
    PlatformCapabilities,
    WindowActionResult,
    WindowInfo,
)


class LinuxPlatformController:
    """Native Linux window/app/notification controller (X11 + Wayland-aware)."""

    def __init__(self) -> None:
        self._wmctrl = shutil.which("wmctrl")
        self._xdotool = shutil.which("xdotool")
        self._notify_send = shutil.which("notify-send")

    @staticmethod
    def _session_info() -> tuple[str, str]:
        stype = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
        if not stype:
            stype = "wayland" if os.environ.get("WAYLAND_DISPLAY") else "x11"
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "unknown").strip() or "unknown"
        return stype, desktop

    def detect_capabilities(self) -> PlatformCapabilities:
        stype, desktop = self._session_info()
        notes: list[str] = []
        has_wm = bool(self._wmctrl or self._xdotool)
        if stype == "wayland":
            notes.append(
                "Wayland compositors restrict cross-window listing/moving for security; "
                "XWayland windows may respond to wmctrl/xdotool."
            )
        if not has_wm:
            notes.append("Install wmctrl or xdotool for window management.")
        return PlatformCapabilities(
            os_name="linux",
            session_type=stype,
            desktop_env=desktop,
            window_list=bool(self._wmctrl),
            window_control=has_wm,
            window_resize_move=bool(self._wmctrl or self._xdotool),
            app_launch=True,
            process_inspect=True,
            input_injection=bool(shutil.which("ydotool") or shutil.which("wtype") or self._xdotool),
            screenshots=bool(
                shutil.which("cosmic-screenshot")
                or shutil.which("grim")
                or shutil.which("gnome-screenshot")
                or shutil.which("scrot")
            ),
            notifications=bool(self._notify_send),
            media_control=bool(shutil.which("playerctl") or shutil.which("wpctl")),
            notes=notes,
        )

    def _run_tool(self, argv: list[str], *, timeout: float = 5.0) -> tuple[bool, str]:
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, check=False, timeout=timeout
            )
            out = (proc.stdout or proc.stderr or "").strip()
            return proc.returncode == 0, out
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)

    def list_windows(self) -> list[WindowInfo]:
        if not self._wmctrl:
            return []
        ok, out = self._run_tool([self._wmctrl, "-l", "-p", "-G"])
        if not ok or not out:
            return []
        active_id = ""
        if self._xdotool:
            a_ok, a_out = self._run_tool([self._xdotool, "getactivewindow"])
            if a_ok and a_out.isdigit():
                active_id = hex(int(a_out))

        windows: list[WindowInfo] = []
        for line in out.splitlines():
            parts = line.split(None, 8)
            if len(parts) < 9:
                continue
            wid, ws, pid_s, x_s, y_s, w_s, h_s, _host, title = parts
            pid = int(pid_s) if pid_s.isdigit() and int(pid_s) > 0 else None
            app_name = ""
            if pid:
                try:
                    app_name = psutil.Process(pid).name()
                except (psutil.Error, OSError):
                    app_name = ""
            is_active = bool(
                active_id and wid.lower().lstrip("0x") == active_id.lower().lstrip("0x")
            )
            windows.append(
                WindowInfo(
                    window_id=wid,
                    title=title.strip(),
                    app_name=app_name,
                    pid=pid,
                    workspace=ws,
                    x=int(x_s) if x_s.lstrip("-").isdigit() else 0,
                    y=int(y_s) if y_s.lstrip("-").isdigit() else 0,
                    width=int(w_s) if w_s.isdigit() else 0,
                    height=int(h_s) if h_s.isdigit() else 0,
                    is_active=is_active,
                )
            )
        return windows

    def get_active_window(self) -> WindowInfo | None:
        wins = self.list_windows()
        for w in wins:
            if w.is_active:
                return w
        if self._xdotool:
            ok, title = self._run_tool([self._xdotool, "getactivewindow", "getwindowname"])
            if ok and title:
                return WindowInfo(window_id="active", title=title, is_active=True)
        return None

    def _find_window(self, query: str) -> WindowInfo | None:
        q = query.strip().lower()
        if not q:
            return None
        for w in self.list_windows():
            if (
                w.window_id.lower() == q
                or q in w.title.lower()
                or (w.app_name and q in w.app_name.lower())
            ):
                return w
        return None

    def _unsupported_wm(self, action: str, target: str) -> WindowActionResult:
        stype, desktop = self._session_info()
        return WindowActionResult(
            ok=False,
            supported=False,
            action=action,
            target=target,
            message=(
                f"Window action '{action}' is unavailable on {stype} ({desktop}) "
                "without wmctrl/xdotool support for that window."
            ),
        )

    def focus_window(self, window_id_or_title: str) -> WindowActionResult:
        win = self._find_window(window_id_or_title)
        if self._wmctrl:
            flag = ["-i", "-a", win.window_id] if win else ["-a", window_id_or_title]
            ok, out = self._run_tool([self._wmctrl, *flag])
            return WindowActionResult(
                ok=ok,
                action="focus_window",
                target=window_id_or_title,
                message=f"Focused '{win.title if win else window_id_or_title}'." if ok else out,
            )
        if self._xdotool:
            ok, out = self._run_tool(
                [self._xdotool, "search", "--name", window_id_or_title, "windowactivate"]
            )
            return WindowActionResult(
                ok=ok,
                action="focus_window",
                target=window_id_or_title,
                message=f"Focused '{window_id_or_title}'." if ok else out,
            )
        return self._unsupported_wm("focus_window", window_id_or_title)

    def _wmctrl_state(self, action: str, target: str, prop: str) -> WindowActionResult:
        if not self._wmctrl:
            return self._unsupported_wm(action, target)
        win = self._find_window(target)
        sel = ["-i", "-r", win.window_id] if win else ["-r", target]
        ok, out = self._run_tool([self._wmctrl, *sel, "-b", prop])
        return WindowActionResult(
            ok=ok,
            action=action,
            target=target,
            message=f"{action} applied to '{win.title if win else target}'." if ok else out,
        )

    def minimize_window(self, window_id_or_title: str) -> WindowActionResult:
        if self._xdotool:
            win = self._find_window(window_id_or_title)
            if win:
                ok, out = self._run_tool([self._xdotool, "windowminimize", win.window_id])
                return WindowActionResult(
                    ok=ok,
                    action="minimize_window",
                    target=window_id_or_title,
                    message=f"Minimized '{win.title}'." if ok else out,
                )
        return self._wmctrl_state("minimize_window", window_id_or_title, "add,hidden")

    def maximize_window(self, window_id_or_title: str) -> WindowActionResult:
        return self._wmctrl_state(
            "maximize_window", window_id_or_title, "add,maximized_vert,maximized_horz"
        )

    def restore_window(self, window_id_or_title: str) -> WindowActionResult:
        return self._wmctrl_state(
            "restore_window", window_id_or_title, "remove,maximized_vert,maximized_horz,hidden"
        )

    def close_window(self, window_id_or_title: str) -> WindowActionResult:
        if not self._wmctrl:
            return self._unsupported_wm("close_window", window_id_or_title)
        win = self._find_window(window_id_or_title)
        sel = ["-i", "-c", win.window_id] if win else ["-c", window_id_or_title]
        ok, out = self._run_tool([self._wmctrl, *sel])
        return WindowActionResult(
            ok=ok,
            action="close_window",
            target=window_id_or_title,
            message=f"Closed '{win.title if win else window_id_or_title}'." if ok else out,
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
        if not self._wmctrl:
            return self._unsupported_wm("resize_move_window", window_id_or_title)
        win = self._find_window(window_id_or_title)
        sel = ["-i", "-r", win.window_id] if win else ["-r", window_id_or_title]
        gx = -1 if x is None else x
        gy = -1 if y is None else y
        gw = -1 if width is None else max(100, width)
        gh = -1 if height is None else max(80, height)
        ok, out = self._run_tool([self._wmctrl, *sel, "-e", f"0,{gx},{gy},{gw},{gh}"])
        return WindowActionResult(
            ok=ok,
            action="resize_move_window",
            target=window_id_or_title,
            message=(
                f"Moved/resized '{win.title if win else window_id_or_title}'." if ok else out
            ),
        )

    def list_running_apps(self, query: str | None = None) -> list[AppProcessInfo]:
        q = (query or "").strip().lower()
        apps: list[AppProcessInfo] = []
        seen: set[tuple[str, int]] = set()
        try:
            for proc in psutil.process_iter(["pid", "name", "status"]):
                name = str(proc.info.get("name") or "")
                pid = int(proc.info.get("pid") or 0)
                if not name or pid <= 0:
                    continue
                if q and q not in name.lower():
                    continue
                key = (name, pid)
                if key in seen:
                    continue
                seen.add(key)
                apps.append(
                    AppProcessInfo(
                        name=name, pid=pid, status=str(proc.info.get("status") or "running")
                    )
                )
        except (psutil.Error, OSError):
            pass
        return apps[:200]

    def is_app_running(self, app_name: str) -> bool:
        q = app_name.strip().lower()
        if not q:
            return False
        return len(self.list_running_apps(query=q)) > 0

    def focus_app(self, app_name: str) -> WindowActionResult:
        return self.focus_window(app_name)

    def close_app(self, app_name: str, *, force: bool = False) -> WindowActionResult:
        q = app_name.strip().lower()
        if q not in DEFAULT_ALLOWED_APPS and not any(a in q for a in DEFAULT_ALLOWED_APPS):
            return WindowActionResult(
                ok=False,
                action="close_app",
                target=app_name,
                message=f"'{app_name}' is not in the allowlisted apps that GhostClaw may close.",
            )
        closed = 0
        for proc in psutil.process_iter(["pid", "name"]):
            pname = str(proc.info.get("name") or "").lower()
            if q in pname:
                try:
                    proc.kill() if force else proc.terminate()
                    closed += 1
                except (psutil.Error, OSError):
                    continue
        return WindowActionResult(
            ok=closed > 0,
            action="close_app",
            target=app_name,
            message=(
                f"Closed {closed} process(es) matching '{app_name}'."
                if closed > 0
                else f"No running process matched '{app_name}'."
            ),
            details={"closed_count": closed, "force": force},
        )

    def notify(self, title: str, message: str) -> WindowActionResult:
        if not self._notify_send:
            return WindowActionResult(
                ok=False,
                supported=False,
                action="notify",
                target=title,
                message="notify-send is not installed.",
            )
        ok, out = self._run_tool([self._notify_send, title[:80], message[:240]])
        return WindowActionResult(
            ok=ok,
            action="notify",
            target=title,
            message="Notification sent." if ok else out,
        )

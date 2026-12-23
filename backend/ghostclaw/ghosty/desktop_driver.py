"""Strict-exit-code Linux desktop input driver (AppController -> AT-SPI -> ydotool/xdotool)."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from ghostclaw.ghosty.commands import GhostyCommand
from ghostclaw.ghosty.perception import DesktopSnapshot, perform_atspi_action, scale_coordinates


@dataclass(frozen=True)
class DesktopActionOutcome:
    """Verified outcome of a native OS input command."""

    ok: bool
    message: str
    backend: str


# Common key names mapped to Linux input event codes (for ydotool key <code:1> <code:0>)
_YDOTOOL_KEYCODES: dict[str, int] = {
    "ctrl": 29,
    "control": 29,
    "shift": 42,
    "alt": 56,
    "super": 125,
    "return": 28,
    "enter": 28,
    "escape": 1,
    "esc": 1,
    "tab": 15,
    "space": 57,
    "backspace": 14,
    "left": 105,
    "right": 106,
    "up": 103,
    "down": 108,
    "t": 20,
    "w": 17,
    "r": 19,
    "f": 33,
    "z": 44,
    "c": 46,
    "v": 47,
    "l": 38,
    "equal": 13,
    "minus": 12,
}


def _combo_to_ydotool_args(combo: str) -> list[str] | None:
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    codes = [_YDOTOOL_KEYCODES.get(p) for p in parts]
    if not codes or any(c is None for c in codes):
        return None
    pressed = [f"{c}:1" for c in codes]
    released = [f"{c}:0" for c in reversed(codes)]
    return pressed + released


def _run_checked(argv: list[str], *, timeout: float = 5.0) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            argv, check=False, capture_output=True, text=True, timeout=timeout
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)
    if proc.returncode == 0:
        return True, ""
    detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
    return False, detail


def resolve_target_coords(cmd: GhostyCommand, snapshot: DesktopSnapshot) -> tuple[int, int] | None:
    """Resolve display-scaled (x, y) from an AT-SPI element index/name or explicit coords."""
    idx = cmd.args.get("element_index")
    if isinstance(idx, int):
        match = next((e for e in snapshot.elements if e.index == idx), None)
        if match and match.width > 0:
            cx, cy = match.center
            return scale_coordinates(cx, cy, snapshot.display)
    tname = str(cmd.args.get("target_name", "")).strip().lower()
    if tname:
        match = next(
            (e for e in snapshot.elements if tname in e.name.lower() and e.width > 0),
            None,
        )
        if match:
            cx, cy = match.center
            return scale_coordinates(cx, cy, snapshot.display)
    if "x" in cmd.args and "y" in cmd.args:
        return scale_coordinates(
            int(cmd.args["x"]),  # type: ignore[arg-type]
            int(cmd.args["y"]),  # type: ignore[arg-type]
            snapshot.display,
        )
    return None


def execute_linux_command(cmd: GhostyCommand, snapshot: DesktopSnapshot) -> DesktopActionOutcome:
    """Execute an approved Linux desktop command with strict return-code checking."""
    if cmd.verb == "open":
        from ghostclaw.execution.app_controller import DEFAULT_ALLOWED_APPS, AppController

        target = str(cmd.args.get("target", "")).strip()
        controller = AppController()
        try:
            if target.startswith(("https://", "http://")):
                return DesktopActionOutcome(True, controller.open_target(target).message, "open")
            if target.lower() in DEFAULT_ALLOWED_APPS:
                return DesktopActionOutcome(True, controller.open_app(target).message, "open")
            return DesktopActionOutcome(True, controller.open_target(target).message, "open")
        except (PermissionError, FileNotFoundError, ValueError) as exc:
            return DesktopActionOutcome(False, f"Could not open `{target}`: {exc}", "open")

    # 1. Prefer direct AT-SPI accessibility action for named elements
    if cmd.verb == "click":
        tname = str(cmd.args.get("target_name", "")).strip()
        idx = cmd.args.get("element_index")
        if isinstance(idx, int):
            el = next((e for e in snapshot.elements if e.index == idx), None)
            if el and el.name:
                tname = el.name
        if tname:
            ok_ax, detail_ax = perform_atspi_action(tname, action_kind="click")
            if ok_ax:
                return DesktopActionOutcome(True, detail_ax, "atspi")

    coords = resolve_target_coords(cmd, snapshot) if cmd.verb in {"click", "double"} else None
    errors: list[str] = []

    # 2. Wayland-first input via ydotool (requires running ydotoold)
    if os.environ.get("WAYLAND_DISPLAY"):
        ydotool = shutil.which("ydotool")
        if ydotool:
            if cmd.verb == "type":
                text = str(cmd.args.get("text", ""))
                ok, err = _run_checked([ydotool, "type", "--", text])
                if ok:
                    return DesktopActionOutcome(
                        True, f"Typed {len(text)} character(s) via ydotool.", "ydotool"
                    )
                errors.append(f"ydotool type: {err}")
            elif cmd.verb == "click" and coords is not None:
                px, py = coords
                ok_m, err_m = _run_checked(
                    [ydotool, "mousemove", "--absolute", "-x", str(px), "-y", str(py)]
                )
                if ok_m:
                    ok_c, err_c = _run_checked([ydotool, "click", "0xC0"])
                    if ok_c:
                        return DesktopActionOutcome(True, "Clicked target via ydotool.", "ydotool")
                    errors.append(f"ydotool click: {err_c}")
                else:
                    errors.append(f"ydotool mousemove: {err_m}")
            elif cmd.verb == "press":
                combo = str(cmd.args.get("combo", ""))
                seq = _combo_to_ydotool_args(combo)
                if seq is not None:
                    ok, err = _run_checked([ydotool, "key", *seq])
                    if ok:
                        return DesktopActionOutcome(
                            True, f"Pressed {combo} via ydotool.", "ydotool"
                        )
                    errors.append(f"ydotool key: {err}")
            elif cmd.verb == "scroll":
                dy = int(cmd.args.get("dy", 0))  # type: ignore[arg-type]
                steps = max(1, min(10, abs(dy) // 120 or 3))
                wheel = str(steps if dy > 0 else -steps)
                ok, err = _run_checked([ydotool, "mousemove", "--wheel", "-y", wheel])
                if ok:
                    return DesktopActionOutcome(
                        True, f"Scrolled {'up' if dy > 0 else 'down'} via ydotool.", "ydotool"
                    )
                errors.append(f"ydotool scroll: {err}")

    # 3. X11 / XWayland via xdotool (strict exit code checking)
    xdotool = shutil.which("xdotool")
    if xdotool:
        if cmd.verb == "press":
            combo = str(cmd.args.get("combo", ""))
            ok, err = _run_checked([xdotool, "key", combo])
            if ok:
                return DesktopActionOutcome(True, f"Pressed {combo}.", "xdotool")
            errors.append(f"xdotool key: {err}")
        elif cmd.verb == "type":
            text = str(cmd.args.get("text", ""))
            ok, err = _run_checked([xdotool, "type", "--", text])
            if ok:
                return DesktopActionOutcome(True, f"Typed {len(text)} character(s).", "xdotool")
            errors.append(f"xdotool type: {err}")
        elif cmd.verb == "click" and coords is not None:
            px, py = coords
            ok, err = _run_checked([xdotool, "mousemove", str(px), str(py), "click", "1"])
            if ok:
                return DesktopActionOutcome(True, "Clicked target.", "xdotool")
            errors.append(f"xdotool click: {err}")
        elif cmd.verb == "double" and coords is not None:
            px, py = coords
            ok, err = _run_checked(
                [xdotool, "mousemove", str(px), str(py), "click", "--repeat", "2", "1"]
            )
            if ok:
                return DesktopActionOutcome(True, "Double-clicked target.", "xdotool")
            errors.append(f"xdotool double: {err}")
        elif cmd.verb == "scroll":
            dy = int(cmd.args.get("dy", 0))  # type: ignore[arg-type]
            btn = "4" if dy > 0 else "5"
            clicks = str(max(1, min(10, abs(dy) // 120 or 3)))
            ok, err = _run_checked([xdotool, "click", "--repeat", clicks, btn])
            if ok:
                return DesktopActionOutcome(
                    True, f"Scrolled {'up' if dy > 0 else 'down'}.", "xdotool"
                )
            errors.append(f"xdotool scroll: {err}")

    # 4. Wayland clipboard fallback for text entry
    wl_copy = shutil.which("wl-copy")
    if wl_copy and cmd.verb == "type":
        text = str(cmd.args.get("text", ""))
        ok, err = _run_checked([wl_copy, text])
        if ok:
            return DesktopActionOutcome(
                True,
                f"Copied text to clipboard ({len(text)} chars); press Ctrl+V to paste.",
                "wl-copy",
            )
        errors.append(f"wl-copy: {err}")

    if errors:
        return DesktopActionOutcome(
            False,
            f"Could not execute `{cmd.raw}`: {'; '.join(errors)}",
            "none",
        )
    return DesktopActionOutcome(
        False,
        f"No working Linux input backend available for `{cmd.verb}`.",
        "none",
    )

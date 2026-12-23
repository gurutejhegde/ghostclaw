"""Desktop perception for Fedora COSMIC/Wayland: display scaling, AT-SPI tree, and OCR."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from PIL import Image


@dataclass(frozen=True)
class DisplayInfo:
    """Active display geometry and HiDPI scale factor."""

    width: int = 1280
    height: int = 720
    scale: float = 1.0
    backend: str = "default"


@dataclass(frozen=True)
class UIElement:
    """Accessible UI element extracted from AT-SPI2."""

    index: int
    role: str
    name: str
    text: str = ""
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    focused: bool = False
    interactive: bool = True

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + max(0, self.width) // 2, self.y + max(0, self.height) // 2)


@dataclass(frozen=True)
class OcrWord:
    """Single OCR token with bounding box and confidence (0..100)."""

    text: str
    x: int
    y: int
    width: int
    height: int
    confidence: float


@dataclass
class DesktopSnapshot:
    """Structured snapshot of the user's active window, elements, and optional OCR."""

    active_app: str = ""
    active_window: str = ""
    elements: list[UIElement] = field(default_factory=list)
    ocr_words: list[OcrWord] = field(default_factory=list)
    ocr_text: str = ""
    display: DisplayInfo = field(default_factory=DisplayInfo)
    source: str = "unavailable"


@dataclass
class ScreenContext:
    """Structured context passed to Ghosty's planner (browser DOM + AT-SPI + OCR)."""

    active_app: str = ""
    active_window: str = ""
    display: DisplayInfo = field(default_factory=DisplayInfo)
    elements: list[UIElement] = field(default_factory=list)
    ocr_words: list[OcrWord] = field(default_factory=list)
    ocr_text: str = ""
    browser_url: str = ""
    browser_title: str = ""
    browser_elements: list[str] = field(default_factory=list)
    youtube_videos: list[str] = field(default_factory=list)
    browser_backend: str = "none"
    human_gate: str | None = None


def detect_display_info() -> DisplayInfo:
    """Detect active display resolution and scale factor (COSMIC Wayland -> xrandr -> default)."""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("cosmic-randr"):
        try:
            proc = subprocess.run(
                ["cosmic-randr", "list"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if proc is not None and proc.returncode == 0 and proc.stdout:
                res_m = re.search(r"(\d{3,5})x(\d{3,5})", proc.stdout)
                scale_m = re.search(r"scale[:\s]+([0-9]+(?:\.[0-9]+)?)", proc.stdout, re.I)
                if res_m:
                    return DisplayInfo(
                        width=int(res_m.group(1)),
                        height=int(res_m.group(2)),
                        scale=float(scale_m.group(1)) if scale_m else 1.0,
                        backend="cosmic-randr",
                    )
        except (subprocess.SubprocessError, OSError, ValueError):
            pass

    if os.environ.get("DISPLAY") and shutil.which("xrandr"):
        try:
            proc = subprocess.run(
                ["xrandr", "--current"],
                check=False,
                capture_output=True,
                text=True,
                timeout=2.0,
            )
            if proc is not None and proc.returncode == 0 and proc.stdout:
                m = re.search(r"(\d{3,5})x(\d{3,5})\+\d+\+\d+", proc.stdout)
                if m:
                    return DisplayInfo(
                        width=int(m.group(1)),
                        height=int(m.group(2)),
                        scale=1.0,
                        backend="xrandr",
                    )
        except (subprocess.SubprocessError, OSError, ValueError):
            pass

    return DisplayInfo()


def scale_coordinates(x: int, y: int, display: DisplayInfo) -> tuple[int, int]:
    """Convert logical desktop coordinates to physical pointer coordinates when scaled."""
    if display.scale <= 0 or abs(display.scale - 1.0) < 0.01:
        return x, y
    return round(x * display.scale), round(y * display.scale)


_ATSPI_INSPECT_SCRIPT = r"""
import json, sys
try:
    import pyatspi
except Exception:
    print(json.dumps({"ok": False, "error": "pyatspi unavailable"}))
    sys.exit(0)

INTERACTIVE = {
    "push button", "toggle button", "check box", "radio button",
    "text", "entry", "password text", "search", "link",
    "menu item", "combo box", "page tab", "spin button",
}

def walk(node, out, limit):
    if node is None or len(out) >= limit:
        return
    try:
        role = node.getRoleName() or ""
        name = (node.name or "").strip()
        states = node.getState()
        focused = states.contains(pyatspi.STATE_FOCUSED)
        showing = states.contains(pyatspi.STATE_SHOWING)
    except Exception:
        return

    if showing and (role in INTERACTIVE or focused) and (name or role in {"text", "entry"}):
        x = y = w = h = 0
        try:
            comp = node.queryComponent()
            ext = comp.getExtents(pyatspi.DESKTOP_COORDS)
            x, y, w, h = int(ext.x), int(ext.y), int(ext.width), int(ext.height)
        except Exception:
            pass
        text_val = ""
        try:
            txt = node.queryText()
            text_val = txt.getText(0, min(120, txt.characterCount))
        except Exception:
            pass
        if w > 0 and h > 0 or focused:
            out.append({
                "index": len(out) + 1,
                "role": role,
                "name": name[:80],
                "text": text_val[:120],
                "x": x, "y": y, "width": w, "height": h,
                "focused": bool(focused),
            })
    try:
        for i in range(min(node.childCount, 80)):
            walk(node.getChildAtIndex(i), out, limit)
            if len(out) >= limit:
                break
    except Exception:
        pass

try:
    desk = pyatspi.Registry.getDesktop(0)
    active_app = ""
    active_win = ""
    elements = []
    target_win = None
    for app in desk:
        if not app:
            continue
        for i in range(app.childCount):
            win = app.getChildAtIndex(i)
            if not win:
                continue
            try:
                if win.getState().contains(pyatspi.STATE_ACTIVE):
                    active_app = app.name or ""
                    active_win = win.name or ""
                    target_win = win
                    break
            except Exception:
                continue
        if target_win is not None:
            break
    if target_win is not None:
        walk(target_win, elements, 35)
    print(json.dumps({
        "ok": True,
        "active_app": active_app,
        "active_window": active_win,
        "elements": elements,
    }))
except Exception as exc:
    print(json.dumps({"ok": False, "error": str(exc)}))
"""


def inspect_atspi_tree(display: DisplayInfo | None = None) -> DesktopSnapshot:
    """Inspect the active window and UI elements via system Python's pyatspi bridge."""
    disp = display or detect_display_info()
    snap = DesktopSnapshot(display=disp)
    sys_py = "/usr/bin/python3"
    if not Path(sys_py).exists() or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return snap

    try:
        proc = subprocess.run(
            [sys_py, "-c", _ATSPI_INSPECT_SCRIPT],
            check=False,
            capture_output=True,
            text=True,
            timeout=2.5,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return snap
        data = json.loads(proc.stdout.strip().splitlines()[-1])
        if not data.get("ok"):
            return snap
        snap.active_app = str(data.get("active_app", ""))
        snap.active_window = str(data.get("active_window", ""))
        snap.source = "atspi"
        snap.elements = [
            UIElement(
                index=int(el["index"]),
                role=str(el["role"]),
                name=str(el["name"]),
                text=str(el.get("text", "")),
                x=int(el.get("x", 0)),
                y=int(el.get("y", 0)),
                width=int(el.get("width", 0)),
                height=int(el.get("height", 0)),
                focused=bool(el.get("focused", False)),
            )
            for el in data.get("elements", [])
        ]
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError, ValueError):
        pass
    return snap


_ATSPI_ACT_SCRIPT = r"""
import json, sys
action_kind = sys.argv[1]
target_name = sys.argv[2].lower()
text_payload = sys.argv[3] if len(sys.argv) > 3 else ""

try:
    import pyatspi
except Exception as exc:
    print(json.dumps({"ok": False, "detail": f"pyatspi unavailable: {exc}"}))
    sys.exit(0)

def find_node(node):
    if node is None:
        return None
    try:
        name = (node.name or "").strip().lower()
        role = (node.getRoleName() or "").lower()
        roles = {
            "push button", "toggle button", "check box", "radio button",
            "text", "entry", "link", "menu item", "page tab",
        }
        if target_name and (target_name == name or target_name in name):
            if role in roles:
                return node
    except Exception:
        pass
    try:
        for i in range(min(node.childCount, 80)):
            hit = find_node(node.getChildAtIndex(i))
            if hit is not None:
                return hit
    except Exception:
        pass
    return None

desk = pyatspi.Registry.getDesktop(0)
target_win = None
for app in desk:
    if not app:
        continue
    for i in range(app.childCount):
        win = app.getChildAtIndex(i)
        try:
            if win and win.getState().contains(pyatspi.STATE_ACTIVE):
                target_win = win
                break
        except Exception:
            continue
    if target_win is not None:
        break

node = find_node(target_win)
if node is None:
    print(json.dumps({"ok": False, "detail": f"Element '{target_name}' not found"}))
    sys.exit(0)

try:
    if action_kind == "focus":
        node.queryComponent().grabFocus()
        print(json.dumps({"ok": True, "detail": f"Focused '{node.name}' via AT-SPI"}))
    elif action_kind == "type":
        node.queryComponent().grabFocus()
        ed = node.queryEditableText()
        ed.setTextContents(text_payload)
        print(json.dumps({"ok": True, "detail": f"Entered text into '{node.name}' via AT-SPI"}))
    else:
        act = node.queryAction()
        act.doAction(0)
        print(json.dumps({"ok": True, "detail": f"Activated '{node.name}' via AT-SPI"}))
except Exception as exc:
    print(json.dumps({"ok": False, "detail": str(exc)}))
"""


def perform_atspi_action(
    target_name: str,
    *,
    action_kind: Literal["click", "focus", "type"] = "click",
    text: str = "",
) -> tuple[bool, str]:
    """Perform a direct accessibility action on a named element in the active window."""
    sys_py = "/usr/bin/python3"
    if not Path(sys_py).exists() or not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        return False, "AT-SPI bus unavailable"
    try:
        proc = subprocess.run(
            [sys_py, "-c", _ATSPI_ACT_SCRIPT, action_kind, target_name, text],
            check=False,
            capture_output=True,
            text=True,
            timeout=2.5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            res = json.loads(proc.stdout.strip().splitlines()[-1])
            return bool(res.get("ok")), str(res.get("detail", ""))
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as exc:
        return False, str(exc)
    return False, "AT-SPI action failed"


def preprocess_for_ocr(img: Image.Image) -> tuple[Image.Image, float]:
    """Improve Tesseract accuracy via grayscale, autocontrast, and gentle upscaling."""
    from PIL import ImageOps

    gray = ImageOps.grayscale(img)
    boosted = ImageOps.autocontrast(gray)
    scale = 1.0
    if boosted.width < 1200 and boosted.height < 800:
        scale = 2.0
        boosted = boosted.resize(
            (int(boosted.width * scale), int(boosted.height * scale)),
            resample=Image.Resampling.LANCZOS,
        )
    return boosted, scale


def extract_ocr_data(img: Image.Image) -> tuple[str, list[OcrWord]]:
    """Run local `pytesseract` OCR returning (joined_text, OcrWord list with boxes/confidence)."""
    if not shutil.which("tesseract"):
        return "", []
    try:
        import pytesseract

        prepped, scale = preprocess_for_ocr(img)
        data = pytesseract.image_to_data(prepped, output_type=pytesseract.Output.DICT)
        words: list[OcrWord] = []
        tokens: list[str] = []
        n = len(data.get("text", []))
        for i in range(n):
            raw = str(data["text"][i] or "").strip()
            if not raw:
                continue
            try:
                conf = float(data["conf"][i])
            except (TypeError, ValueError):
                conf = -1.0
            if conf < 0:
                continue
            tokens.append(raw)
            words.append(
                OcrWord(
                    text=raw,
                    x=round(int(data["left"][i]) / scale),
                    y=round(int(data["top"][i]) / scale),
                    width=round(int(data["width"][i]) / scale),
                    height=round(int(data["height"][i]) / scale),
                    confidence=conf,
                )
            )
        return " ".join(tokens)[:1200], words[:150]
    except Exception:  # noqa: BLE001
        return "", []


def extract_ocr_text(img: Image.Image) -> str:
    """Convenience wrapper returning plain OCR text when `tesseract` is installed."""
    text, _ = extract_ocr_data(img)
    return text


def capture_wayland_screenshot() -> tuple[Image.Image, str] | None:
    """Attempt Wayland-native screenshot via cosmic-screenshot or grim before mss."""
    if os.environ.get("WAYLAND_DISPLAY"):
        grim = shutil.which("grim")
        if grim:
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    out = Path(tmpdir) / "shot.png"
                    proc = subprocess.run(
                        [grim, str(out)], check=False, capture_output=True, timeout=3.0
                    )
                    if proc.returncode == 0 and out.exists():
                        return Image.open(out).convert("RGB"), "grim"
            except (subprocess.SubprocessError, OSError):
                pass

        cosmic_shot = shutil.which("cosmic-screenshot")
        if cosmic_shot:
            try:
                with tempfile.TemporaryDirectory() as tmpdir:
                    proc = subprocess.run(
                        [cosmic_shot, "--modal=false", "--interactive=false", "--save-dir", tmpdir],
                        check=False,
                        capture_output=True,
                        timeout=3.5,
                    )
                    if proc.returncode == 0:
                        pngs = sorted(Path(tmpdir).glob("*.png"))
                        if pngs:
                            return Image.open(pngs[0]).convert("RGB"), "cosmic-screenshot"
            except (subprocess.SubprocessError, OSError):
                pass
    return None

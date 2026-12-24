"""Typed cross-platform interfaces for window, app, media, and OS capabilities."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class WindowInfo(BaseModel):
    """Normalized metadata for a desktop window across Linux and Windows."""

    window_id: str
    title: str
    app_name: str = ""
    pid: int | None = None
    workspace: str | None = None
    x: int = 0
    y: int = 0
    width: int = 0
    height: int = 0
    is_active: bool = False
    is_minimized: bool = False


class AppProcessInfo(BaseModel):
    """Normalized running application metadata."""

    name: str
    pid: int
    status: str = "running"


class WindowActionResult(BaseModel):
    """Honest result of a window, app, or notification operation."""

    ok: bool
    supported: bool = True
    action: str
    target: str = ""
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class PlatformCapabilities(BaseModel):
    """Runtime capability matrix so callers never assume unsupported OS features."""

    os_name: str
    session_type: str = "unknown"
    desktop_env: str = "unknown"
    window_list: bool = False
    window_control: bool = False
    window_resize_move: bool = False
    app_launch: bool = True
    process_inspect: bool = True
    input_injection: bool = False
    screenshots: bool = False
    notifications: bool = False
    media_control: bool = False
    notes: list[str] = Field(default_factory=list)


@runtime_checkable
class PlatformController(Protocol):
    """Unified platform contract implemented by Linux and Windows backends."""

    def detect_capabilities(self) -> PlatformCapabilities: ...

    def list_windows(self) -> list[WindowInfo]: ...

    def get_active_window(self) -> WindowInfo | None: ...

    def focus_window(self, window_id_or_title: str) -> WindowActionResult: ...

    def minimize_window(self, window_id_or_title: str) -> WindowActionResult: ...

    def maximize_window(self, window_id_or_title: str) -> WindowActionResult: ...

    def restore_window(self, window_id_or_title: str) -> WindowActionResult: ...

    def close_window(self, window_id_or_title: str) -> WindowActionResult: ...

    def resize_move_window(
        self,
        window_id_or_title: str,
        *,
        x: int | None = None,
        y: int | None = None,
        width: int | None = None,
        height: int | None = None,
    ) -> WindowActionResult: ...

    def list_running_apps(self, query: str | None = None) -> list[AppProcessInfo]: ...

    def is_app_running(self, app_name: str) -> bool: ...

    def focus_app(self, app_name: str) -> WindowActionResult: ...

    def close_app(self, app_name: str, *, force: bool = False) -> WindowActionResult: ...

    def notify(self, title: str, message: str) -> WindowActionResult: ...

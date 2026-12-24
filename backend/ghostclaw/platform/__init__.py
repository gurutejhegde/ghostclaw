"""Cross-platform OS, application, window, and notification abstraction."""

from ghostclaw.platform.base import (
    AppProcessInfo,
    PlatformCapabilities,
    PlatformController,
    WindowActionResult,
    WindowInfo,
)
from ghostclaw.platform.factory import get_platform_controller

__all__ = [
    "AppProcessInfo",
    "PlatformCapabilities",
    "PlatformController",
    "WindowActionResult",
    "WindowInfo",
    "get_platform_controller",
]

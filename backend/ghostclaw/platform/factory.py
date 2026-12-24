"""Factory selecting the appropriate native PlatformController for the host OS."""

from __future__ import annotations

import sys

from ghostclaw.platform.base import PlatformController


def get_platform_controller() -> PlatformController:
    """Return the native PlatformController for Linux or Windows (no WSL required)."""
    if sys.platform == "win32":
        from ghostclaw.platform.windows import WindowsPlatformController

        return WindowsPlatformController()
    from ghostclaw.platform.linux import LinuxPlatformController

    return LinuxPlatformController()

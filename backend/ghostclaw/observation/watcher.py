"""Zero-token background watchdog file watcher for explicitly permitted directories."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.file_adapter import FileObservationAdapter


class _DebouncedHandler(FileSystemEventHandler):
    """Forwards non-hidden file creation/modification events to an asyncio loop."""

    def __init__(
        self,
        *,
        loop: asyncio.AbstractEventLoop,
        callback: asyncio.coroutines.CoroutineType | object,
        cooldown_seconds: float = 1.0,
    ) -> None:
        self._loop = loop
        self._callback = callback
        self._cooldown = cooldown_seconds
        self._last_seen: dict[str, float] = {}

    def _should_handle(self, path_str: str) -> bool:
        path = Path(path_str)
        if path.name.startswith(".") or path.name.endswith(("~", ".tmp", ".swp")):
            return False
        now = time.monotonic()
        prev = self._last_seen.get(path_str, 0.0)
        if now - prev < self._cooldown:
            return False
        self._last_seen[path_str] = now
        return True

    def on_created(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_handle(str(event.src_path)):
            self._loop.call_soon_threadsafe(
                asyncio.create_task, self._callback(Path(str(event.src_path)))  # type: ignore[operator]
            )

    def on_modified(self, event: FileSystemEvent) -> None:
        if not event.is_directory and self._should_handle(str(event.src_path)):
            self._loop.call_soon_threadsafe(
                asyncio.create_task, self._callback(Path(str(event.src_path)))  # type: ignore[operator]
            )


class WatchdogManager:
    """Manages background filesystem observers strictly for granted watch_dir scopes."""

    def __init__(
        self,
        *,
        permissions: PermissionManager,
        memory: MemoryAgent,
        project_id: str | None = None,
    ) -> None:
        self.permissions = permissions
        self.memory = memory
        self.project_id = project_id
        self.file_adapter = FileObservationAdapter(permissions)
        self._observer: Observer | None = None
        self._watched_dirs: list[Path] = []

    @property
    def is_running(self) -> bool:
        return self._observer is not None and self._observer.is_alive()

    async def _on_file_event(self, file_path: Path) -> None:
        """Ingest a newly created/modified file if it resides in a permitted watch_dir."""
        try:
            await self.permissions.ensure_permitted(
                scope_type="watch_dir", target_path=file_path
            )
        except PermissionError:
            return
        if not file_path.is_file():
            return
        await self.file_adapter.extract_and_ingest(
            file_path.parent,
            self.memory,
            project_id=self.project_id,
            limit=5,
        )

    async def start(self) -> int:
        """Start watching all granted watch_dir scopes. Returns count of watched directories."""
        if self.is_running:
            return len(self._watched_dirs)

        grants = await self.permissions.list_grants(scope_type="watch_dir", only_granted=True)
        loop = asyncio.get_running_loop()
        observer = Observer()
        handler = _DebouncedHandler(loop=loop, callback=self._on_file_event)

        watched: list[Path] = []
        for grant in grants:
            root = Path(grant.scope_value)
            if root.is_dir():
                observer.schedule(handler, str(root), recursive=False)
                watched.append(root)

        if not watched:
            return 0

        observer.start()
        self._observer = observer
        self._watched_dirs = watched
        return len(watched)

    def stop(self) -> None:
        """Stop the background observer cleanly."""
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=2.0)
            self._observer = None
            self._watched_dirs = []

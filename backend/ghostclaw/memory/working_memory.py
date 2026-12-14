"""Ephemeral per-agent working memory for GhostClaw's hybrid memory model."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass
class _WorkingEntry:
    value: Any
    expires_at: float | None


class WorkingMemoryStore:
    """Scoped temporary scratchpad for specialized agents before committing to Central Memory."""

    def __init__(self) -> None:
        self._buckets: dict[str, dict[str, _WorkingEntry]] = {}

    def put(self, agent_id: str, key: str, value: Any, *, ttl_seconds: float | None = None) -> None:
        """Store a temporary value in an agent's isolated working memory."""
        expires_at = (time.monotonic() + ttl_seconds) if ttl_seconds is not None else None
        bucket = self._buckets.setdefault(agent_id, {})
        bucket[key] = _WorkingEntry(value=value, expires_at=expires_at)

    def get(self, agent_id: str, key: str, default: Any = None) -> Any:
        """Retrieve a non-expired value from an agent's working memory."""
        bucket = self._buckets.get(agent_id)
        if not bucket or key not in bucket:
            return default
        entry = bucket[key]
        if entry.expires_at is not None and time.monotonic() > entry.expires_at:
            del bucket[key]
            return default
        return entry.value

    def snapshot(self, agent_id: str) -> dict[str, Any]:
        """Return all active (non-expired) keys for an agent."""
        bucket = self._buckets.get(agent_id, {})
        now = time.monotonic()
        active: dict[str, Any] = {}
        expired: list[str] = []
        for k, entry in bucket.items():
            if entry.expires_at is not None and now > entry.expires_at:
                expired.append(k)
            else:
                active[k] = entry.value
        for k in expired:
            del bucket[k]
        return active

    def clear(self, agent_id: str) -> None:
        """Discard all working memory for an agent."""
        self._buckets.pop(agent_id, None)

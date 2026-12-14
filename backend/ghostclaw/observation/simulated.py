"""Simulated observation adapter for deterministic testing and safe onboarding demos."""

from __future__ import annotations

from ghostclaw.observation.base import ObservationEvent


class SimulatedObservationAdapter:
    """Emits deterministic simulated observations without touching real user files or browsers."""

    adapter_name = "simulated"

    SCENARIOS: dict[str, list[dict[str, str]]] = {
        "tutorial_download": [
            {
                "adapter": "file",
                "title": "mcp_architecture_guide.pdf",
                "summary": "Simulated file download detected in ~/Downloads (2.4 MB PDF).",
                "evidence_ref": "sim://downloads/mcp_architecture_guide.pdf",
            }
        ],
        "research_session": [
            {
                "adapter": "browser",
                "title": "SQLite FTS5 vs Vector DB Benchmarks",
                "summary": "Simulated 3-tab browser research session on local-first search.",
                "evidence_ref": "sim://browser/session/sqlite-fts5",
            },
            {
                "adapter": "app",
                "title": "Editing backend/ghostclaw/memory/graph_store.py",
                "summary": "Simulated active workspace session in ghostclaw repo (branch: main).",
                "evidence_ref": "sim://workspace/ghostclaw",
            },
        ],
    }

    def __init__(self, scenario: str = "tutorial_download") -> None:
        self.scenario = scenario
        self._custom_events: list[ObservationEvent] = []

    def push_event(self, event: ObservationEvent) -> None:
        """Queue a custom simulated event."""
        self._custom_events.append(event)

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]:
        """Return simulated events from custom queue or named scenario."""
        if self._custom_events:
            events = list(self._custom_events)
            self._custom_events.clear()
            return events

        entries = self.SCENARIOS.get(self.scenario, [])
        return [
            ObservationEvent(
                adapter=entry["adapter"],  # type: ignore[arg-type]
                title=entry["title"],
                summary=entry["summary"],
                evidence_ref=entry["evidence_ref"],
                project_id=project_id,
                metadata={"simulated": True, "scenario": self.scenario},
            )
            for entry in entries
        ]

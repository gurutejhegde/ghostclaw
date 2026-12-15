"""Unit and integration tests for LocalResourceDiscovery and proactive project matching."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.api.app import create_app
from ghostclaw.config import Settings
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import NodeType
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery


async def test_local_discovery_matches_graph_workspace_and_tools(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "discovery.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        perms = PermissionManager(store)

        # Indexed local file/concept from earlier observation
        await memory.record_observation(
            node_type=NodeType.RESOURCE,
            title="fastapi_notes.md",
            content="Building async Python FastAPI microservices",
            project_id="old_downloads",
            metadata={"path": str(tmp_path / "downloads" / "fastapi_notes.md")},
        )

        # Permitted workspace
        ws = tmp_path / "fastapi-starter"
        ws.mkdir()
        await perms.grant(scope_type="app_workspace", scope_value=str(ws))

        # Unpermitted workspace (must NOT appear)
        secret_ws = tmp_path / "fastapi-private"
        secret_ws.mkdir()

        discovery = LocalResourceDiscovery(memory, perms)
        matches = await discovery.discover_for_topic("I want to build a python fastapi project")

        titles = {m.title for m in matches}
        assert "fastapi_notes.md" in titles
        assert "fastapi-starter" in titles
        assert "fastapi-private" not in titles
        assert "python3" in titles
    finally:
        await store.close()


async def test_orchestrator_onboarding_suggests_local_resources(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "orch_disc.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        await memory.record_observation(
            node_type=NodeType.RESOURCE,
            title="rag_tutorial.md",
            content="Local python RAG pipeline with SQLite FTS5",
            project_id="downloads",
        )

        llm = MockLLMClient(
            responder=lambda p, s: json.dumps(
                {
                    "confirmed_facts": [
                        {
                            "title": "Python RAG Assistant",
                            "content": "Local RAG project",
                            "node_type": "project",
                        }
                    ],
                    "follow_up_questions": [],
                    "reply": "Recorded Python RAG Assistant.",
                }
            )
        )
        orch = CentralOrchestrator(llm=llm, memory=memory)
        res = await orch.handle_user_message(
            "My goal is to build a python RAG assistant.",
            project_id="proj_rag",
            mode="onboard",
        )
        assert "Related local resources found:" in res.reply
        assert "rag_tutorial.md" in res.reply
        assert "proactive_intelligence" in res.routed_to
    finally:
        await store.close()


def test_api_discover_endpoint(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path, llm_provider="mock"))
    with TestClient(app) as client:
        resp = client.get("/discover", params={"topic": "python project"})
        assert resp.status_code == 200
        data = resp.json()
        assert any(m["title"] == "python3" for m in data)

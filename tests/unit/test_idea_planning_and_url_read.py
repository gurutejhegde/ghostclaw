"""Unit tests for Idea Connection, Actionable Planning, and URL Deep Reading."""

import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.api.app import create_app
from ghostclaw.config import Settings
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EdgeType, EpistemicStatus, NodeType
from ghostclaw.observation.extractor import MarkItDownExtractor


async def test_idea_connector_links_kairo_across_projects(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "ideas.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        kairo = await memory.record_user_fact(
            node_type=NodeType.PROJECT,
            title="Kairo Voice Engine",
            content="Local Hinglish voice STT and TTS service.",
            project_id="proj_voice",
        )
        gc = await memory.record_user_fact(
            node_type=NodeType.PROJECT,
            title="GhostClaw Assistant",
            content="Personal cognitive agent with Kairo voice integration.",
            project_id="proj_gc",
        )
        iot = await memory.record_user_fact(
            node_type=NodeType.KNOWLEDGE,
            title="Desk Speaker Idea",
            content="Use local voice pipeline for spoken reminders.",
            project_id="proj_iot",
        )

        orch = CentralOrchestrator(llm=MockLLMClient(), memory=memory)
        res = await orch.handle_user_message("connect ideas", mode="connect")
        assert res.epistemic_status == EpistemicStatus.HYPOTHESIS
        assert "Kairo Voice Engine" in res.reply
        assert "GhostClaw Assistant" in res.reply

        neighbors, edges = await store.get_neighbors(kairo.id, hops=1)
        assert {n.id for n in neighbors} >= {gc.id, iot.id}
        assert all(e.edge_type == EdgeType.RELATES_TO for e in edges)
        assert all(e.epistemic_status == EpistemicStatus.HYPOTHESIS for e in edges)

        # Re-running does not create duplicate links
        res2 = await orch.handle_user_message("connect ideas", mode="connect")
        assert "No new cross-project idea connections" in res2.reply
    finally:
        await store.close()


async def test_actionable_planning_creates_next_actions(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "plan.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        proj = await memory.record_user_fact(
            node_type=NodeType.PROJECT,
            title="GhostClaw V1",
            project_id="proj_gc",
        )
        llm = MockLLMClient(
            responder=lambda p, s: json.dumps(
                {
                    "goal": "Ship GhostClaw",
                    "steps": [
                        {
                            "title": "Wire Kairo voice loop",
                            "rationale": "Enable hands-free commands",
                            "priority": "high",
                        },
                        {
                            "title": "Add weekly review",
                            "rationale": "Track habit consistency",
                            "priority": "medium",
                        },
                    ],
                }
            )
        )
        orch = CentralOrchestrator(llm=llm, memory=memory)
        res = await orch.handle_user_message(
            "make a plan: wire kairo voice and add weekly review",
            project_id="proj_gc",
            mode="auto",
        )
        assert res.routed_to == ["reasoning_partner"]
        assert len(res.created_node_ids) == 2
        assert "Wire Kairo voice loop" in res.reply

        neighbors, edges = await store.get_neighbors(proj.id, hops=1)
        assert len(neighbors) == 2
        assert all(e.edge_type == EdgeType.NEXT_FOR for e in edges)
    finally:
        await store.close()


async def test_extract_url_deep_reading_offline() -> None:
    html = (
        "<html><body><h1>Temporal Memory Kernels</h1>"
        "<p>Progressive disclosure keeps agent prompts compact.</p></body></html>"
    )
    transport = httpx.MockTransport(
        lambda req: httpx.Response(200, text=html, headers={"content-type": "text/html"})
    )
    doc = await MarkItDownExtractor().extract_url(
        "https://example.org/temporal-memory.html",
        transport=transport,
    )
    assert doc.extractor_used == "markitdown"
    assert "Temporal Memory Kernels" in doc.markdown
    assert "Temporal Memory Kernels" in doc.concepts


def test_api_graph_connect_endpoint(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path, llm_provider="mock"))
    with TestClient(app) as client:
        resp = client.post("/graph/connect")
        assert resp.status_code == 200
        assert "response_text" in resp.json()

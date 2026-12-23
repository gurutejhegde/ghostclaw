"""Regression tests for GhostClaw Intelligence Audit failures and model control."""

from __future__ import annotations

import inspect
import json
from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus, NodeType, WorkSessionCheckpoint


def _make_mock_llm() -> MockLLMClient:
    def respond(prompt: str, system: str) -> str:
        low_sys = system.lower()
        low_p = prompt.lower()
        if "classify the user's intent" in low_sys or '"intent"' in low_sys:
            if "pizza" in low_p or "tacos" in low_p or "guitar" in low_p:
                return json.dumps({
                    "intent": "chat",
                    "confidence": 0.92,
                    "needs_memory_update": False,
                    "memory_query": "",
                })
            if "switched to sqlite" in low_p or "forget postgres" in low_p:
                return json.dumps({
                    "intent": "correction",
                    "confidence": 0.95,
                    "needs_memory_update": True,
                    "memory_query": "Target DB Postgres SQLite",
                })
            if "yesterday with my mom" in low_p:
                return json.dumps({
                    "intent": "chat",
                    "confidence": 0.9,
                    "needs_memory_update": False,
                    "memory_query": "",
                })
            return json.dumps({
                "intent": "chat",
                "confidence": 0.8,
                "needs_memory_update": False,
                "memory_query": "",
            })
        if "correction" in low_sys or "contradiction" in low_sys:
            return json.dumps({
                "is_correction": True,
                "summary": "Update database choice to SQLite",
                "proposed_title": "Database choice: SQLite",
                "rationale": "User explicitly stated the change.",
            })
        return "Sure — I'm here. What's on your mind?"

    return MockLLMClient(responder=respond)


@pytest.mark.asyncio
async def test_no_keyword_hijack_for_casual_questions(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        orch = CentralOrchestrator(llm=_make_mock_llm(), memory=mem)

        r_guitar = await orch.handle_user_message(
            "How am I doing with learning guitar?", project_id="proj_a"
        )
        assert "ppi_engine" not in r_guitar.routed_to

        r_mom = await orch.handle_user_message(
            "I am thinking about what I was working on yesterday with my mom",
            project_id="proj_a",
        )
        assert "work_session" not in r_mom.routed_to

        r_pizza = await orch.handle_user_message(
            "Should I eat pizza or tacos tonight?", project_id="proj_a"
        )
        assert "reasoning_partner" not in r_pizza.routed_to
        assert r_pizza.created_node_ids == []
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_fts5_retrieves_older_confirmed_decision_beyond_limit(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        old_node = await mem.record_user_fact(
            node_type=NodeType.DECISION,
            title="Database choice: SQLite WAL",
            content="Must stay local-first SQLite with FTS5, never Postgres",
            project_id="proj_a",
        )
        for i in range(15):
            await mem.record_user_fact(
                node_type=NodeType.KNOWLEDGE,
                title=f"Filler note {i}",
                content=f"Unrelated content {i}",
                project_id="proj_a",
            )
        llm = _make_mock_llm()
        orch = CentralOrchestrator(llm=llm, memory=mem)
        res = await orch.handle_user_message(
            "Remind me about our SQLite database decision", project_id="proj_a"
        )
        all_prompts = " ".join(c["prompt"] for c in llm.calls)
        assert "SQLite WAL" in all_prompts
        assert "never postgres" in all_prompts.lower()
        assert any(ref.get("id") == old_node.id for ref in res.retrieved_memory_refs)
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_correction_queues_approval_without_silent_overwrite(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        fact = await mem.record_user_fact(
            node_type=NodeType.DECISION,
            title="Database choice: Postgres",
            content="Primary DB is Postgres",
            project_id="proj_a",
        )
        orch = CentralOrchestrator(llm=_make_mock_llm(), memory=mem)
        res = await orch.handle_user_message(
            "Actually forget Postgres, I am switching to SQLite forever",
            project_id="proj_a",
        )
        stored = await store.get_node(fact.id)
        assert stored is not None
        assert stored.title == "Database choice: Postgres"
        assert len(res.approval_ids) >= 1
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_chat_not_automatically_stamped_hypothesis(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        orch = CentralOrchestrator(llm=_make_mock_llm(), memory=mem)
        res = await orch.handle_user_message("Hey there!", project_id="proj_a")
        assert res.epistemic_status != EpistemicStatus.HYPOTHESIS
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_specialists_accept_history_parameter(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        orch = CentralOrchestrator(llm=_make_mock_llm(), memory=mem)
        for fn in (
            orch.reasoning_partner.analyze,
            orch.reasoning_partner.build_action_plan,
            orch.intent_discovery.onboard_step,
            orch.work_session.summarize_for_recovery,
            orch.proactive.evaluate,
        ):
            assert "history" in inspect.signature(fn).parameters
    finally:
        await store.close()


@pytest.mark.asyncio
async def test_cross_project_context_respects_privacy_and_labels_source(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "reg.db")
    await store.initialize()
    try:
        mem = MemoryAgent(store)
        await mem.record_user_fact(
            node_type=NodeType.PROJECT,
            title="Kairo Voice Plugin",
            content="Local voice plugin for speech-to-text and TTS.",
            project_id="proj_voice",
        )
        await mem.save_checkpoint(
            WorkSessionCheckpoint(
                project_id="proj_other",
                active_intention="Secret private task",
            )
        )
        ctx = await mem.retrieve_relevant_context(
            query="voice journal plugin",
            project_id="proj_journal",
            include_cross_project=True,
        )
        assert any("Kairo" in n.title for n in ctx.cross_project)
        assert ctx.latest_session is None
    finally:
        await store.close()

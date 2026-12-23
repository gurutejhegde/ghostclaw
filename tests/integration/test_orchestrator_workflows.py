"""Integration tests for CentralOrchestrator end-to-end multi-agent workflows."""

import json
from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus


@pytest.fixture
async def orchestrator(tmp_path: Path) -> CentralOrchestrator:
    store = IntentionGraphStore(tmp_path / "orch_e2e.db")
    await store.initialize()
    memory = MemoryAgent(store)

    def responder(prompt: str, system: str) -> str:
        if "classify the user's intent" in system.lower():
            if "microservices" in prompt.lower():
                return json.dumps({
                    "intent": "reason",
                    "confidence": 0.9,
                    "needs_memory_update": False,
                    "memory_query": "GhostClaw architecture",
                })
            if "resume" in prompt.lower() or "working on" in prompt.lower():
                return json.dumps({
                    "intent": "recover",
                    "confidence": 0.92,
                    "needs_memory_update": False,
                    "memory_query": "open tasks checkpoint",
                })
            return json.dumps({
                "intent": "chat",
                "confidence": 0.85,
                "needs_memory_update": False,
                "memory_query": "",
            })
        if "onboarding" in prompt.lower():
            return json.dumps(
                {
                    "confirmed_facts": [
                        {
                            "title": "GhostClaw Personal Agent",
                            "content": "Local-first cognitive partner",
                            "node_type": "project",
                        }
                    ],
                    "follow_up_questions": ["What are your top V1 priorities?"],
                    "reply": "Recorded GhostClaw Personal Agent.",
                }
            )
        if "Activity is evidence" in system:
            return json.dumps(
                {
                    "hypothesis": "Downloaded PDF may support GhostClaw.",
                    "question": "Is 'rag_paper.pdf' for GhostClaw or independent reading?",
                }
            )
        if "Reasoning Partner" in system:
            return json.dumps(
                {
                    "challenges": ["Switching to microservices adds unnecessary overhead."],
                    "contradictions": [],
                    "unknowns": ["What bottleneck justifies leaving a monolith?"],
                    "recommendation": "Stay with the single FastAPI monolith.",
                    "rationale": "Simpler and lower RAM on Fedora laptop.",
                }
            )
        return "Context recovered: GhostClaw Personal Agent is active."

    orch = CentralOrchestrator(llm=MockLLMClient(responder=responder), memory=memory)
    yield orch
    await store.close()


async def test_orchestrator_end_to_end_cognitive_cycle(
    orchestrator: CentralOrchestrator,
) -> None:
    # 1. Onboarding
    onboard = await orchestrator.handle_user_message(
        "I am building GhostClaw Personal Agent.",
        project_id="gc",
        mode="onboard",
    )
    assert onboard.epistemic_status == EpistemicStatus.CONFIRMED
    assert "intent_discovery" in onboard.routed_to

    # 2. Ambiguous observation -> Intent Discovery asks instead of assuming
    obs = await orchestrator.handle_observation(
        title="rag_paper.pdf",
        summary="Downloaded to ~/Downloads",
        project_id="gc",
        ambiguous=True,
    )
    assert obs.epistemic_status == EpistemicStatus.UNKNOWN
    assert "independent reading" in obs.reply

    # 3. Reasoning Partner challenges a weak proposal
    reason = await orchestrator.handle_user_message(
        "Should I split GhostClaw into 6 microservices?",
        project_id="gc",
        mode="auto",
    )
    assert reason.routed_to == ["reasoning_partner"]
    assert any("microservices" in c.lower() for c in reason.challenges)

    # 4. Work-session recovery
    await orchestrator.work_session.record_checkpoint(
        project_id="gc",
        active_intention="Finalize Milestone 2",
        open_tasks=["Verify orchestrator tests"],
    )
    recover = await orchestrator.handle_user_message(
        "What was I working on? Let's resume.",
        project_id="gc",
        mode="auto",
    )
    assert recover.routed_to == ["work_session"]
    assert "GhostClaw" in recover.reply

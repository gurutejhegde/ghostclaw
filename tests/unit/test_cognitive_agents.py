"""Unit tests for IntentDiscoveryAgent and ReasoningPartnerAgent."""

import json
from pathlib import Path

import pytest

from ghostclaw.agents.intent_discovery import IntentDiscoveryAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.reasoning_partner import ReasoningPartnerAgent
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus, NodeType


@pytest.fixture
async def memory_agent(tmp_path: Path) -> MemoryAgent:
    store = IntentionGraphStore(tmp_path / "cognitive_agents.db")
    await store.initialize()
    agent = MemoryAgent(store)
    yield agent
    await store.close()


async def test_intent_discovery_onboarding_and_clarification(
    memory_agent: MemoryAgent,
) -> None:
    def responder(prompt: str, system: str) -> str:
        if "onboarding" in prompt.lower():
            return json.dumps(
                {
                    "confirmed_facts": [
                        {
                            "title": "Build GhostClaw V1",
                            "content": "Local-first personal cognitive agent",
                            "node_type": "project",
                        }
                    ],
                    "follow_up_questions": ["Which Linux tools do you use most daily?"],
                    "reply": "I've recorded your GhostClaw V1 project.",
                }
            )
        return json.dumps(
            {
                "hypothesis": "Tutorial might support GhostClaw V1.",
                "question": "Is this ML tutorial for GhostClaw V1, or independent learning?",
            }
        )

    llm = MockLLMClient(responder=responder)
    agent = IntentDiscoveryAgent(llm=llm, memory=memory_agent)

    onboard_res = await agent.onboard_step(
        "I am building GhostClaw V1, a local-first personal cognitive agent.",
        project_id="proj_gc",
    )
    assert onboard_res.epistemic_status == EpistemicStatus.CONFIRMED
    assert len(onboard_res.created_node_ids) == 1
    assert len(onboard_res.clarification_questions) == 1

    clarify_res = await agent.clarify_observation(
        observation_title="ml_tutorial.pdf",
        observation_summary="Downloaded to ~/Downloads",
        project_id="proj_gc",
    )
    assert clarify_res.epistemic_status == EpistemicStatus.UNKNOWN
    assert "independent learning" in clarify_res.response_text

    bundle = await memory_agent.get_project_context(project_id="proj_gc")
    assert len(bundle.confirmed) == 1
    assert len(bundle.hypotheses) == 1
    assert len(bundle.unknowns) == 1


async def test_reasoning_partner_challenges_contradiction(
    memory_agent: MemoryAgent,
) -> None:
    await memory_agent.record_user_fact(
        node_type=NodeType.DECISION,
        title="100% Free V1 Constraint",
        content="No paid vector databases or paid cloud APIs in V1.",
        project_id="proj_gc",
    )

    llm = MockLLMClient(
        responder=lambda p, s: json.dumps(
            {
                "challenges": ["Adding a hosted paid vector DB violates your 100% free rule."],
                "contradictions": ["Conflicts with confirmed decision: 100% Free V1 Constraint."],
                "unknowns": ["Do you actually have >100k nodes where SQLite FTS5 falls short?"],
                "recommendation": "Keep SQLite FTS5 for V1 and benchmark before adding vector DBs.",
                "rationale": "Preserves zero-cost local-first architecture.",
            }
        )
    )
    partner = ReasoningPartnerAgent(llm=llm, memory=memory_agent)
    result = await partner.analyze(
        "Let's subscribe to a hosted Pinecone cluster for GhostClaw memory.",
        project_id="proj_gc",
    )

    assert result.epistemic_status == EpistemicStatus.HYPOTHESIS
    assert len(result.challenges) == 2
    assert any("100% free" in c.lower() for c in result.challenges)
    assert len(result.clarification_questions) == 1

    # Unknown gap should be persisted as UNKNOWN, never CONFIRMED
    bundle = await memory_agent.get_project_context(project_id="proj_gc")
    assert len(bundle.unknowns) == 1
    assert len(bundle.confirmed) == 1

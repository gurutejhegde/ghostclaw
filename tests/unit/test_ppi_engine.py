"""Unit and integration tests for GhostClaw's Personal Performance Intelligence (PPI)."""

from datetime import timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.api.app import create_app
from ghostclaw.config import Settings
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import EpistemicStatus, LifecycleState, NodeType, utc_now
from ghostclaw.ppi.engine import PerformanceIntelligenceEngine
from ghostclaw.ppi.models import ActivityCategory, FeedbackOutcome


async def test_ppi_time_bottleneck_procrastination_and_feedback_learning(
    tmp_path: Path,
) -> None:
    store = IntentionGraphStore(tmp_path / "ppi.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        ppi = PerformanceIntelligenceEngine(memory=memory, llm=MockLLMClient())

        # Create a confirmed goal and age its updated_at to 5 days ago
        stale_goal = await memory.record_user_fact(
            node_type=NodeType.INTENTION,
            title="Ship Rust CLI",
            project_id="proj_rust",
        )
        old_ts = (utc_now() - timedelta(days=5)).isoformat()
        await store.conn.execute(
            "UPDATE nodes SET updated_at = ? WHERE id = ?",
            (old_ts, stale_goal.id),
        )
        await store.commit() if hasattr(store, "commit") else await store.conn.commit()

        # Log heavy research vs. zero coding on a different project + habit check-in
        await ppi.record_activity(
            project_id="proj_gc",
            category=ActivityCategory.RESEARCH,
            duration_minutes=120,
            summary="Read agent papers",
        )
        await ppi.record_activity(
            project_id="proj_gc",
            category=ActivityCategory.HABIT,
            duration_minutes=20,
            summary="Daily planning check-in",
            user_confirmed=True,
        )

        review = await ppi.generate_weekly_review(window_days=7, stale_days=3)
        assert review.epistemic_status == EpistemicStatus.HYPOTHESIS
        assert review.total_minutes == 140
        assert review.time_by_category["research"] == 120
        assert review.time_by_project["proj_gc"] == 140

        pattern_keys = {p.key for p in review.patterns}
        assert "research_without_execution" in pattern_keys
        assert "stale_confirmed_goal" in pattern_keys
        assert "habit_active" in pattern_keys
        assert len(review.clarification_questions) >= 1

        rec_keys = {r.key for r in review.recommendations}
        assert "research_without_execution" in rec_keys

        # User marks research recommendation as not helpful -> engine learns and suppresses it
        await ppi.record_feedback(
            recommendation_key="research_without_execution",
            outcome=FeedbackOutcome.NOT_HELPFUL,
            user_note="Deep reading was intentional this week.",
        )
        review_after = await ppi.generate_weekly_review(window_days=7, stale_days=3)
        rec_keys_after = {r.key for r in review_after.recommendations}
        assert "research_without_execution" not in rec_keys_after
    finally:
        await store.close()


async def test_ppi_dynamic_goal_adjustment_requires_approval(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "ppi_adj.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        ppi = PerformanceIntelligenceEngine(memory=memory)

        goal = await memory.record_user_fact(
            node_type=NodeType.INTENTION,
            title="Learn Kubernetes",
            project_id="proj_ops",
        )
        proposal = await ppi.propose_goal_adjustment(
            node_id=goal.id,
            proposed_lifecycle=LifecycleState.PAUSED,
            rationale="0m logged in 14 days while GhostClaw is top priority.",
        )

        # Must remain ACTIVE until user approves
        before = await store.get_node(goal.id)
        assert before is not None and before.lifecycle_state == LifecycleState.ACTIVE

        await memory.approve_and_apply(proposal.id)
        after = await store.get_node(goal.id)
        assert after is not None and after.lifecycle_state == LifecycleState.PAUSED
    finally:
        await store.close()


async def test_orchestrator_and_api_ppi_endpoints(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "ppi_orch.db")
    await store.initialize()
    try:
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=MemoryAgent(store))
        res = await orch.handle_user_message("Give me a weekly review of how am i doing")
        assert res.routed_to == ["ppi_engine"]
        assert res.epistemic_status == EpistemicStatus.HYPOTHESIS
    finally:
        await store.close()

    app = create_app(Settings(data_dir=tmp_path / "api", llm_provider="mock"))
    with TestClient(app) as client:
        act = client.post(
            "/ppi/activity",
            json={
                "project_id": "proj_gc",
                "category": "coding",
                "duration_minutes": 45,
                "summary": "Built PPI",
            },
        )
        assert act.status_code == 200

        rev = client.get("/ppi/review", params={"days": 7})
        assert rev.status_code == 200
        assert rev.json()["total_minutes"] == 45

        fb = client.post(
            "/ppi/feedback",
            json={"recommendation_key": "stale_confirmed_goal", "outcome": "helpful"},
        )
        assert fb.status_code == 200

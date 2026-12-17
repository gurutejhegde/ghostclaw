"""PerformanceIntelligenceEngine — unified behavioural analytics, coaching, and reviews."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.llm.base import LLMClient, LLMProviderError
from ghostclaw.models.epistemic import (
    ActionTier,
    ApprovalItem,
    EpistemicStatus,
    LifecycleState,
    NodeType,
    utc_now,
)
from ghostclaw.ppi.models import (
    ActivityCategory,
    BehaviouralPattern,
    CoachingRecommendation,
    FeedbackOutcome,
    WeeklyReviewReport,
)


class PerformanceIntelligenceEngine:
    """Connects intentions, passive work activity, bottlenecks, feedback, and goal calibration."""

    def __init__(self, *, memory: MemoryAgent, llm: LLMClient | None = None) -> None:
        self.memory = memory
        self.llm = llm

    async def record_activity(
        self,
        *,
        project_id: str | None,
        category: ActivityCategory | str,
        duration_minutes: int,
        summary: str,
        source: str = "manual",
        user_confirmed: bool = False,
        occurred_at: datetime | None = None,
    ) -> str:
        """Record a work-focused activity span into GhostClaw's central store."""
        cat = category.value if isinstance(category, ActivityCategory) else str(category)
        status = EpistemicStatus.CONFIRMED if user_confirmed else EpistemicStatus.OBSERVED
        return await self.memory.store.record_ppi_activity(
            project_id=project_id,
            category=cat,
            duration_minutes=duration_minutes,
            source=source,
            summary=summary,
            epistemic_status=status,
            occurred_at=occurred_at,
        )

    async def record_feedback(
        self,
        *,
        recommendation_key: str,
        outcome: FeedbackOutcome | str,
        user_note: str = "",
    ) -> str:
        """Record user feedback so future recommendations adapt."""
        out_val = outcome.value if isinstance(outcome, FeedbackOutcome) else str(outcome)
        return await self.memory.store.record_ppi_feedback(
            recommendation_key=recommendation_key,
            outcome=out_val,
            user_note=user_note,
        )

    async def propose_goal_adjustment(
        self,
        *,
        node_id: str,
        proposed_title: str | None = None,
        proposed_lifecycle: LifecycleState | None = None,
        rationale: str,
    ) -> ApprovalItem:
        """Queue a dynamic goal adjustment for explicit user approval (never silent)."""
        payload: dict[str, object] = {"rationale": rationale}
        if proposed_title is not None:
            payload["title"] = proposed_title
        if proposed_lifecycle is not None:
            payload["lifecycle_state"] = proposed_lifecycle.value

        return await self.memory.propose_consequential_update(
            proposed_by="ppi_engine",
            summary=f"Goal adjustment for {node_id}: {rationale[:100]}",
            target_type="adjust_goal",
            target_id=node_id,
            payload=payload,
            action_tier=ActionTier.USER_CONFIRMED,
        )

    async def generate_weekly_review(
        self,
        *,
        window_days: int = 7,
        project_id: str | None = None,
        stale_days: int = 3,
    ) -> WeeklyReviewReport:
        """Analyze intended vs. actual behaviour and produce a feedback-aware review."""
        now = utc_now()
        since = now - timedelta(days=window_days)
        stale_cutoff = now - timedelta(days=stale_days)

        activities = await self.memory.store.list_ppi_activities(
            since=since, project_id=project_id, limit=500
        )
        all_nodes = await self.memory.store.list_nodes(project_id=project_id, limit=200)
        feedback_rows = await self.memory.store.list_ppi_feedback(limit=200)

        # Track suppressed/disliked recommendation keys from historical feedback
        disliked_keys = {
            r["recommendation_key"]
            for r in feedback_rows
            if r["outcome"] == FeedbackOutcome.NOT_HELPFUL.value
        }

        # 1. Time allocation analysis
        time_by_project: dict[str, int] = defaultdict(int)
        time_by_category: dict[str, int] = defaultdict(int)
        total_minutes = 0
        for act in activities:
            mins = int(act["duration_minutes"])
            total_minutes += mins
            proj_key = act["project_id"] or "unscoped"
            time_by_project[proj_key] += mins
            time_by_category[act["category"]] += mins

        # 2. Compare confirmed intentions/commitments vs outcomes
        confirmed_goals: list[str] = []
        completed_outcomes: list[str] = []
        unfinished_commitments: list[str] = []
        stale_goals: list[str] = []
        failure_notes: list[str] = []

        for node in all_nodes:
            if (
                node.epistemic_status == EpistemicStatus.CONFIRMED
                and node.node_type in {NodeType.INTENTION, NodeType.PROJECT, NodeType.COMMITMENT}
                and node.lifecycle_state == LifecycleState.ACTIVE
            ):
                confirmed_goals.append(node.title)
                proj_mins = time_by_project.get(node.project_id or "unscoped", 0)
                updated_at = node.provenance.updated_at
                if updated_at.tzinfo is None:
                    updated_at = updated_at.replace(tzinfo=UTC)
                if updated_at <= stale_cutoff and proj_mins == 0:
                    stale_goals.append(node.title)

            if node.node_type == NodeType.OUTCOME and node.provenance.updated_at >= since:
                completed_outcomes.append(node.title)

            if (
                node.node_type in {NodeType.COMMITMENT, NodeType.NEXT_ACTION}
                and node.lifecycle_state == LifecycleState.ACTIVE
            ):
                unfinished_commitments.append(node.title)

            kind = str(node.metadata.get("kind", "")).lower()
            if kind in {"failure", "issue", "gotcha", "warning"}:
                failure_notes.append(node.title)

        patterns: list[BehaviouralPattern] = []
        recommendations: list[CoachingRecommendation] = []
        clarifications: list[str] = []

        # 3. Detect research-heavy bottleneck (lots of research vs. little coding/writing)
        research_mins = time_by_category.get(ActivityCategory.RESEARCH.value, 0)
        build_mins = (
            time_by_category.get(ActivityCategory.CODING.value, 0)
            + time_by_category.get(ActivityCategory.WRITING.value, 0)
        )
        if research_mins >= 90 and research_mins > build_mins * 2:
            patterns.append(
                BehaviouralPattern(
                    kind="bottleneck",
                    key="research_without_execution",
                    title="Research outweighs execution",
                    evidence=[
                        f"{research_mins}m spent on research vs. {build_mins}m on coding/writing."
                    ],
                    confidence=0.75,
                    clarification_question=(
                        "Is extra research needed due to an unclear requirement, "
                        "or are you ready for a small prototype?"
                    ),
                )
            )
            if "research_without_execution" not in disliked_keys:
                recommendations.append(
                    CoachingRecommendation(
                        key="research_without_execution",
                        title="Timebox a 30-minute prototype",
                        rationale=(
                            f"You spent {research_mins}m researching vs {build_mins}m building."
                        ),
                        evidence=[f"research={research_mins}m, build={build_mins}m"],
                        action_type="unblock_task",
                    )
                )

        # 4. Detect recurring technical/workflow bottlenecks
        if len(failure_notes) >= 2:
            patterns.append(
                BehaviouralPattern(
                    kind="bottleneck",
                    key="recurring_failures",
                    title="Recurring blockers logged in project memory",
                    evidence=failure_notes[:4],
                    confidence=0.8,
                )
            )
            if "recurring_failures" not in disliked_keys:
                recommendations.append(
                    CoachingRecommendation(
                        key="recurring_failures",
                        title="Review recurring blockers before next coding session",
                        rationale=f"{len(failure_notes)} failure/gotcha notes logged recently.",
                        evidence=failure_notes[:3],
                        action_type="unblock_task",
                    )
                )

        # 5. Detect potential procrastination / stale confirmed goals
        if stale_goals and total_minutes > 0:
            q = (
                f"Active goal '{stale_goals[0]}' had 0m logged over the last {stale_days}+ days "
                f"while {total_minutes}m went elsewhere. Should we pause, rescope, or schedule it?"
            )
            clarifications.append(q)
            patterns.append(
                BehaviouralPattern(
                    kind="procrastination",
                    key="stale_confirmed_goal",
                    title=f"Neglected goal: {stale_goals[0]}",
                    evidence=[
                        f"0m logged for '{stale_goals[0]}' in last {stale_days}+ days.",
                        f"{total_minutes}m logged on other activities.",
                    ],
                    confidence=0.65,
                    clarification_question=q,
                )
            )
            if "stale_confirmed_goal" not in disliked_keys:
                recommendations.append(
                    CoachingRecommendation(
                        key="stale_confirmed_goal",
                        title=f"Recalibrate or schedule '{stale_goals[0]}'",
                        rationale="Goal has been inactive while other work continued.",
                        evidence=[f"0m in {stale_days}+ days"],
                        action_type="adjust_goal",
                        requires_approval=True,
                    )
                )

        # 6. Habit momentum check
        habit_mins = time_by_category.get(ActivityCategory.HABIT.value, 0)
        if habit_mins > 0:
            patterns.append(
                BehaviouralPattern(
                    kind="habit_momentum",
                    key="habit_active",
                    title="Consistent habit check-ins recorded",
                    evidence=[f"{habit_mins}m of habit activity logged in window."],
                    epistemic_status=EpistemicStatus.OBSERVED,
                    confidence=0.9,
                )
            )

        # 7. Narrative synthesis (LLM if available, deterministic fallback otherwise)
        narrative = await self._synthesize_narrative(
            window_days=window_days,
            total_minutes=total_minutes,
            time_by_project=dict(time_by_project),
            confirmed_goals=confirmed_goals,
            patterns=patterns,
            recommendations=recommendations,
        )

        return WeeklyReviewReport(
            window_days=window_days,
            total_minutes=total_minutes,
            time_by_project=dict(time_by_project),
            time_by_category=dict(time_by_category),
            confirmed_goals=confirmed_goals,
            completed_outcomes=completed_outcomes,
            unfinished_commitments=unfinished_commitments,
            patterns=patterns,
            recommendations=recommendations,
            clarification_questions=clarifications,
            narrative_summary=narrative,
            epistemic_status=EpistemicStatus.HYPOTHESIS,
        )

    async def _synthesize_narrative(
        self,
        *,
        window_days: int,
        total_minutes: int,
        time_by_project: dict[str, int],
        confirmed_goals: list[str],
        patterns: list[BehaviouralPattern],
        recommendations: list[CoachingRecommendation],
    ) -> str:
        if self.llm is not None:
            prompt = (
                f"Write a concise, candid, human {window_days}-day performance review.\n"
                f"Total tracked minutes: {total_minutes}\n"
                f"Time by project: {time_by_project}\n"
                f"Confirmed goals: {confirmed_goals}\n"
                f"Detected patterns (hypotheses): {[p.title for p in patterns]}\n"
                f"Recommendations: {[r.title for r in recommendations]}\n"
                "Be encouraging but honest. Separate observed numbers from hypotheses."
            )
            try:
                resp = await self.llm.complete(
                    prompt,
                    system=(
                        "You are GhostClaw's Personal Performance Intelligence coach. "
                        "Focused intelligence first, warm and human tone."
                    ),
                )
                if resp.text.strip():
                    return resp.text.strip()
            except LLMProviderError:
                pass

        parts = [
            f"{window_days}-day review: {total_minutes}m tracked across "
            f"{len(time_by_project)} scope(s)."
        ]
        if patterns:
            parts.append("Patterns: " + "; ".join(p.title for p in patterns) + ".")
        if recommendations:
            parts.append("Suggested next step: " + recommendations[0].title + ".")
        return " ".join(parts)

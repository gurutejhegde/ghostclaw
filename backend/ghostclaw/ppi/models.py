"""Typed models for GhostClaw's Personal Performance Intelligence (PPI) subsystem."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from ghostclaw.models.epistemic import EpistemicStatus, utc_now


class ActivityCategory(StrEnum):
    """Work-focused activity categories for time allocation analysis."""

    CODING = "coding"
    RESEARCH = "research"
    PLANNING = "planning"
    REVIEW = "review"
    WRITING = "writing"
    HABIT = "habit"
    OTHER = "other"


class FeedbackOutcome(StrEnum):
    """User feedback on PPI recommendations so the system learns over time."""

    HELPFUL = "helpful"
    NOT_HELPFUL = "not_helpful"
    DEFERRED = "deferred"
    ADJUSTED = "adjusted"


class BehaviouralPattern(BaseModel):
    """An evidence-backed behavioural pattern (always hypothesis until user confirms)."""

    kind: str  # bottleneck | procrastination | time_drift | habit_momentum
    key: str
    title: str
    evidence: list[str] = Field(default_factory=list)
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    clarification_question: str | None = None


class CoachingRecommendation(BaseModel):
    """A realistic, feedback-aware recommendation grounded in observed evidence."""

    key: str
    title: str
    rationale: str
    evidence: list[str] = Field(default_factory=list)
    action_type: str = "adjust_focus"  # adjust_goal | unblock_task | habit_check | adjust_focus
    requires_approval: bool = False
    approval_id: str | None = None


class WeeklyReviewReport(BaseModel):
    """Unified weekly behavioural & progress review."""

    window_days: int = 7
    generated_at: datetime = Field(default_factory=utc_now)
    total_minutes: int = 0
    time_by_project: dict[str, int] = Field(default_factory=dict)
    time_by_category: dict[str, int] = Field(default_factory=dict)
    confirmed_goals: list[str] = Field(default_factory=list)
    completed_outcomes: list[str] = Field(default_factory=list)
    unfinished_commitments: list[str] = Field(default_factory=list)
    patterns: list[BehaviouralPattern] = Field(default_factory=list)
    recommendations: list[CoachingRecommendation] = Field(default_factory=list)
    clarification_questions: list[str] = Field(default_factory=list)
    narrative_summary: str = ""
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS

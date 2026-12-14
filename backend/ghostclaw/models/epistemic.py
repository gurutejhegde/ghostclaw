"""Core epistemic statuses, Intention Graph models, and invariants for GhostClaw."""

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    """Generate a prefixed unique identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class EpistemicViolationError(ValueError):
    """Raised when an operation violates GhostClaw's epistemic invariants."""


class EpistemicStatus(StrEnum):
    """Distinguishes verified facts from observations, agent reports, and AI hypotheses."""

    CONFIRMED = "confirmed"
    OBSERVED = "observed"
    AGENT_REPORTED = "agent_reported"
    HYPOTHESIS = "hypothesis"
    UNKNOWN = "unknown"


class LifecycleState(StrEnum):
    """Information and intention lifecycle states."""

    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    ABANDONED = "abandoned"
    POSTPONED = "postponed"
    UNCERTAIN = "uncertain"


class NodeType(StrEnum):
    """Typed nodes in the Intention Graph."""

    INTENTION = "intention"
    PROJECT = "project"
    ACTIVITY = "activity"
    KNOWLEDGE = "knowledge"
    RESOURCE = "resource"
    DECISION = "decision"
    COMMITMENT = "commitment"
    OUTCOME = "outcome"
    NEXT_ACTION = "next_action"
    WORK_SESSION = "work_session"


class EdgeType(StrEnum):
    """Typed relationships between Intention Graph nodes."""

    RELATES_TO = "relates_to"
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DECIDED_BY = "decided_by"
    BLOCKED_BY = "blocked_by"
    DERIVED_FROM = "derived_from"
    NEXT_FOR = "next_for"
    PART_OF = "part_of"


class ActionTier(StrEnum):
    """Three-tier autonomy and authorization model."""

    LOW_IMPACT = "low_impact"
    USER_CONFIRMED = "user_confirmed"
    EXPLICITLY_AUTHORIZED = "explicitly_authorized"


class ApprovalStatus(StrEnum):
    """Lifecycle status of an approval queue item."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Provenance(BaseModel):
    """Tracks where a node or edge originated and when it was last updated."""

    source_type: str = Field(..., description="user | agent | observation | mcp")
    source_id: str = Field(..., description="Identifier of the user, agent, or MCP client")
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class GraphNode(BaseModel):
    """A node in GhostClaw's Intention Graph."""

    id: str = Field(default_factory=lambda: new_id("node"))
    node_type: NodeType
    title: str
    content: str = ""
    project_id: str | None = None
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    lifecycle_state: LifecycleState = LifecycleState.ACTIVE
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    metadata: dict[str, Any] = Field(default_factory=dict)
    provenance: Provenance


class GraphEdge(BaseModel):
    """A directed, typed relationship in GhostClaw's Intention Graph."""

    id: str = Field(default_factory=lambda: new_id("edge"))
    source_node_id: str
    target_node_id: str
    edge_type: EdgeType
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    rationale: str = ""
    provenance: Provenance


class WorkSessionCheckpoint(BaseModel):
    """Persisted snapshot for recovering interrupted work sessions."""

    id: str = Field(default_factory=lambda: new_id("sess"))
    project_id: str | None = None
    active_intention: str = ""
    open_files: list[str] = Field(default_factory=list)
    open_tasks: list[str] = Field(default_factory=list)
    last_decision: str = ""
    next_actions: list[str] = Field(default_factory=list)
    summary: str = ""
    epistemic_status: EpistemicStatus = EpistemicStatus.OBSERVED
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class ApprovalItem(BaseModel):
    """Queued request awaiting explicit user confirmation or authorization."""

    id: str = Field(default_factory=lambda: new_id("appr"))
    action_tier: ActionTier = ActionTier.USER_CONFIRMED
    target_type: str
    target_id: str | None = None
    proposed_by: str
    summary: str
    payload: dict[str, Any] = Field(default_factory=dict)
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=utc_now)
    resolved_at: datetime | None = None

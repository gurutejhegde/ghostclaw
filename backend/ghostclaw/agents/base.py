"""Shared base classes and typed contracts for GhostClaw cognitive agents."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.llm.base import LLMClient
from ghostclaw.models.epistemic import EpistemicStatus


class AgentMessage(BaseModel):
    """Typed message passed between the Orchestrator and specialized agents."""

    sender: str
    recipient: str
    content: str
    project_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentResult(BaseModel):
    """Typed structured output returned by a specialized agent."""

    agent_name: str
    response_text: str
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS
    clarification_questions: list[str] = Field(default_factory=list)
    challenges: list[str] = Field(default_factory=list)
    created_node_ids: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class BaseAgent:
    """Base class providing scoped LLM and MemoryAgent access to GhostClaw specialists."""

    name: str = "base_agent"

    def __init__(self, *, llm: LLMClient, memory: MemoryAgent) -> None:
        self.llm = llm
        self.memory = memory

    def working_put(
        self, key: str, value: Any, *, ttl_seconds: float | None = None
    ) -> None:
        """Store ephemeral intermediate state in this agent's working memory."""
        self.memory.working.put(self.name, key, value, ttl_seconds=ttl_seconds)

    def working_get(self, key: str, default: Any = None) -> Any:
        """Read ephemeral state from this agent's working memory."""
        return self.memory.working.get(self.name, key, default)

---
name: multi-agent-engineering
description: >-
  Guidelines for designing and implementing GhostClaw's specialized cognitive
  agents (Orchestrator, Intent Discovery, Observation, Memory, Reasoning Partner,
  Proactive Intelligence, Execution). Use when adding, modifying, or wiring
  agents, agent working memory, or inter-agent workflows.
---

# Multi-Agent Engineering

Defines boundaries, coordination contracts, and epistemic rules for GhostClaw's V1 multi-agent ecosystem.

## When to Use

- Implementing or modifying any GhostClaw cognitive agent or the Central Orchestrator.
- Designing agent-to-agent handoffs, working memory scratchpads, or approval proposals.
- Adding observation adapters or execution actions.

## Engineering Guidelines

1. **Strict Role Separation:**
   - **Central Orchestrator:** Routes requests, manages turn lifecycle, enforces permissions.
   - **Intent Discovery Agent:** Clarifies goals, surfaces `unknown` gaps, asks targeted questions.
   - **Observation Agents (File, Browser, App, Work Session):** Emit `observed` evidence only; never infer `confirmed` intent on their own.
   - **Memory Agent:** Sole owner of persistent SQLite Intention Graph reads/writes.
   - **Reasoning Partner Agent:** Challenges weak assumptions constructively; produces `hypothesis` or `unknown` items rather than agreeing by default.
   - **Proactive Intelligence Agent:** Surfaces timely context/suggestions without unsolicited execution.
   - **Execution Agent:** Executes only within tiered permission boundaries.
2. **Ephemeral Working Memory vs. Central Memory:** Agents may use per-task working memory for clustering or classification, but durable state must be proposed to `MemoryAgent` with explicit provenance and `epistemic_status`.
3. **Structured Contracts:** Pass typed Pydantic models between agents—never untyped dicts for cross-agent boundaries.
4. **Simulated-First Adapters:** Every observation adapter must implement a deterministic `simulated` mode alongside `real` mode.

## Example: Typed Observation Emission

```python
class ObservationEvent(BaseModel):
    adapter: Literal["file", "browser", "app", "work_session"]
    summary: str
    evidence_ref: str
    epistemic_status: Literal["observed"] = "observed"
    project_id: str | None = None
```

## Verification Criteria

- Each agent has unit tests exercising its core contract with `mock` LLM and `simulated` adapters.
- Reasoning Partner tests verify it flags unsupported assumptions instead of rubber-stamping them.
- No agent directly mutates `confirmed` memory or executes side-effecting actions without going through the approval/permission gate.

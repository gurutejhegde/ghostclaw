---
name: mcp-integration
description: >-
  Standards for GhostClaw's first-class MCP gateway (ghostclaw-mcp) connecting
  Claude Code, Google Antigravity, and other MCP-compatible coding agents. Use
  when building, extending, or testing MCP tools, resources, or agent hooks.
---

# GhostClaw MCP Integration

Ensures `ghostclaw-mcp` acts as a clean, project-scoped, provenance-preserving gateway to GhostClaw's central memory.

## When to Use

- Implementing or modifying `ghostclaw-mcp` tools, schemas, or transport (stdio/local).
- Adding project/repository scoping, provenance tagging, or approval-queue integration for external coding agents.
- Creating hook templates for Claude Code or Google Antigravity.

## Engineering Guidelines

1. **Single Shared Gateway:** `ghostclaw-mcp` must call `MemoryAgent` / `IntentionGraphStore` directly. Never maintain a separate MCP database or cache of intentions.
2. **Mandatory Project/Repo Scoping:** Context retrieval (`get_project_context`, `search_intention_graph`) must filter by `repo_path` or `project_id` so coding agents do not receive unrelated personal memories.
3. **Provenance & Epistemic Tagging:** All external agent submissions (`submit_observation`, `report_work_progress`) must be tagged `epistemic_status="agent_reported"` with `agent_name` and timestamp.
4. **Approval-Gated Consequential Writes:** `propose_decision_or_update` must enqueue changes into GhostClaw's Approval Queue rather than directly writing `confirmed` nodes/decisions.
5. **Client-Agnostic MCP:** Use the official `mcp` Python SDK and standard tool schemas so any MCP-compatible client connects without core GhostClaw changes.
6. **Local-First & Free:** Run locally (stdio or loopback) with zero external relay or paid auth service.

## Example: Provenance-Tagged MCP Tool Response

```python
@mcp.tool()
async def submit_observation(
    project_id: str,
    kind: str,
    summary: str,
    evidence: str,
    agent_name: str,
) -> dict[str, str]:
    """Record an agent_reported observation scoped to a project."""
    record = await memory_agent.record_observation(
        project_id=project_id,
        kind=kind,
        summary=summary,
        evidence=evidence,
        epistemic_status="agent_reported",
        source_agent=agent_name,
    )
    return {"id": record.id, "epistemic_status": record.epistemic_status}
```

## Verification Criteria

- Integration tests verify project scoping (project A queries never leak project B's private nodes).
- Integration tests confirm `submit_observation` writes `agent_reported`, while `propose_decision_or_update` creates a pending approval item rather than a `confirmed` decision.
- `ghostclaw-mcp` starts cleanly and responds to `tools/list` via the `mcp` SDK test client.

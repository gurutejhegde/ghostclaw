# GhostClaw MCP Integration (Coding Agent Gateway)

GhostClaw treats external AI coding agents (**Claude Code**, **Google Antigravity**, and future MCP-compatible agents) as first-class collaborators through a dedicated local **Model Context Protocol (MCP)** server (`ghostclaw-mcp`).

## Design Principles

1. **Single Shared Gateway:** MCP reads from and writes through GhostClaw's `MemoryAgent` and `IntentionGraphStore`—never a duplicate memory store.
2. **Project / Repository Scoping:** Context queries are scoped by `repo_path` or `project_id` so coding agents receive relevant intentions, architectural decisions, constraints, and unfinished tasks without leaking unrelated personal memories.
3. **Provenance & Epistemic Tagging:** Submissions from coding agents are recorded as `agent_reported` (with client/agent name and timestamp), never silently promoted to `confirmed`.
4. **Approval-Gated Consequential Writes:** Submitting raw observations/progress is recorded as `agent_reported`, while proposing architectural decisions or modifying confirmed intentions enters GhostClaw's **Approval Queue** for user confirmation.

## Planned MCP Tools (Phase 5)

- `get_project_context(repo_path, project_id?)` — Retrieve scoped intentions, active decisions, constraints, and unfinished tasks.
- `search_intention_graph(query, project_id?, epistemic_filter?)` — Search graph nodes/edges with provenance.
- `submit_observation(project_id, kind, summary, evidence, agent_name)` — Submit `agent_reported` discoveries or progress.
- `propose_decision_or_update(project_id, title, rationale, impact)` — Queue a consequential decision or memory update for user approval.
- `report_work_progress(project_id, completed, unfinished, next_actions)` — Update work-session continuity for context recovery.

## Running `ghostclaw-mcp`

```bash
uv run ghostclaw-mcp
# or
uv run ghostclaw mcp
```

## Hook & Client Templates

- **Google Antigravity:** [antigravity_mcp.json](file:///home/gurutejhegde/projects/ghostclaw/backend/ghostclaw/mcp/hooks/antigravity_mcp.json)
- **Claude Code:** [claude_code_hooks.json](file:///home/gurutejhegde/projects/ghostclaw/backend/ghostclaw/mcp/hooks/claude_code_hooks.json)

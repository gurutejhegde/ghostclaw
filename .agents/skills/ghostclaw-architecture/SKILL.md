---
name: ghostclaw-architecture
description: >-
  Architectural standards and invariants for GhostClaw, a local-first Personal
  Cognitive Agent. Use when designing new modules, modifying system boundaries,
  evaluating dependencies, or reviewing architectural changes in GhostClaw.
---

# GhostClaw Architecture

Enforces GhostClaw's local-first monolith architecture, epistemic discipline, and zero-cost V1 constraints.

## When to Use

- Designing or modifying core GhostClaw modules under `backend/ghostclaw/` or the React/TypeScript UI.
- Proposing new dependencies, storage layers, LLM providers, or background services.
- Reviewing whether a change preserves V1 scope and architectural invariants.

## Engineering Guidelines

1. **Local-First Monolith:** Keep GhostClaw as a single Python 3.12+ FastAPI process (`backend/ghostclaw/`) paired with embedded SQLite (`~/.local/share/ghostclaw/ghostclaw.db`) and a React/TypeScript Web UI. Do not introduce microservices, message brokers, or external hosted databases.
2. **100% Free-to-Operate in V1:** Use only free, open-source components (FastAPI, `aiosqlite`, `mcp`, `psutil`, `watchdog`, Ollama, optional Kairo at `127.0.0.1:8765`). Never assume a cloud API is free or require paid subscriptions.
3. **Provider-Independent LLM Layer:** Route all LLM calls through a provider abstraction supporting `ollama`, `gemini_free`, `openai_compatible`, and `mock` (see `Settings.llm_provider` in `backend/ghostclaw/config.py`). Keep `mock` deterministic for offline tests.
4. **Epistemic Discipline:** Every node and edge in the Intention Graph must carry `epistemic_status` (`confirmed`, `observed`, `agent_reported`, `hypothesis`, `unknown`). No agent may silently promote `hypothesis` or `agent_reported` to `confirmed`.
5. **Single Authoritative Memory:** All agents and the MCP server must read/write through `MemoryAgent` / `IntentionGraphStore`. Never create parallel or duplicate memory stores.
6. **Clarify Before Assuming:** When requirements or module boundaries are ambiguous, ask targeted questions before implementing.

## Example: Provider-Independent Model Call

```python
# Good: depend on an abstract LLMClient protocol, not Ollama HTTP details
class LLMClient(Protocol):
    async def complete(self, prompt: str, *, system: str = "") -> str: ...

# Bad: hardcoding httpx.post("http://localhost:11434/api/generate") inside an agent
```

## Verification Criteria

- `uv run ruff check backend tests` passes with zero errors.
- `uv run pytest` passes offline using `llm_provider="mock"` and `observation_mode="simulated"`.
- No new dependency in `pyproject.toml` requires a paid tier, cloud account, or background daemon beyond Ollama/Kairo (optional).
- No module outside `MemoryAgent` directly opens or mutates `ghostclaw.db`.

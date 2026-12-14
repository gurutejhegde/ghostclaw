# GhostClaw Engineering Rules

Permanent project-level engineering rules for **GhostClaw** (local-first, 100% free-to-operate Personal Cognitive Agent).

## 1. Architecture & Requirements Discipline

1. **Understand before modifying:** Read the relevant architecture docs (`docs/ARCHITECTURE.md`, `docs/MCP_INTEGRATION.md`, `goal.txt`, `additional.txt`) and existing code before changing system behavior.
2. **Do not invent requirements:** Never fabricate features, endpoints, or silently make significant architectural decisions.
3. **Ask when ambiguous:** When requirements, scope, or architectural trade-offs are unclear, ask targeted questions before implementing.
4. **Preserve existing decisions:** Keep established architectural decisions (local-first monolith, SQLite WAL + `FTS5`, epistemic statuses, single `ghostclaw-mcp` gateway, `simulated`-first adapters, 100% free V1 stack) unless a documented reason justifies changing them.

## 2. Design & Code Quality

5. **Modular separation of concerns:** Keep clear boundaries between the Central Orchestrator, specialized Cognitive Agents, `MemoryAgent` / Intention Graph, `ghostclaw-mcp`, Observation Adapters, Execution Gate, and the React/TypeScript UI.
6. **Avoid bloat and overengineering:** Do not introduce unnecessary abstractions, paid or heavy dependencies, or microservices. Prefer simple, maintainable, production-quality open-source solutions.
7. **Use official documentation:** Verify current APIs and framework behavior against official docs (Python 3.12+, FastAPI, `aiosqlite`, `mcp`, Pydantic v2, React, TypeScript, Playwright) rather than guessing deprecated patterns.

## 3. Security, Privacy & Permissions

8. **Permission boundaries are core:** Treat security, privacy, and explicit user authorization as foundational requirements. Observation adapters default to `simulated` mode and only inspect explicitly permitted paths/profiles in `real` mode. Consequential memory writes and executions require approval.

## 4. UI & Product Standards

9. **Accessible, responsive, consistent UI:** Build all frontend interfaces following WCAG AA accessibility (semantic HTML, keyboard navigation, visible focus, reduced motion), responsive layouts, and consistent visual design.

## 5. Testing & Verification

10. **Write tests alongside implementation:** Every new module, agent, MCP tool, or UI flow must ship with automated tests (`pytest` / Playwright).
11. **Verify by execution:** Validate changes by running linters, tests, CLI commands, and browser checks—never by code inspection alone.
12. **Never claim unverified work:** Only report behavior, builds, or tests as working after running them and observing the actual passing output.

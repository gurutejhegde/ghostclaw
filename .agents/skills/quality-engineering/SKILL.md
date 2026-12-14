---
name: quality-engineering
description: >-
  Testing, linting, and execution-based verification standards for GhostClaw. Use
  when writing unit, integration, or E2E tests, debugging regressions, or
  verifying a task before reporting completion.
---

# Quality Engineering

Enforces test-driven development, real execution verification, and zero-fluff quality checks across GhostClaw.

## When to Use

- Writing new backend (`pytest` / `pytest-asyncio`) or frontend (Vitest / Playwright) tests.
- Running pre-completion verification after any code or config change.
- Debugging test failures or flaky async/SQLite/Playwright behavior.

## Engineering Guidelines

1. **Tests Alongside Implementation:** Every new module, agent, MCP tool, or UI flow ships with automated tests in `tests/` (or frontend test suite).
2. **Offline & Deterministic by Default:** Backend tests must run without network, Ollama, or real filesystem side effects using `llm_provider="mock"`, `observation_mode="simulated"`, and `tmp_path` SQLite DBs.
3. **Verify by Execution, Never Inspection Alone:** Run the actual test suite, linter, CLI, or browser check after the final edit. Never claim a feature works based on reading code.
4. **Exact Reporting:** Report the exact commands run, pass/fail counts, and any skipped or mocked scope.
5. **Pair with `superpowers` & `webapp-testing`:** Use `superpowers:test-driven-development`, `superpowers:systematic-debugging`, `superpowers:verification-before-completion`, and `webapp-testing` for Playwright E2E checks.

## Example: Standard Backend Verification Suite

```bash
uv run ruff check backend tests
uv run pytest
uv run ghostclaw version
uv run ghostclaw config
```

## Verification Criteria

- `uv run ruff check backend tests` exits `0`.
- `uv run pytest` exits `0` with all new and existing tests passing (no skipped assertions for changed behavior).
- Frontend changes are verified with build + Playwright (`webapp-testing`) against a running server with zero console/page errors.

---
name: privacy-security
description: >-
  Permission boundaries, data minimization, and execution safety rules for
  GhostClaw. Use when implementing observation adapters, approval queues,
  execution actions, MCP endpoints, or handling user files and browser history.
---

# Privacy & Security

Enforces GhostClaw's core principle: **recommendations are not authorization**; observation and execution are strictly permission-gated.

## When to Use

- Implementing File, Browser, App, or Work Session observation adapters.
- Implementing the Execution Agent, Approval Queue, or `ghostclaw-mcp` write tools.
- Handling secrets, `.env` files, or user-granted filesystem/browser paths.

## Engineering Guidelines

1. **Explicit Allowlists for Observation:**
   - Default `observation_mode` is `simulated`.
   - In `real` mode, only inspect directories in `allowed_watch_dirs` or browser profiles explicitly authorized by the user.
   - Read browser SQLite history from a read-only copy/snapshot—never lock or mutate the browser's live profile DB.
2. **Tiered Execution Gate:**
   - **Tier 1 (Automatic):** Read-only search, summaries, suggestions.
   - **Tier 2 (Approval Queue):** Updating `confirmed` memory, organizing/moving files, applying proposed decisions.
   - **Tier 3 (Explicit Per-Action Authorization):** Running shell commands, modifying system resources, external network writes.
3. **Path & Input Validation:** Canonicalize (`Path.resolve()`) and verify all file paths stay within permitted roots before reading or modifying. Reject path traversal (`..`) and symlinks escaping allowed roots.
4. **Secret Hygiene:** Never log API keys (`GHOSTCLAW_GEMINI_API_KEY`), store secrets in `ghostclaw.db`, or expose secrets via MCP or Web UI responses.

## Example: Path Containment Check

```python
def ensure_within_allowed_dirs(target: Path, allowed_dirs: list[Path]) -> Path:
    resolved = target.resolve()
    for root in allowed_dirs:
        if resolved.is_relative_to(root.resolve()):
            return resolved
    raise PermissionError(f"Path {resolved} is outside user-authorized directories")
```

## Verification Criteria

- Security tests verify path-traversal attempts and unauthorized directory reads raise `PermissionError`.
- Execution tests confirm Tier 2/Tier 3 actions cannot run without an explicit approval record.
- `ghostclaw-mcp` tests confirm secrets and unrelated project memories are never returned.

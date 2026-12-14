---
name: local-first-engineering
description: >-
  Standards for building GhostClaw to run offline-capable, zero-cost, and
  resource-conscious on Fedora Linux (~15 GiB RAM) using Ollama, SQLite, and
  optional local Kairo voice. Use when adding runtime integrations, model
  routing, or system adapters.
---

# Local-First Engineering

Ensures GhostClaw operates reliably on a local Fedora Linux laptop with zero mandatory cloud dependencies.

## When to Use

- Configuring or invoking Ollama (`qwen2.5:3b` / `qwen2.5:7b`), optional free-tier APIs, or Kairo voice (`127.0.0.1:8765`).
- Writing filesystem (`watchdog`), process (`psutil`), git, or browser history adapters.
- Evaluating RAM, CPU, disk, or startup/shutdown behavior.

## Engineering Guidelines

1. **Offline & Zero-Cost Baseline:** Core workflows (chat, Intention Graph, MCP gateway, simulated observation) must work with zero internet access and zero paid API keys.
2. **Fedora Linux & Wayland Reality:**
   - Never rely on X11-only window-title scraping (`xprop`, `xdotool`); on Wayland, inspect permitted workspaces, git repos, and process metadata via `psutil`.
   - Store user data under XDG-compliant paths (`~/.local/share/ghostclaw/`).
3. **Resource Discipline:**
   - Keep core backend + SQLite + UI within ~120–250 MB RAM.
   - Use smaller local models (`qwen2.5:3b`) for routing/classification and load larger models (`qwen2.5:7b`) on-demand.
   - Gracefully degrade when Ollama or Kairo is offline—surface clear status in UI/CLI instead of crashing.
4. **Loopback Binding:** Bind local HTTP servers (`127.0.0.1:8420`) to loopback by default—never `0.0.0.0`.

## Example: Graceful Optional Service Check

```python
async def check_kairo_health(base_url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=1.5) as client:
            resp = await client.get(f"{base_url}/health")
            return resp.status_code == 200
    except httpx.HTTPError:
        return False
```

## Verification Criteria

- Application starts and passes `uv run ghostclaw config` and `uv run pytest` with network disabled and Ollama/Kairo stopped.
- FastAPI server binds to `127.0.0.1` by default.
- No X11-only binaries or paid cloud SDKs are required.

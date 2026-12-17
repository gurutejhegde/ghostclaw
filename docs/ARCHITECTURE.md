# GhostClaw V1 Architecture

## 1. System Overview

GhostClaw V1 is a **local-first monolith** written in Python 3.12+ (FastAPI + `aiosqlite` + official `mcp` SDK) paired with a React/TypeScript Web UI. It runs entirely on a standard Linux laptop (tested for Fedora Linux, 15 GiB RAM) with zero paid services or external databases.

```
[ React + TS Web UI ]  <--->  [ FastAPI + Central Orchestrator ]  <--->  [ Ollama / Free-Tier LLM ]
         ^                                    |
         | (optional)                         v
[ Kairo Voice (:8765) ]        [ Memory Agent + SQLite Intention Graph ]
                                              ^
                                              |
[ Claude Code / Antigravity ] <---> [ GhostClaw MCP Server ]
```

## 2. Epistemic Discipline

Every node and relationship in the Intention Graph carries an `epistemic_status`:

| Status | Meaning | Who Can Set It |
| :--- | :--- | :--- |
| `confirmed` | Explicitly stated or verified by the user | User (directly or via approval) |
| `observed` | Directly detected local activity (e.g., file created, git commit) | Observation Adapters |
| `agent_reported` | Submitted by an external coding agent via MCP | MCP Server (tagged with agent provenance) |
| `hypothesis` | AI-generated interpretation or suggested link | Any cognitive agent |
| `unknown` | Explicitly identified gap requiring clarification | Intent Discovery / Reasoning Partner |

**Invariant:** No agent may silently promote a `hypothesis` to `confirmed`.

## 3. Hybrid Memory Model

- **Centralized Memory (`MemoryAgent`):** Single authoritative SQLite database (`~/.local/share/ghostclaw/ghostclaw.db`) using WAL mode and `FTS5` full-text search. Stores nodes, typed edges, provenance, lifecycle states (`active`, `paused`, `completed`, `abandoned`, `postponed`, `uncertain`), work sessions, and the approval queue.
- **Agent Working Memory:** Ephemeral per-agent/per-task scratchpads for intermediate reasoning (e.g., clustering browser research or batch-classifying downloads) before proposing updates to Central Memory.

## 4. Observation & Execution Safety

- **Simulated First:** All observation adapters support a deterministic `simulated` mode for safe testing before enabling `real` local monitoring.
- **Explicit Permissions:** Real adapters (filesystem `watchdog`, read-only browser SQLite snapshots, `psutil`/git workspace inspection) only inspect paths/profiles explicitly granted by the user.
- **Tiered Execution:**
  1. *Low-impact assistance* (summaries, search, suggestions) — automatic.
  2. *User-confirmed changes* (organizing files, updating confirmed memory) — queued for approval.
  3. *Explicitly authorized execution* (running commands, modifying system resources) — requires explicit per-action authorization.

## 5. Personal Performance Intelligence (PPI)

GhostClaw models goal/habit tracking, time allocation, bottleneck detection, procrastination alerts, feedback learning, weekly reviews, and dynamic goal adjustments as one unified subsystem (`backend/ghostclaw/ppi/`):

- **Evidence over guesses:** Compares `confirmed` intentions/commitments against `observed` activity spans (`ppi_activity_logs`), work sessions, and `audit_log`.
- **Feedback loop:** Stores user responses in `ppi_feedback` so unhelpful recommendations are suppressed in future reviews.
- **Approval-gated calibration:** Dynamic goal adjustments (`propose_goal_adjustment`) enter the Approval Queue rather than silently altering `confirmed` goals.

## 6. Resource Profile & Known V1 Limitations

- **Core RAM:** ~120–250 MB for GhostClaw backend + SQLite + UI.
- **Local LLM (Ollama):** `qwen2.5:3b` (~2–2.5 GB RAM) for routing/classification; `qwen2.5:7b` (~4.5–5.5 GB RAM) on-demand for deep reasoning.
- **Wayland Window Titles:** On Fedora Wayland, arbitrary background apps cannot scrape other window titles; V1's App Adapter uses process/workspace/git inspection instead.
- **Live Browser DOM:** Reading local browser SQLite history provides URLs/titles/timestamps, not live tab DOM content (a browser extension is deferred beyond initial V1).

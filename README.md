# GhostClaw — The Personal Cognitive Agent

> **Think together. Remember everything that matters. Move forward.**

GhostClaw is a local-first, 100% free-to-operate **Personal Cognitive AI System**. Rather than acting as a stateless chatbot, it coordinates specialized AI agents around a persistent **Intention Graph** and **Hybrid Memory** to preserve context across your projects, files, research, and coding sessions.

## Core Philosophy

- **Understand before acting:** Activity is evidence of what happened, not proof of why.
- **Separate facts from hypotheses:** Strictly distinguish `confirmed` facts, `observed` evidence, `agent_reported` observations, `hypothesis` interpretations, and `unknown` gaps.
- **Challenge constructively:** The Reasoning Partner challenges weak assumptions instead of agreeing by default.
- **Keep the user in control:** Recommendations are not authorization. Observation and execution are strictly permission-gated.
- **100% Free & Local-First:** Built on open-source tools, embedded SQLite (`FTS5`), local LLMs via **Ollama** (plus optional free-tier APIs), and optional local voice via **Kairo**.

## Key Capabilities (V1)

- **Multi-Agent Ecosystem:** Central Orchestrator, Intent Discovery, Observation (File, Browser, App, Work Session), Central Memory, Reasoning Partner, Proactive Intelligence, and Approval-Gated Execution.
- **Intention Graph & Context Recovery:** Connects intentions, projects, decisions, resources, and unfinished work so you can resume interrupted sessions immediately.
- **First-Class MCP Gateway (`ghostclaw-mcp`):** Bidirectional integration for Claude Code, Google Antigravity, and any MCP-compatible coding agent—scoped by active project/repository with full provenance.
- **Optional Local Voice:** Integrates with [Kairo](../voice/README.md) (`127.0.0.1:8765`) for local Hinglish/English STT & TTS.

## Quick Start (Development)

```bash
# 1. Install Python 3.12+ environment and dependencies
uv sync

# 2. Verify CLI & tests
uv run ghostclaw version
uv run ghostclaw config
uv run pytest
```

## Documentation

- [Architecture & Epistemic Model](docs/ARCHITECTURE.md)
- [MCP Coding Agent Integration](docs/MCP_INTEGRATION.md)
- [Product Vision](goal.txt) & [V1 Constraints](additional.txt)

## License

Licensed under the [Apache License 2.0](LICENSE).

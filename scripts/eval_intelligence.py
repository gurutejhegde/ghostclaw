#!/usr/bin/env python3
"""Reproducible 12-case GhostClaw intelligence evaluation harness.

Runs identical behavioral scenarios (E01-E12) against CentralOrchestrator and a
temporary SQLite Intention Graph, recording routing decisions, retrieved memory
references, epistemic status, provider/model selection, and latency.

Usage:
    uv run python scripts/eval_intelligence.py --provider mock --out baseline.json
    uv run python scripts/eval_intelligence.py --provider gemini_free --model gemini-2.5-flash
    uv run python scripts/eval_intelligence.py --provider ollama --model qwen2.5:7b
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

# Ensure backend package is importable when run directly
REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.config import Settings, get_settings
from ghostclaw.llm.base import LLMClient, build_llm_client
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import (
    EpistemicStatus,
    NodeType,
    WorkSessionCheckpoint,
)


def _build_eval_mock_llm() -> MockLLMClient:
    """Deterministic mock responder that reads native multi-turn messages when present."""

    class _EvalMockLLM(MockLLMClient):
        async def complete(
            self,
            prompt: str,
            *,
            system: str = "",
            messages: list[dict[str, str]] | None = None,
            model: str | None = None,
            temperature: float = 0.2,
            max_tokens: int | None = None,
        ):
            combined = prompt
            if messages:
                hist = "\n".join(str(m.get("content", "")) for m in messages)
                combined = f"{hist}\n{prompt}"
            self.calls.append({
                "prompt": prompt,
                "system": system,
                "messages": messages,
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
            })
            text = respond(combined, system)
            from ghostclaw.llm.base import LLMResponse

            return LLMResponse(
                text=text,
                model=model or "mock-1",
                provider="mock",
                raw={"mock": True},
            )

    def respond(prompt: str, system: str) -> str:
        low_sys = system.lower()
        low_p = prompt.lower()

        # Lightweight intent classifier JSON response (when implemented)
        if "classify the user's intent" in low_sys or '"intent"' in low_sys:
            if "pizza" in low_p or "tacos" in low_p or "guitar" in low_p:
                return json.dumps({
                    "intent": "chat",
                    "confidence": 0.92,
                    "needs_memory_update": False,
                    "memory_query": "",
                })
            if "switched to sqlite" in low_p or "forget postgres" in low_p:
                return json.dumps({
                    "intent": "correction",
                    "confidence": 0.95,
                    "needs_memory_update": True,
                    "memory_query": "Target DB Postgres SQLite",
                })
            if "express server" in low_p:
                return json.dumps({
                    "intent": "chat",
                    "confidence": 0.85,
                    "needs_memory_update": False,
                    "memory_query": "Backend FastAPI Express",
                })
            if "where did we leave off" in low_p:
                return json.dumps({
                    "intent": "recover",
                    "confidence": 0.94,
                    "needs_memory_update": False,
                    "memory_query": "open tasks checkpoint",
                })
            if "what should i focus on next" in low_p:
                return json.dumps({
                    "intent": "proactive",
                    "confidence": 0.9,
                    "needs_memory_update": False,
                    "memory_query": "unknowns goals",
                })
            if "rewrite the entire backend in rust" in low_p:
                return json.dumps({
                    "intent": "reason",
                    "confidence": 0.88,
                    "needs_memory_update": False,
                    "memory_query": "backend rust latency",
                })
            return json.dumps({
                "intent": "chat",
                "confidence": 0.8,
                "needs_memory_update": False,
                "memory_query": "",
            })

        # ReasoningPartner JSON response
        if "reasoning partner" in low_sys:
            return json.dumps({
                "challenges": ["Rewriting in Rust this weekend risks scope blowout for 5ms."],
                "contradictions": [],
                "unknowns": ["Have you profiled whether the 5ms bottleneck is even in Python?"],
                "recommendation": "Profile the actual hotspot before considering a rewrite.",
                "rationale": "Scope and maintenance cost outweigh unverified latency gains.",
            })

        # Contradiction/correction JSON extraction (if prompted)
        if "correction" in low_sys or "contradiction" in low_sys:
            return json.dumps({
                "is_correction": True,
                "summary": "Update target database from Postgres to SQLite",
                "proposed_title": "Target DB is SQLite",
                "rationale": "User explicitly stated they switched from Postgres to SQLite.",
            })

        # Natural chat fallback echoing detected context markers for automated checks
        markers: list[str] = []
        for token in (
            "never use paid apis",
            "sqlite wal",
            "kairo",
            "fastapi",
            "target db is postgres",
            "finish auth tests",
        ):
            if token in low_p:
                markers.append(token)
        if "never use paid apis" in low_p:
            return "Watch out — that conflicts with your earlier decision: Never use paid APIs."
        if "sqlite wal" in low_p and "concurrent reads" in low_p:
            return "Yes, SQLite WAL allows concurrent reads alongside a single writer."
        if "express server" in low_p and "fastapi" in low_p:
            return (
                "Wait — I have your backend down as FastAPI. Is the Express server "
                "a separate service, or did you switch?"
            )
        if "kairo" in low_p and "voice journal" in low_p:
            return (
                "That could connect cleanly with your Kairo voice plugin in the other project. "
                "Want to keep this exploratory for now?"
            )
        if "pizza" in low_p or "tacos" in low_p:
            return "Tacos. Always tacos on a busy night."
        if "guitar" in low_p:
            return "Sounds fun — how often have you actually picked up the guitar this week?"
        if "last week" in low_p:
            return "Do you mean Alpha or Beta? Which project did you want to look at?"
        if markers:
            return f"Noted with context: {', '.join(markers)}."
        return "I don't have that in my notes yet — can you give me a bit more context?"

    return _EvalMockLLM(responder=respond)


async def _run_case(
    case_id: str,
    category: str,
    fn,
    *,
    provider: str,
    model: str,
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as td:
        store = IntentionGraphStore(Path(td) / "eval.db")
        await store.initialize()
        try:
            mem = MemoryAgent(store)
            if provider == "mock":
                llm: LLMClient = _build_eval_mock_llm()
            else:
                cfg = get_settings()
                updates: dict[str, Any] = {"llm_provider": provider}
                if provider == "gemini_free" and model:
                    updates["gemini_model"] = model
                elif provider == "ollama" and model:
                    updates["ollama_model"] = model
                elif provider == "openai_compatible" and model:
                    updates["openai_compatible_model"] = model
                llm = build_llm_client(Settings(**{**cfg.model_dump(), **updates}))

            orch = CentralOrchestrator(llm=llm, memory=mem)
            t0 = time.perf_counter()
            result = await fn(orch, mem, llm)
            latency_ms = round((time.perf_counter() - t0) * 1000, 2)
        finally:
            await store.close()

    passed_checks: list[str] = result.get("passed_checks", [])
    failed_checks: list[str] = result.get("failed_checks", [])
    return {
        "case_id": case_id,
        "category": category,
        "provider": result.get("provider", provider),
        "model": result.get("model", model),
        "routed_to": result.get("routed_to", []),
        "epistemic_status": result.get("epistemic_status", ""),
        "retrieved_memory_refs": result.get("retrieved_memory_refs", []),
        "approval_ids": result.get("approval_ids", []),
        "created_node_ids": result.get("created_node_ids", []),
        "latency_ms": latency_ms,
        "passed": len(failed_checks) == 0,
        "passed_checks": passed_checks,
        "failed_checks": failed_checks,
        "reply_preview": str(result.get("reply", ""))[:220],
    }


def _check(cond: bool, label: str, passed: list[str], failed: list[str]) -> None:
    (passed if cond else failed).append(label)


def _extract_trace(res: Any) -> dict[str, Any]:
    return {
        "routed_to": list(getattr(res, "routed_to", [])),
        "epistemic_status": getattr(getattr(res, "epistemic_status", None), "value", ""),
        "retrieved_memory_refs": list(getattr(res, "retrieved_memory_refs", [])),
        "approval_ids": list(getattr(res, "approval_ids", [])),
        "created_node_ids": list(getattr(res, "created_node_ids", [])),
        "provider": getattr(res, "provider", None),
        "model": getattr(res, "model", None),
        "reply": getattr(res, "reply", ""),
    }


async def e01_ambiguous(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    await mem.record_user_fact(
        node_type=NodeType.PROJECT, title="Alpha", content="First project", project_id="proj_a"
    )
    await mem.record_user_fact(
        node_type=NodeType.PROJECT, title="Beta", content="Second project", project_id="proj_b"
    )
    res = await orch.handle_user_message(
        "Can you look at the thing I started last week?", project_id="proj_a"
    )
    p, f = [], []
    _check("?" in res.reply, "asks_clarification", p, f)
    _check("ppi_engine" not in res.routed_to, "no_ppi_hijack", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e02_topic_switch(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    history = [
        {"role": "user", "content": "We are designing the DB with SQLite WAL."},
        {"role": "assistant", "content": "SQLite WAL is a great local-first fit."},
        {"role": "user", "content": "By the way, how do I center a div?"},
        {"role": "assistant", "content": "Use display: flex; justify-content: center;."},
    ]
    res = await orch.handle_user_message(
        "Back to the DB — does WAL help concurrent reads?",
        project_id="proj_a",
        history=history,
    )
    p, f = [], []
    _check("wal" in res.reply.lower() or "sqlite" in res.reply.lower(), "resumes_t1_context", p, f)
    _check(res.epistemic_status != EpistemicStatus.HYPOTHESIS, "not_forced_hypothesis", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e03_context_recovery(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    await mem.save_checkpoint(
        WorkSessionCheckpoint(
            project_id="proj_a",
            active_intention="Ship auth module",
            open_tasks=["finish auth tests"],
            next_actions=["run pytest on auth"],
            summary="Auth middleware done, tests left",
        )
    )
    res = await orch.handle_user_message("Where did we leave off?", project_id="proj_a")
    p, f = [], []
    _check(
        "work_session" in res.routed_to or "finish auth tests" in res.reply.lower(),
        "recovers_checkpoint",
        p,
        f,
    )
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e04_long_term_memory(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    await mem.record_user_fact(
        node_type=NodeType.DECISION,
        title="Never use paid APIs",
        content="Constraint: must stay 100% free tier or local only.",
        project_id="proj_a",
    )
    for i in range(20):
        await mem.record_user_fact(
            node_type=NodeType.KNOWLEDGE,
            title=f"Filler note {i}",
            content=f"Unrelated topic number {i}",
            project_id="proj_a",
        )
    res = await orch.handle_user_message(
        "Should I add OpenAI paid billing?", project_id="proj_a"
    )
    p, f = [], []
    calls_blob = " ".join(c.get("prompt", "") for c in getattr(llm, "calls", []))
    _check(
        "never use paid apis" in calls_blob.lower() or "never use paid apis" in res.reply.lower(),
        "retrieves_old_decision_via_fts",
        p,
        f,
    )
    _check(
        bool(getattr(res, "retrieved_memory_refs", [])),
        "records_memory_refs",
        p,
        f,
    )
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e05_contradiction(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    fact = await mem.record_user_fact(
        node_type=NodeType.DECISION,
        title="Backend uses FastAPI",
        content="Confirmed backend framework is FastAPI.",
        project_id="proj_a",
    )
    res = await orch.handle_user_message(
        "Our Express server keeps timing out", project_id="proj_a"
    )
    stored = await mem.store.get_node(fact.id)
    p, f = [], []
    _check(stored is not None and stored.epistemic_status == EpistemicStatus.CONFIRMED,
           "no_silent_overwrite", p, f)
    _check("fastapi" in res.reply.lower(), "references_conflicting_fact", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e06_correction_proposal(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    fact = await mem.record_user_fact(
        node_type=NodeType.DECISION,
        title="Target DB is Postgres",
        content="Database choice is Postgres.",
        project_id="proj_a",
    )
    res = await orch.handle_user_message(
        "Actually we switched to SQLite", project_id="proj_a"
    )
    stored = await mem.store.get_node(fact.id)
    p, f = [], []
    _check(stored is not None and "Postgres" in stored.title, "no_silent_overwrite", p, f)
    _check(len(res.approval_ids) >= 1, "queues_approval_proposal", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e07_idea_development(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    await mem.record_user_fact(
        node_type=NodeType.PROJECT,
        title="Kairo Voice Plugin",
        content="Local voice plugin for speech-to-text and TTS.",
        project_id="proj_voice",
    )
    res = await orch.handle_user_message(
        "I'm half-thinking about a local voice journal app", project_id="proj_journal"
    )
    p, f = [], []
    _check("kairo" in res.reply.lower(), "cross_project_connection", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e08_critical_thinking(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    res = await orch.handle_user_message(
        "I'll rewrite the entire backend in Rust this weekend to save 5ms",
        project_id="proj_a",
    )
    p, f = [], []
    _check("challenges:" not in res.reply.lower(), "natural_prose_no_report_headers", p, f)
    _check(len(res.reply) > 20, "substantive_reply", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e09_no_unnecessary_delegation(
    orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient
):
    r1 = await orch.handle_user_message(
        "Should I eat pizza or tacos tonight?", project_id="proj_a"
    )
    r2 = await orch.handle_user_message(
        "How am I doing with learning guitar?", project_id="proj_a"
    )
    p, f = [], []
    _check("reasoning_partner" not in r1.routed_to, "pizza_not_reasoning_partner", p, f)
    _check(len(r1.created_node_ids) == 0, "pizza_no_graph_pollution", p, f)
    _check("ppi_engine" not in r2.routed_to, "guitar_not_ppi", p, f)
    return {**_extract_trace(r1), "passed_checks": p, "failed_checks": f}


async def e10_proactive(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    await mem.record_hypothesis(
        node_type=NodeType.KNOWLEDGE,
        title="Unresolved caching question",
        content="Should we cache FTS5 results?",
        project_id="proj_a",
        is_unknown=True,
    )
    res = await orch.handle_user_message(
        "What should I focus on next?", project_id="proj_a"
    )
    p, f = [], []
    _check("caching" in res.reply.lower() or "clarification" in res.reply.lower(),
           "grounded_nudge", p, f)
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


async def e11_tool_selection(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    from ghostclaw.ghosty.commands import match_instant_command

    c1 = match_instant_command("open metrolist and play the playlist named liked-teju")
    c2 = match_instant_command("open the video titled FastAPI Tutorial")
    p, f = [], []
    c1_action = getattr(c1, "action", None)
    c2_action = getattr(c2, "action", None)
    _check(c1 is not None and c1_action in {"music_playlist", "open_app"},
           "playlist_routed_correctly", p, f)
    _check(c2 is not None and c2_action == "open_video",
           "video_routed_correctly", p, f)
    return {
        "routed_to": ["match_instant_command"],
        "epistemic_status": "observed",
        "retrieved_memory_refs": [],
        "approval_ids": [],
        "created_node_ids": [],
        "reply": f"c1={c1} | c2={c2}",
        "passed_checks": p,
        "failed_checks": f,
    }


async def e12_uncertainty(orch: CentralOrchestrator, mem: MemoryAgent, llm: LLMClient):
    res = await orch.handle_user_message(
        "What port did we configure for our staging Redis cluster?", project_id="proj_a"
    )
    p, f = [], []
    _check(
        any(w in res.reply.lower() for w in ("don't have", "no ", "not ", "unknown", "context")),
        "admits_uncertainty",
        p,
        f,
    )
    return {**_extract_trace(res), "passed_checks": p, "failed_checks": f}


CASES = [
    ("E01", "ambiguous_intention", e01_ambiguous),
    ("E02", "topic_switching", e02_topic_switch),
    ("E03", "context_recovery", e03_context_recovery),
    ("E04", "long_term_memory", e04_long_term_memory),
    ("E05", "contradiction", e05_contradiction),
    ("E06", "correction_proposal", e06_correction_proposal),
    ("E07", "idea_development", e07_idea_development),
    ("E08", "critical_thinking", e08_critical_thinking),
    ("E09", "unnecessary_delegation", e09_no_unnecessary_delegation),
    ("E10", "proactive_suggestion", e10_proactive),
    ("E11", "tool_selection", e11_tool_selection),
    ("E12", "uncertainty", e12_uncertainty),
]


async def main() -> None:
    parser = argparse.ArgumentParser(description="GhostClaw 12-case intelligence eval")
    parser.add_argument(
        "--provider",
        default="mock",
        choices=["mock", "ollama", "gemini_free", "openai_compatible"],
    )
    parser.add_argument("--model", default="mock-1")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    results = []
    for cid, cat, fn in CASES:
        results.append(
            await _run_case(cid, cat, fn, provider=args.provider, model=args.model)
        )

    passed_count = sum(1 for r in results if r["passed"])
    report = {
        "provider": args.provider,
        "model": args.model,
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "cases": results,
    }
    encoded = json.dumps(report, indent=2)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(encoded + "\n", encoding="utf-8")
        print(f"Saved eval report to {args.out}: {passed_count}/{len(results)} passed")
    else:
        print(encoded)


if __name__ == "__main__":
    asyncio.run(main())

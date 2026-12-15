"""Integration tests for GhostClaw's MCP Server (ghostclaw-mcp)."""

import json
from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.mcp.server import create_mcp_server, resolve_project_scope
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ApprovalStatus, EpistemicStatus, NodeType


def _extract_tool_json(result: object) -> object:
    """Extract JSON payload from MCPServer.call_tool CallToolResult."""
    structured = getattr(result, "structuredContent", None)
    if structured is not None:
        return structured.get("result", structured) if isinstance(structured, dict) else structured
    content = getattr(result, "content", None)
    if isinstance(content, list):
        if not content:
            return []
        text = getattr(content[0], "text", None)
        if text is not None:
            return json.loads(text)
    return result


@pytest.fixture
async def mcp_env(tmp_path: Path):
    store = IntentionGraphStore(tmp_path / "mcp_test.db")
    await store.initialize()
    memory = MemoryAgent(store)
    server = create_mcp_server(memory)
    yield server, memory
    await store.close()


async def test_mcp_lists_all_expected_tools(mcp_env) -> None:
    server, _ = mcp_env
    tools = await server.list_tools()
    names = {t.name for t in tools}
    assert names == {
        "get_project_context",
        "search_intention_graph",
        "submit_observation",
        "propose_decision_or_update",
        "report_work_progress",
        "precheck_action",
    }


async def test_mcp_project_scoping_and_isolation(mcp_env) -> None:
    server, memory = mcp_env
    await memory.record_user_fact(
        node_type=NodeType.INTENTION,
        title="Build GhostClaw MCP",
        content="Expose project-scoped tools",
        project_id="repo:ghostclaw",
    )
    await memory.record_user_fact(
        node_type=NodeType.INTENTION,
        title="Private medical reminder",
        content="Personal private memory",
        project_id="personal_private",
    )

    # Omitting both project_id and repo_path must fail
    with pytest.raises(ValueError, match="Either 'project_id' or 'repo_path'"):
        resolve_project_scope()

    raw = await server.call_tool(
        "get_project_context",
        {"repo_path": "/home/user/projects/ghostclaw"},
    )
    ctx = _extract_tool_json(raw)
    assert ctx["project_id"] == "repo:ghostclaw"
    titles = [n["title"] for n in ctx["confirmed"]]
    assert "Build GhostClaw MCP" in titles
    assert "Private medical reminder" not in titles

    search_raw = await server.call_tool(
        "search_intention_graph",
        {"query": "Private", "repo_path": "/home/user/projects/ghostclaw"},
    )
    assert _extract_tool_json(search_raw) == []


async def test_mcp_observation_progress_and_approval_gating(mcp_env) -> None:
    server, memory = mcp_env

    obs_raw = await server.call_tool(
        "submit_observation",
        {
            "project_id": "proj_gc",
            "kind": "activity",
            "summary": "Added FTS5 triggers",
            "evidence": "All 7 unit tests pass",
            "agent_name": "claude-code",
        },
    )
    obs = _extract_tool_json(obs_raw)
    assert obs["epistemic_status"] == EpistemicStatus.AGENT_REPORTED.value
    assert obs["source_id"] == "claude-code"

    prop_raw = await server.call_tool(
        "propose_decision_or_update",
        {
            "project_id": "proj_gc",
            "title": "Use MCPServer v2",
            "rationale": "Installed mcp==2.3.0 uses MCPServer",
            "impact": "Consistent tool schemas",
            "agent_name": "antigravity",
        },
    )
    prop = _extract_tool_json(prop_raw)
    assert prop["status"] == ApprovalStatus.PENDING.value

    # Decision must NOT be confirmed before user approves
    ctx_before = await memory.get_project_context(project_id="proj_gc")
    assert ctx_before.confirmed == []
    assert len(ctx_before.agent_reported) == 1

    # Approve and verify decision is now confirmed
    await memory.approve_and_apply(prop["approval_id"])
    ctx_after = await memory.get_project_context(project_id="proj_gc")
    assert len(ctx_after.confirmed) == 1
    assert ctx_after.confirmed[0].title == "Use MCPServer v2"

    prog_raw = await server.call_tool(
        "report_work_progress",
        {
            "project_id": "proj_gc",
            "completed": ["MCP server implemented"],
            "unfinished": ["Build FastAPI endpoints"],
            "next_actions": ["Wire /chat and /approvals"],
            "agent_name": "antigravity",
            "summary": "MCP Milestone 3",
        },
    )
    prog = _extract_tool_json(prog_raw)
    assert prog["epistemic_status"] == EpistemicStatus.AGENT_REPORTED.value
    recovered = await memory.recover_context("proj_gc")
    assert recovered is not None
    assert recovered.open_tasks == ["Build FastAPI endpoints"]


async def test_mcp_progressive_disclosure_and_precheck(mcp_env) -> None:
    server, memory = mcp_env
    await memory.record_user_fact(
        node_type=NodeType.DECISION,
        title="Use SQLite WAL mode",
        content="Keep database local-first in graph_store.py",
        project_id="proj_gc",
    )
    await server.call_tool(
        "submit_observation",
        {
            "project_id": "proj_gc",
            "kind": "failure",
            "summary": "Do not use FTS5 unescaped queries on graph_store.py",
            "evidence": "Failed on colons and dashes before _fts_escape",
            "agent_name": "claude-code",
        },
    )

    # L1 compact mode omits content and latest_session
    l1 = _extract_tool_json(
        await server.call_tool(
            "get_project_context",
            {"project_id": "proj_gc", "detail_level": "L1"},
        )
    )
    assert l1["detail_level"] == "L1"
    assert "content" not in l1["confirmed"][0]

    # L3 full mode includes metadata and source
    l3 = _extract_tool_json(
        await server.call_tool(
            "get_project_context",
            {"project_id": "proj_gc", "detail_level": "L3"},
        )
    )
    assert "source" in l3["confirmed"][0]

    # precheck_action warns about prior failure on graph_store.py
    check = _extract_tool_json(
        await server.call_tool(
            "precheck_action",
            {
                "project_id": "proj_gc",
                "proposed_action": "Modify FTS5 query in graph_store.py",
                "target_files": ["graph_store.py"],
            },
        )
    )
    assert check["safe_to_proceed"] is False
    assert len(check["warnings"]) >= 1
    assert len(check["relevant_decisions"]) >= 1

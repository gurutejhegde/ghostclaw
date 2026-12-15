"""Unit tests for natural-language app, URL, and media action routing."""

from pathlib import Path

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.llm.mock_provider import MockLLMClient
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ApprovalStatus


async def test_natural_language_actions_queue_for_approval(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "nl_actions.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        orch = CentralOrchestrator(llm=MockLLMClient(), memory=memory)

        app_res = await orch.handle_user_message("open firefox")
        assert app_res.routed_to == ["execution"]
        assert len(app_res.approval_ids) == 1

        media_res = await orch.handle_user_message("please mute audio")
        assert media_res.routed_to == ["execution"]
        assert len(media_res.approval_ids) == 1

        url_res = await orch.handle_user_message("open https://modelcontextprotocol.io")
        assert url_res.routed_to == ["execution"]
        assert len(url_res.approval_ids) == 1

        # All 3 must be pending, never auto-executed
        pending = await store.list_approvals(status=ApprovalStatus.PENDING)
        assert len(pending) == 3

        # Disallowed binary falls back to normal chat rather than queuing execution
        bad_res = await orch.handle_user_message("open rm")
        assert bad_res.routed_to != ["execution"]
        assert bad_res.approval_ids == []
    finally:
        await store.close()

"""Unit tests for MarkItDownExtractor, chunking, concept extraction, and FileObservationAdapter."""

from pathlib import Path

import pytest

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.extractor import (
    MarkItDownExtractor,
    chunk_markdown,
    extract_concepts,
)
from ghostclaw.observation.file_adapter import FileObservationAdapter


def test_chunk_markdown_and_extract_concepts() -> None:
    text = (
        "# GhostClaw Intention Graph\n\n"
        "SQLite FTS5 powers local retrieval. " * 60
        + "\n## Epistemic Discipline\n\nSeparate confirmed facts from hypotheses.\n"
    )
    chunks = chunk_markdown(text, max_chars=500, overlap=50)
    assert len(chunks) >= 2
    assert all(len(c) <= 500 for c in chunks)

    concepts = extract_concepts(text)
    assert "GhostClaw Intention Graph" in concepts
    assert "Epistemic Discipline" in concepts


def test_markitdown_extractor_handles_md_and_html(tmp_path: Path) -> None:
    md_file = tmp_path / "notes.md"
    md_file.write_text("# FastAPI Architecture\n\nLocal-first monolith.", encoding="utf-8")

    html_file = tmp_path / "article.html"
    html_file.write_text(
        "<html><body><h1>MCP Protocol</h1><p>Bidirectional agent context.</p></body></html>",
        encoding="utf-8",
    )

    extractor = MarkItDownExtractor()
    md_doc = extractor.extract(md_file)
    assert md_doc.extractor_used == "plain"
    assert "FastAPI Architecture" in md_doc.concepts

    html_doc = extractor.extract(html_file)
    assert html_doc.extractor_used == "markitdown"
    assert "MCP Protocol" in html_doc.markdown
    assert "MCP Protocol" in html_doc.concepts


async def test_file_adapter_extract_and_ingest_respects_permissions(tmp_path: Path) -> None:
    store = IntentionGraphStore(tmp_path / "extractor.db")
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        perms = PermissionManager(store)
        adapter = FileObservationAdapter(perms)

        docs_dir = tmp_path / "docs"
        docs_dir.mkdir()
        (docs_dir / "mcp_notes.md").write_text(
            "# Model Context Protocol\n\n## Progressive Disclosure\nKeep context compact.",
            encoding="utf-8",
        )

        # Blocked before grant
        with pytest.raises(PermissionError):
            await adapter.extract_and_ingest(docs_dir, memory, project_id="proj_gc")

        await perms.grant(scope_type="watch_dir", scope_value=str(docs_dir))
        docs = await adapter.extract_and_ingest(docs_dir, memory, project_id="proj_gc")
        assert len(docs) == 1
        assert "Model Context Protocol" in docs[0].concepts

        bundle = await memory.get_project_context(project_id="proj_gc")
        assert len(bundle.observed) == 1
        assert bundle.observed[0].title == "mcp_notes.md"
        assert len(bundle.hypotheses) >= 2
        assert bundle.confirmed == []
    finally:
        await store.close()

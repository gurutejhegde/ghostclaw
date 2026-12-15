"""Permission-gated File Intelligence Observation Adapter with Markdown/concept extraction."""

from __future__ import annotations

from pathlib import Path

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.models.epistemic import EdgeType, EpistemicStatus, NodeType
from ghostclaw.observation.base import ObservationEvent, PermissionManager
from ghostclaw.observation.extractor import (
    DocumentExtractorProtocol,
    ExtractedDocument,
    MarkItDownExtractor,
)


class FileObservationAdapter:
    """Inspects explicitly user-authorized directories and extracts agent-ready Markdown."""

    adapter_name = "file"

    def __init__(
        self,
        permissions: PermissionManager,
        *,
        extractor: DocumentExtractorProtocol | None = None,
    ) -> None:
        self.permissions = permissions
        self.extractor = extractor or MarkItDownExtractor()

    async def scan_directory(
        self,
        directory: Path,
        *,
        project_id: str | None = None,
        limit: int = 20,
    ) -> list[ObservationEvent]:
        """Scan an explicitly permitted directory and emit ObservationEvents."""
        safe_dir = await self.permissions.ensure_permitted(
            scope_type="watch_dir",
            target_path=directory,
        )
        if not safe_dir.is_dir():
            return []

        files = sorted(
            (p for p in safe_dir.iterdir() if p.is_file() and not p.name.startswith(".")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]

        events: list[ObservationEvent] = []
        for fpath in files:
            stat = fpath.stat()
            events.append(
                ObservationEvent(
                    adapter="file",
                    title=fpath.name,
                    summary=f"Observed file '{fpath.name}' ({stat.st_size} bytes) in {safe_dir}",
                    evidence_ref=str(fpath),
                    project_id=project_id,
                    metadata={"size_bytes": stat.st_size, "suffix": fpath.suffix.lower()},
                )
            )
        return events

    async def extract_and_ingest(
        self,
        directory: Path,
        memory: MemoryAgent,
        *,
        project_id: str | None = None,
        limit: int = 10,
    ) -> list[ExtractedDocument]:
        """Read permitted files, extract Markdown + concepts, and link into Intention Graph."""
        safe_dir = await self.permissions.ensure_permitted(
            scope_type="watch_dir",
            target_path=directory,
        )
        if not safe_dir.is_dir():
            return []

        files = sorted(
            (p for p in safe_dir.iterdir() if p.is_file() and not p.name.startswith(".")),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]

        extracted_docs: list[ExtractedDocument] = []
        for fpath in files:
            try:
                doc = self.extractor.extract(fpath)
            except Exception:
                continue

            extracted_docs.append(doc)
            preview = doc.chunks[0][:400] if doc.chunks else ""
            res_node = await memory.record_observation(
                node_type=NodeType.RESOURCE,
                title=doc.title,
                content=preview,
                project_id=project_id,
                source_type="observation",
                source_id="file_adapter",
                epistemic_status=EpistemicStatus.OBSERVED,
                metadata={
                    "path": doc.path,
                    "concepts": doc.concepts,
                    "extractor": doc.extractor_used,
                    "chunk_count": len(doc.chunks),
                },
            )

            for concept in doc.concepts[:5]:
                concept_node = await memory.record_hypothesis(
                    node_type=NodeType.KNOWLEDGE,
                    title=f"Concept: {concept}",
                    content=f"Extracted from {doc.title} ({doc.path})",
                    project_id=project_id,
                    source_id="file_adapter",
                    confidence=0.6,
                )
                await memory.link_nodes(
                    source_node_id=concept_node.id,
                    target_node_id=res_node.id,
                    edge_type=EdgeType.DERIVED_FROM,
                    rationale=f"Extracted via {doc.extractor_used}",
                    source_type="observation",
                    source_id="file_adapter",
                    epistemic_status=EpistemicStatus.HYPOTHESIS,
                )

        return extracted_docs

    async def collect(self, *, project_id: str | None = None) -> list[ObservationEvent]:
        """Collect file observations across all granted 'watch_dir' scopes."""
        grants = await self.permissions.list_grants(scope_type="watch_dir", only_granted=True)
        events: list[ObservationEvent] = []
        for grant in grants:
            events.extend(
                await self.scan_directory(Path(grant.scope_value), project_id=project_id)
            )
        return events

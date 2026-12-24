"""Read-only Directory Intelligence: recursive scan, dedupe, classification, and relationships."""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.models.epistemic import EdgeType, EpistemicStatus, NodeType, new_id, utc_now

IGNORED_DIRS: frozenset[str] = frozenset({
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "dist",
    "build",
    "target",
    ".cache",
})

SENSITIVE_NAMES: frozenset[str] = frozenset({
    ".env",
    ".env.local",
    ".env.production",
    "id_rsa",
    "id_ed25519",
    "credentials.json",
    "secrets.json",
    "token.json",
})

SENSITIVE_EXTS: frozenset[str] = frozenset({".pem", ".key", ".p12", ".pfx", ".kdbx"})

PROJECT_MARKERS: frozenset[str] = frozenset({
    "pyproject.toml",
    "package.json",
    "Cargo.toml",
    "go.mod",
    "pom.xml",
    "Makefile",
    "README.md",
})

_EXT_CATEGORY: dict[str, str] = {
    ".py": "source_code",
    ".ts": "source_code",
    ".tsx": "source_code",
    ".js": "source_code",
    ".jsx": "source_code",
    ".rs": "source_code",
    ".go": "source_code",
    ".java": "source_code",
    ".c": "source_code",
    ".cpp": "source_code",
    ".h": "source_code",
    ".sh": "source_code",
    ".sql": "source_code",
    ".css": "source_code",
    ".html": "source_code",
    ".json": "config",
    ".yaml": "config",
    ".yml": "config",
    ".toml": "config",
    ".ini": "config",
    ".md": "documentation",
    ".txt": "documentation",
    ".rst": "documentation",
    ".pdf": "document",
    ".docx": "document",
    ".doc": "document",
    ".csv": "data",
    ".xlsx": "data",
    ".xls": "data",
    ".pptx": "presentation",
    ".ppt": "presentation",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".svg": "image",
    ".gif": "image",
    ".mp3": "audio",
    ".wav": "audio",
    ".flac": "audio",
    ".m4a": "audio",
    ".mp4": "video",
    ".mkv": "video",
    ".webm": "video",
    ".mov": "video",
    ".zip": "archive",
    ".tar": "archive",
    ".gz": "archive",
    ".7z": "archive",
    ".rar": "archive",
}

_STOPWORDS = frozenset({
    "the", "and", "for", "with", "from", "this", "that", "into", "file", "notes",
    "main", "index", "test", "tests", "app", "src", "data", "copy", "final", "new",
})


class FileRecord(BaseModel):
    """Metadata and inferred classification for a single scanned file."""

    path: str
    rel_path: str
    name: str
    extension: str = ""
    category: str = "other"
    purpose_hint: str = "resource"  # inferred (never confirmed fact)
    project_group: str = ""
    size_bytes: int = 0
    modified_at: str = ""
    accessed_at: str = ""
    sha256: str | None = None
    sensitive: bool = False
    snippet: str = ""
    epistemic_status: EpistemicStatus = EpistemicStatus.OBSERVED


class FileRelationship(BaseModel):
    """Discovered relationship between two files or a file and a project."""

    source: str
    target: str
    relation: str  # duplicate_of | docs_for | same_project | version_of | relates_to
    rationale: str
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS


class DirectoryScanReport(BaseModel):
    """Complete read-only report of a Directory Intelligence scan."""

    scan_id: str = Field(default_factory=lambda: new_id("scan"))
    root_path: str
    status: str = "completed"
    file_count: int = 0
    dir_count: int = 0
    total_bytes: int = 0
    skipped_sensitive: int = 0
    skipped_symlinks: int = 0
    category_counts: dict[str, int] = Field(default_factory=dict)
    detected_projects: list[str] = Field(default_factory=list)
    files: list[FileRecord] = Field(default_factory=list)
    duplicate_groups: list[list[str]] = Field(default_factory=list)
    relationships: list[FileRelationship] = Field(default_factory=list)
    stale_files: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: utc_now().isoformat())


def _is_sensitive(path: Path) -> bool:
    low = path.name.lower()
    if low in SENSITIVE_NAMES or path.suffix.lower() in SENSITIVE_EXTS:
        return True
    if "secret" in low or "password" in low or "credential" in low:
        return True
    return False


def _stream_sha256(path: Path, *, max_bytes: int = 64 * 1024 * 1024) -> str | None:
    """Hash a file in 64 KiB chunks without loading large files into memory."""
    try:
        if path.stat().st_size > max_bytes:
            return None
        h = hashlib.sha256()
        with path.open("rb") as fh:
            while chunk := fh.read(65536):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _classify_purpose(name: str, category: str) -> str:
    low = name.lower()
    if any(k in low for k in ("tutorial", "guide", "learn", "course", "howto", "walkthrough")):
        return "tutorial"
    if any(k in low for k in ("assignment", "homework", "lab", "submission", "report")):
        return "assignment"
    if any(k in low for k in ("readme", "architecture", "spec", "design", "docs")):
        return "documentation"
    if any(k in low for k in ("ref", "paper", "cheatsheet", "manual")):
        return "reference"
    if category == "source_code":
        return "source"
    if category == "archive":
        return "archive"
    return "resource"


def _stem_tokens(name: str) -> set[str]:
    clean = re.sub(r"[_\-\.\s]+", " ", Path(name).stem.lower())
    return {t for t in clean.split() if len(t) >= 3 and t not in _STOPWORDS}


def default_authorized_scan_dirs(cwd: Path | None = None) -> list[Path]:
    """Return user-authorized default scan roots: Downloads, Documents, and launch cwd."""
    candidates = [
        Path.home() / "Downloads",
        Path.home() / "Documents",
        (cwd or Path.cwd()),
    ]
    roots: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            continue
        if resolved.is_dir() and resolved not in seen:
            seen.add(resolved)
            roots.append(resolved)
    return roots


def _safe_text_snippet(path: Path, category: str) -> str:
    if category in {"documentation", "source_code", "config"}:
        try:
            if path.stat().st_size > 256 * 1024:
                return ""
            raw = path.read_text(encoding="utf-8", errors="ignore")[:320]
            return re.sub(r"\s+", " ", raw).strip()
        except OSError:
            return ""
    # Extract bounded snippet from PDF/DOCX/PPTX/XLSX via MarkItDownExtractor
    if path.suffix.lower() in {".pdf", ".docx", ".pptx", ".xlsx"}:
        try:
            if path.stat().st_size > 10 * 1024 * 1024:
                return ""
            from ghostclaw.observation.extractor import MarkItDownExtractor

            doc = MarkItDownExtractor().extract(path)
            if doc.chunks:
                return re.sub(r"\s+", " ", doc.chunks[0][:320]).strip()
        except Exception:  # noqa: BLE001
            return ""
    return ""


class DirectoryIntelligenceService:
    """Safe, read-only directory scanner with dedupe, classification, and graph linking."""

    def __init__(self, *, memory: MemoryAgent) -> None:
        self.memory = memory
        self._cancel_flags: dict[str, asyncio.Event] = {}

    def request_cancel(self, scan_id: str) -> bool:
        ev = self._cancel_flags.get(scan_id)
        if ev is not None:
            ev.set()
            return True
        return False

    async def scan(
        self,
        root: Path,
        *,
        project_id: str | None = None,
        max_files: int = 500,
        ingest_to_graph: bool = True,
        stale_days: int = 30,
        scan_id: str | None = None,
    ) -> DirectoryScanReport:
        """Scan root recursively (read-only), detect duplicates/relations, and persist report."""
        resolved_root = root.expanduser().resolve()
        if not resolved_root.is_dir():
            raise FileNotFoundError(f"Directory not found: {resolved_root}")

        sid = scan_id or new_id("scan")
        cancel_ev = asyncio.Event()
        self._cancel_flags[sid] = cancel_ev
        now_ts = datetime.now(UTC).timestamp()
        stale_cutoff = now_ts - (stale_days * 86400)

        files: list[FileRecord] = []
        dir_count = 0
        total_bytes = 0
        skipped_sensitive = 0
        skipped_symlinks = 0
        cat_counts: dict[str, int] = defaultdict(int)
        detected_projects: list[str] = []
        project_roots: list[Path] = []
        size_buckets: dict[int, list[int]] = defaultdict(list)
        stale_files: list[str] = []
        status = "completed"

        try:
            for dirpath, dirnames, filenames in os.walk(resolved_root, followlinks=False):
                if cancel_ev.is_set():
                    status = "cancelled"
                    break
                cur_dir = Path(dirpath)
                # Filter ignored dirs and symlinks pointing outside root
                kept_dirs: list[str] = []
                for d in sorted(dirnames):
                    if d in IGNORED_DIRS:
                        continue
                    sub = cur_dir / d
                    if sub.is_symlink():
                        try:
                            target = sub.resolve()
                            if not target.is_relative_to(resolved_root):
                                skipped_symlinks += 1
                                continue
                        except OSError:
                            skipped_symlinks += 1
                            continue
                    kept_dirs.append(d)
                dirnames[:] = kept_dirs
                dir_count += len(kept_dirs)

                # Detect nested project markers
                if any((cur_dir / m).exists() for m in PROJECT_MARKERS):
                    rel_p = str(cur_dir.relative_to(resolved_root))
                    label = resolved_root.name if rel_p == "." else rel_p
                    if label not in detected_projects:
                        detected_projects.append(label)
                        project_roots.append(cur_dir)

                for fname in sorted(filenames):
                    if len(files) >= max_files:
                        break
                    fpath = cur_dir / fname
                    if fpath.is_symlink():
                        try:
                            target = fpath.resolve()
                            if not target.is_relative_to(resolved_root):
                                skipped_symlinks += 1
                                continue
                        except OSError:
                            skipped_symlinks += 1
                            continue
                    try:
                        st = fpath.stat()
                    except OSError:
                        continue

                    sensitive = _is_sensitive(fpath)
                    if sensitive:
                        skipped_sensitive += 1

                    ext = fpath.suffix.lower()
                    category = _EXT_CATEGORY.get(ext, "other")
                    cat_counts[category] += 1
                    total_bytes += st.st_size
                    rel_path = str(fpath.relative_to(resolved_root))

                    # Nearest detected project group
                    pgroup = resolved_root.name
                    for pr in reversed(project_roots):
                        if fpath.is_relative_to(pr):
                            rp = str(pr.relative_to(resolved_root))
                            pgroup = resolved_root.name if rp == "." else rp
                            break

                    snippet = "" if sensitive else _safe_text_snippet(fpath, category)
                    rec = FileRecord(
                        path=str(fpath),
                        rel_path=rel_path,
                        name=fname,
                        extension=ext,
                        category=category,
                        purpose_hint=_classify_purpose(fname, category),
                        project_group=pgroup,
                        size_bytes=st.st_size,
                        modified_at=datetime.fromtimestamp(st.st_mtime, UTC).isoformat(),
                        accessed_at=datetime.fromtimestamp(st.st_atime, UTC).isoformat(),
                        sensitive=sensitive,
                        snippet=snippet,
                    )
                    idx = len(files)
                    files.append(rec)
                    if st.st_size > 0 and not sensitive:
                        size_buckets[st.st_size].append(idx)
                    if st.st_atime < stale_cutoff:
                        stale_files.append(rel_path)

                if len(files) >= max_files:
                    break
        finally:
            self._cancel_flags.pop(sid, None)

        # Duplicate detection via chunked SHA-256 (only for size collisions)
        duplicate_groups: list[list[str]] = []
        relationships: list[FileRelationship] = []
        for _sz, indices in size_buckets.items():
            if len(indices) < 2:
                continue
            by_hash: dict[str, list[FileRecord]] = defaultdict(list)
            for idx in indices:
                rec = files[idx]
                digest = _stream_sha256(Path(rec.path))
                if digest:
                    rec.sha256 = digest
                    by_hash[digest].append(rec)
            for digest, group in by_hash.items():
                if len(group) >= 2:
                    duplicate_groups.append([g.rel_path for g in group])
                    primary = group[0]
                    for dup in group[1:]:
                        relationships.append(
                            FileRelationship(
                                source=dup.rel_path,
                                target=primary.rel_path,
                                relation="duplicate_of",
                                rationale=f"Identical SHA-256 ({digest[:10]}...)",
                                epistemic_status=EpistemicStatus.OBSERVED,
                            )
                        )

        # Semantic relationship discovery: docs <-> source, versions, shared topic tokens
        token_sets = [_stem_tokens(f.name) for f in files]
        norm_base = [
            re.sub(
                r"[\s_\-]*(?:v\d+|final|draft|copy|backup|\(\d+\))$",
                "",
                Path(f.name).stem.lower(),
            )
            for f in files
        ]
        for i in range(len(files)):
            if len(relationships) >= 80:
                break
            for j in range(i + 1, len(files)):
                if len(relationships) >= 80:
                    break
                a, b = files[i], files[j]
                if a.sha256 and a.sha256 == b.sha256:
                    continue
                if norm_base[i] and norm_base[i] == norm_base[j] and a.extension == b.extension:
                    relationships.append(
                        FileRelationship(
                            source=a.rel_path,
                            target=b.rel_path,
                            relation="version_of",
                            rationale=f"Matching base filename '{norm_base[i]}'",
                            epistemic_status=EpistemicStatus.HYPOTHESIS,
                        )
                    )
                    continue
                shared = token_sets[i] & token_sets[j]
                if not shared:
                    continue
                if (a.category == "documentation" and b.category == "source_code") or (
                    b.category == "documentation" and a.category == "source_code"
                ):
                    relationships.append(
                        FileRelationship(
                            source=a.rel_path,
                            target=b.rel_path,
                            relation="docs_for",
                            rationale=f"Shared term(s): {', '.join(sorted(shared)[:3])}",
                            epistemic_status=EpistemicStatus.HYPOTHESIS,
                        )
                    )
                elif a.project_group != b.project_group and len(shared) >= 2:
                    relationships.append(
                        FileRelationship(
                            source=a.rel_path,
                            target=b.rel_path,
                            relation="relates_to",
                            rationale=f"Shared concept(s): {', '.join(sorted(shared)[:3])}",
                            epistemic_status=EpistemicStatus.HYPOTHESIS,
                        )
                    )

        report = DirectoryScanReport(
            scan_id=sid,
            root_path=str(resolved_root),
            status=status,
            file_count=len(files),
            dir_count=dir_count,
            total_bytes=total_bytes,
            skipped_sensitive=skipped_sensitive,
            skipped_symlinks=skipped_symlinks,
            category_counts=dict(cat_counts),
            detected_projects=detected_projects,
            files=files,
            duplicate_groups=duplicate_groups,
            relationships=relationships,
            stale_files=stale_files[:50],
        )

        # Persist scan history
        await self._save_scan_history(report, project_id=project_id)

        # Optionally ingest deduplicated OBSERVED resource nodes into Intention Graph
        if ingest_to_graph and files:
            await self._ingest_report_nodes(report, project_id=project_id)

        return report

    async def _save_scan_history(
        self, report: DirectoryScanReport, *, project_id: str | None
    ) -> None:
        now = utc_now().isoformat()
        compact_summary = {
            "category_counts": report.category_counts,
            "detected_projects": report.detected_projects[:20],
            "duplicate_groups": report.duplicate_groups[:20],
            "relationships": [r.model_dump(mode="json") for r in report.relationships[:40]],
            "stale_files": report.stale_files[:20],
            "total_bytes": report.total_bytes,
            "skipped_sensitive": report.skipped_sensitive,
            "skipped_symlinks": report.skipped_symlinks,
        }
        import json

        await self.memory.store.conn.execute(
            """
            INSERT INTO directory_scans (
                id, root_path, project_id, status, file_count, dir_count,
                duplicate_groups, relationship_count, summary_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                report.scan_id,
                report.root_path,
                project_id,
                report.status,
                report.file_count,
                report.dir_count,
                len(report.duplicate_groups),
                len(report.relationships),
                json.dumps(compact_summary),
                report.created_at,
                now,
            ),
        )
        await self.memory.store.conn.commit()

    async def list_scan_history(self, *, limit: int = 20) -> list[dict[str, Any]]:
        import json

        async with self.memory.store.conn.execute(
            "SELECT * FROM directory_scans ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["summary"] = json.loads(item.pop("summary_json", "{}"))
            out.append(item)
        return out

    async def _ingest_report_nodes(
        self, report: DirectoryScanReport, *, project_id: str | None
    ) -> None:
        """Deduplicate by path and record top files & relationships in the Intention Graph."""
        existing_nodes = await self.memory.store.list_nodes(
            node_type=NodeType.RESOURCE, limit=500
        )
        by_path: dict[str, str] = {}
        for n in existing_nodes:
            p = n.metadata.get("path")
            if isinstance(p, str):
                by_path[p] = n.id

        rel_to_node_id: dict[str, str] = {}
        for rec in report.files[:60]:
            if rec.sensitive:
                continue
            meta = {
                "path": rec.path,
                "rel_path": rec.rel_path,
                "category": rec.category,
                "purpose_hint": rec.purpose_hint,
                "project_group": rec.project_group,
                "size_bytes": rec.size_bytes,
                "sha256": rec.sha256,
            }
            if rec.path in by_path:
                nid = by_path[rec.path]
                await self.memory.store.update_node(
                    nid,
                    title=rec.name,
                    content=rec.snippet or f"{rec.category} file ({rec.size_bytes} bytes)",
                    metadata=meta,
                )
                rel_to_node_id[rec.rel_path] = nid
            else:
                node = await self.memory.record_observation(
                    node_type=NodeType.RESOURCE,
                    title=rec.name,
                    content=rec.snippet or f"{rec.category} file ({rec.size_bytes} bytes)",
                    project_id=project_id,
                    source_type="observation",
                    source_id="directory_intelligence",
                    epistemic_status=EpistemicStatus.OBSERVED,
                    metadata=meta,
                )
                by_path[rec.path] = node.id
                rel_to_node_id[rec.rel_path] = node.id

        # Link discovered relationships (deduplicated edges skipped safely)
        for rel in report.relationships[:30]:
            src_id = rel_to_node_id.get(rel.source)
            dst_id = rel_to_node_id.get(rel.target)
            if not src_id or not dst_id or src_id == dst_id:
                continue
            edge_type = EdgeType.RELATES_TO
            try:
                await self.memory.link_nodes(
                    source_node_id=src_id,
                    target_node_id=dst_id,
                    edge_type=edge_type,
                    rationale=f"[{rel.relation}] {rel.rationale}",
                    source_type="observation",
                    source_id="directory_intelligence",
                    epistemic_status=rel.epistemic_status,
                )
            except Exception:  # noqa: BLE001
                continue

        # Cross-project idea connection against all other projects in memory
        try:
            from ghostclaw.agents.idea_connector import IdeaConnector

            connector = IdeaConnector(llm=None, memory=self.memory)  # type: ignore[arg-type]
            await connector.connect_ideas(project_id=project_id, max_links=10)
        except Exception:  # noqa: BLE001
            pass

    async def scan_multiple(
        self,
        roots: list[Path],
        *,
        project_id: str | None = None,
        max_files_per_dir: int = 200,
        ingest_to_graph: bool = True,
    ) -> dict[str, Any]:
        """Scan multiple authorized directories read-only and link across projects."""
        reports: list[dict[str, Any]] = []
        total_files = 0
        total_dupes = 0
        total_rels = 0
        for root in roots:
            if not root.is_dir():
                continue
            rep = await self.scan(
                root,
                project_id=project_id,
                max_files=max_files_per_dir,
                ingest_to_graph=ingest_to_graph,
            )
            total_files += rep.file_count
            total_dupes += len(rep.duplicate_groups)
            total_rels += len(rep.relationships)
            reports.append({
                "scan_id": rep.scan_id,
                "root_path": rep.root_path,
                "file_count": rep.file_count,
                "dir_count": rep.dir_count,
                "duplicate_groups": len(rep.duplicate_groups),
                "relationships": len(rep.relationships),
                "detected_projects": rep.detected_projects,
            })
        return {
            "scanned_roots": [r["root_path"] for r in reports],
            "total_files": total_files,
            "total_duplicate_groups": total_dupes,
            "total_relationships": total_rels,
            "reports": reports,
        }

    @staticmethod
    def answer_question(report: DirectoryScanReport, question: str) -> str:
        """Answer common Directory Intelligence questions deterministically from real scan data."""
        q = question.strip().lower()
        if "duplicate" in q:
            if not report.duplicate_groups:
                return "No duplicate files found (checked via SHA-256)."
            lines = [f"- {' == '.join(g)}" for g in report.duplicate_groups[:8]]
            return f"Found {len(report.duplicate_groups)} duplicate group(s):\n" + "\n".join(lines)
        if "not opened" in q or "stale" in q or "old" in q:
            if not report.stale_files:
                return "All scanned files appear to have been accessed recently."
            return f"Unopened recently ({len(report.stale_files)}): " + ", ".join(
                report.stale_files[:10]
            )
        if "tutorial" in q or "belong" in q:
            tuts = [f.rel_path for f in report.files if f.purpose_hint == "tutorial"]
            if not tuts:
                return "No tutorial-like files detected in this scan."
            projects = ", ".join(report.detected_projects[:4]) or "your main project"
            return (
                f"Detected tutorial file(s): {', '.join(tuts[:8])}. "
                f"Suggested destination project(s): {projects}."
            )
        if "related" in q:
            terms = _stem_tokens(question) - {"related", "which", "files", "find", "resources"}
            hits = [
                f.rel_path
                for f in report.files
                if any(t in f.rel_path.lower() or t in f.project_group.lower() for t in terms)
            ]
            if hits:
                return f"Related files ({len(hits)}): " + ", ".join(hits[:12])
            if report.relationships:
                r0 = report.relationships[0]
                return f"Top relationships: {r0.source} <-> {r0.target} ({r0.relation})."
            return "No strongly matching related files found."
        # Default: "What is inside this directory?"
        cats = ", ".join(f"{k}: {v}" for k, v in sorted(report.category_counts.items()))
        projs = ", ".join(report.detected_projects[:5]) or "none detected"
        return (
            f"Scanned {report.file_count} files across {report.dir_count} folders "
            f"({report.total_bytes:,} bytes). Categories: {cats or 'empty'}. "
            f"Projects: {projs}. Duplicates: {len(report.duplicate_groups)}. "
            f"Relationships: {len(report.relationships)}."
        )

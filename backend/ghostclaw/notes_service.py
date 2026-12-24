"""Enhanced Notes & Personal Knowledge Management service.

Stores Markdown bodies safely in ~/Notes/GhostClaw via NotesManager (never silently
rewriting user-authored content) and keeps searchable metadata, tags, backlinks,
pinning, daily notes, and extracted action items in SQLite note_meta.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ghostclaw.execution.manifest import NotesManager
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import utc_now

_WIKILINK_RE = re.compile(r"\[\[([^\]]+)\]\]")
_ACTION_ITEM_RE = re.compile(r"^\s*(?:[-*]\s*\[\s\]|todo:|next:)\s*(.+)$", re.I | re.M)
_WORD_RE = re.compile(r"[a-z0-9]{4,}")
_NOTE_STOP = frozenset({
    "that", "this", "with", "from", "have", "what", "when", "where", "about", "your",
    "note", "notes", "need", "will", "would", "could", "should", "into", "more",
})


class NotesKnowledgeService:
    """Contextual PKM layer over NotesManager + SQLite note_meta."""

    def __init__(self, *, notes_dir: Path, store: IntentionGraphStore) -> None:
        self.manager = NotesManager(notes_dir)
        self.store = store

    @staticmethod
    def extract_action_items(content: str) -> list[str]:
        return [m.group(1).strip()[:160] for m in _ACTION_ITEM_RE.finditer(content)][:20]

    @staticmethod
    def extract_wikilinks(content: str) -> list[str]:
        return sorted(
            {m.group(1).strip() for m in _WIKILINK_RE.finditer(content) if m.group(1).strip()}
        )

    async def create_or_update_note(
        self,
        *,
        title: str,
        content: str,
        category: str = "quick",
        tags: list[str] | None = None,
        project_id: str | None = None,
        pinned: bool = False,
        is_daily: bool = False,
        linked_files: list[str] | None = None,
        append: bool = False,
    ) -> dict[str, Any]:
        """Write a note to disk and update its SQLite metadata index."""
        path = self.manager.write_note(title=title, content=content, append=append)
        full_text = path.read_text(encoding="utf-8", errors="ignore")
        actions = self.extract_action_items(full_text)
        links = self.extract_wikilinks(full_text)
        clean_tags = sorted({t.strip().lower().lstrip("#") for t in (tags or []) if t.strip()})
        now = utc_now().isoformat()

        await self.store.conn.execute(
            """
            INSERT INTO note_meta (
                filename, title, category, tags_json, project_id, pinned, is_daily,
                linked_files_json, linked_notes_json, action_items_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(filename) DO UPDATE SET
                title = excluded.title,
                category = excluded.category,
                tags_json = excluded.tags_json,
                project_id = excluded.project_id,
                pinned = excluded.pinned,
                is_daily = excluded.is_daily,
                linked_files_json = excluded.linked_files_json,
                linked_notes_json = excluded.linked_notes_json,
                action_items_json = excluded.action_items_json,
                updated_at = excluded.updated_at
            """,
            (
                path.name,
                title.strip(),
                category.strip().lower() or "quick",
                json.dumps(clean_tags),
                project_id,
                1 if pinned else 0,
                1 if is_daily else 0,
                json.dumps(linked_files or []),
                json.dumps(links),
                json.dumps(actions),
                now,
            ),
        )
        await self.store.conn.commit()
        return await self.get_note_detail(path.name)

    async def get_or_create_daily_note(self, *, project_id: str | None = None) -> dict[str, Any]:
        today = datetime.now(UTC).date().isoformat()
        title = f"Daily {today}"
        filename = f"{self.manager.slugify(title)}.md"
        existing = self.manager.notes_dir / filename
        if existing.is_file():
            return await self.get_note_detail(filename)
        return await self.create_or_update_note(
            title=title,
            content="## Focus\n- [ ] \n\n## Notes\n\n## Follow-ups\n",
            category="daily",
            tags=["daily"],
            project_id=project_id,
            is_daily=True,
        )

    async def set_pinned(self, filename: str, pinned: bool) -> bool:
        cur = await self.store.conn.execute(
            "UPDATE note_meta SET pinned = ?, updated_at = ? WHERE filename = ?",
            (1 if pinned else 0, utc_now().isoformat(), filename),
        )
        await self.store.conn.commit()
        return cur.rowcount > 0

    async def list_notes(
        self,
        *,
        q: str | None = None,
        category: str | None = None,
        tag: str | None = None,
        project_id: str | None = None,
        pinned_only: bool = False,
    ) -> list[dict[str, Any]]:
        """List notes combining filesystem truth with SQLite metadata index."""
        disk_notes = {p.name: p for p in self.manager.list_notes()}
        async with self.store.conn.execute("SELECT * FROM note_meta") as cur:
            meta_rows = {r["filename"]: dict(r) for r in await cur.fetchall()}

        items: list[dict[str, Any]] = []
        needle = (q or "").strip().lower()
        tag_filter = (tag or "").strip().lower().lstrip("#")

        for fname, fpath in disk_notes.items():
            meta = meta_rows.get(fname)
            if meta is None:
                title = fpath.stem.replace("-", " ").title()
                cat = "quick"
                tags_list: list[str] = []
                proj = None
                pinned = False
                is_daily = fname.startswith("daily-")
                links: list[str] = []
                actions: list[str] = []
                updated = datetime.fromtimestamp(fpath.stat().st_mtime, UTC).isoformat()
            else:
                title = meta["title"]
                cat = meta["category"]
                tags_list = json.loads(meta["tags_json"])
                proj = meta["project_id"]
                pinned = bool(meta["pinned"])
                is_daily = bool(meta["is_daily"])
                links = json.loads(meta["linked_notes_json"])
                actions = json.loads(meta["action_items_json"])
                updated = meta["updated_at"]

            if category and cat != category.lower():
                continue
            if tag_filter and tag_filter not in tags_list:
                continue
            if project_id and proj != project_id:
                continue
            if pinned_only and not pinned:
                continue
            if needle:
                body = fpath.read_text(encoding="utf-8", errors="ignore").lower()
                if (
                    needle not in title.lower()
                    and needle not in fname.lower()
                    and needle not in body
                    and not any(needle in t for t in tags_list)
                ):
                    continue

            items.append({
                "name": fname,
                "path": str(fpath),
                "title": title,
                "category": cat,
                "tags": tags_list,
                "project_id": proj,
                "pinned": pinned,
                "is_daily": is_daily,
                "linked_notes": links,
                "action_items": actions,
                "updated_at": updated,
            })

        items.sort(key=lambda x: (not x["pinned"], x["updated_at"]), reverse=False)
        # Keep pinned first, then most recently updated descending
        pinned_items = sorted(
            (i for i in items if i["pinned"]), key=lambda x: x["updated_at"], reverse=True
        )
        regular_items = sorted(
            (i for i in items if not i["pinned"]), key=lambda x: x["updated_at"], reverse=True
        )
        return pinned_items + regular_items

    async def get_note_detail(self, filename: str) -> dict[str, Any]:
        safe_path = self.manager._safe_note_path(filename)
        if not safe_path.is_file():
            raise FileNotFoundError(f"Note not found: {filename}")
        content = safe_path.read_text(encoding="utf-8", errors="ignore")
        all_notes = await self.list_notes()
        current = next((n for n in all_notes if n["name"] == filename), None)
        title = current["title"] if current else safe_path.stem.replace("-", " ").title()

        # Backlinks (other notes referencing this note title or stem via [[...]])
        t_low = title.lower()
        stem_low = safe_path.stem.lower()
        backlinks = [
            n["name"]
            for n in all_notes
            if n["name"] != filename
            and any(lk.lower() in {t_low, stem_low} for lk in n["linked_notes"])
        ]

        # Related notes via shared significant words (read-only suggestion)
        cur_words = {w for w in _WORD_RE.findall(content.lower()) if w not in _NOTE_STOP}
        related: list[dict[str, Any]] = []
        for other in all_notes:
            if other["name"] == filename:
                continue
            other_path = Path(other["path"])
            if not other_path.is_file():
                continue
            o_text = other_path.read_text(encoding="utf-8", errors="ignore").lower()
            o_words = {w for w in _WORD_RE.findall(o_text) if w not in _NOTE_STOP}
            shared = sorted(cur_words & o_words)
            if len(shared) >= 2:
                related.append({
                    "name": other["name"],
                    "title": other["title"],
                    "shared_terms": shared[:4],
                })

        return {
            "name": filename,
            "path": str(safe_path),
            "title": title,
            "content": content,
            "category": current["category"] if current else "quick",
            "tags": current["tags"] if current else [],
            "project_id": current["project_id"] if current else None,
            "pinned": current["pinned"] if current else False,
            "action_items": self.extract_action_items(content),
            "linked_notes": self.extract_wikilinks(content),
            "backlinks": backlinks,
            "related": related[:5],
        }

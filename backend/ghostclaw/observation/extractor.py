"""Agent-compatible document-to-Markdown extractor, chunker, and concept detector."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Protocol, runtime_checkable
from urllib.parse import urlparse

import httpx
from markitdown import MarkItDown
from pydantic import BaseModel, Field

PLAIN_TEXT_SUFFIXES: frozenset[str] = frozenset(
    {
        ".md",
        ".txt",
        ".py",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".json",
        ".toml",
        ".yaml",
        ".yml",
        ".rs",
        ".go",
        ".sh",
        ".sql",
    }
)

STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "can", "will", "into",
        "use", "used", "using", "about", "when", "where", "which", "what", "how",
        "file", "code", "data", "true", "false", "none", "null", "return", "import",
        "def", "class", "const", "let", "function", "async", "await", "self",
    }
)


class ExtractedDocument(BaseModel):
    """Universal Markdown + concept payload shared across GhostClaw agents and MCP."""

    path: str
    title: str
    suffix: str
    markdown: str
    chunks: list[str] = Field(default_factory=list)
    concepts: list[str] = Field(default_factory=list)
    extractor_used: str = "plain"


@runtime_checkable
class DocumentExtractorProtocol(Protocol):
    """Pluggable extractor interface (markitdown default; optional docling later)."""

    def extract(self, file_path: Path) -> ExtractedDocument: ...


def chunk_markdown(
    text: str,
    *,
    max_chars: int = 1500,
    overlap: int = 150,
) -> list[str]:
    """Split Markdown into bounded overlapping chunks for LLM/MCP retrieval."""
    cleaned = text.strip()
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    chunks: list[str] = []
    start = 0
    step = max(1, max_chars - overlap)
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        chunks.append(cleaned[start:end].strip())
        if end >= len(cleaned):
            break
        start += step
    return chunks


def extract_concepts(markdown: str, *, max_concepts: int = 8) -> list[str]:
    """Deterministically extract key headings and frequent domain terms (zero LLM cost)."""
    concepts: list[str] = []
    seen: set[str] = set()

    # 1. Markdown headings (# Heading)
    for match in re.finditer(r"^#{1,3}\s+(.+)$", markdown, flags=re.MULTILINE):
        heading = match.group(1).strip(" #`*")
        norm = heading.lower()
        if 2 <= len(heading) <= 60 and norm not in seen:
            seen.add(norm)
            concepts.append(heading)
            if len(concepts) >= max_concepts:
                return concepts

    # 2. Frequent meaningful terms (4+ chars, not stopwords)
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}", markdown)
    counts = Counter(t.lower() for t in tokens if t.lower() not in STOPWORDS)
    for term, _ in counts.most_common(max_concepts * 2):
        if term not in seen:
            seen.add(term)
            concepts.append(term)
            if len(concepts) >= max_concepts:
                break
    return concepts


class MarkItDownExtractor:
    """Converts local files into agent-ready Markdown using markitdown or fast UTF-8."""

    def __init__(self, *, max_chars: int = 20000, chunk_size: int = 1500) -> None:
        self.max_chars = max_chars
        self.chunk_size = chunk_size
        self._md = MarkItDown(enable_plugins=False)

    def extract(self, file_path: Path) -> ExtractedDocument:
        """Read and convert file_path into an ExtractedDocument."""
        suffix = file_path.suffix.lower()
        extractor_used = "plain"

        if suffix in PLAIN_TEXT_SUFFIXES:
            raw_text = file_path.read_text(encoding="utf-8", errors="replace")
        else:
            result = self._md.convert(str(file_path))
            raw_text = result.text_content or ""
            extractor_used = "markitdown"

        truncated = raw_text[: self.max_chars]
        chunks = chunk_markdown(truncated, max_chars=self.chunk_size)
        concepts = extract_concepts(truncated)

        return ExtractedDocument(
            path=str(file_path),
            title=file_path.name,
            suffix=suffix,
            markdown=truncated,
            chunks=chunks,
            concepts=concepts,
            extractor_used=extractor_used,
        )

    async def extract_url(
        self,
        url: str,
        *,
        timeout_seconds: float = 20.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> ExtractedDocument:
        """Fetch a web article, paper, or doc URL and convert it to agent-ready Markdown."""
        parsed = urlparse(url.strip())
        if parsed.scheme not in {"http", "https"}:
            raise ValueError(f"Unsupported URL scheme: '{parsed.scheme}'")

        async with httpx.AsyncClient(
            timeout=timeout_seconds,
            follow_redirects=True,
            transport=transport,
        ) as client:
            resp = await client.get(url, headers={"User-Agent": "GhostClaw/0.1"})
            resp.raise_for_status()

        content_type = resp.headers.get("content-type", "").lower()
        suffix = ".html"
        if "pdf" in content_type or parsed.path.lower().endswith(".pdf"):
            suffix = ".pdf"
        elif "markdown" in content_type or parsed.path.lower().endswith(".md"):
            suffix = ".md"
        elif "text/plain" in content_type or parsed.path.lower().endswith(".txt"):
            suffix = ".txt"

        if suffix in PLAIN_TEXT_SUFFIXES:
            raw_text = resp.text
            extractor_used = "plain"
        else:
            import tempfile

            with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
                tmp.write(resp.content)
                tmp.flush()
                result = self._md.convert(tmp.name)
            raw_text = result.text_content or ""
            extractor_used = "markitdown"

        truncated = raw_text[: self.max_chars]
        chunks = chunk_markdown(truncated, max_chars=self.chunk_size)
        concepts = extract_concepts(truncated)
        title = Path(parsed.path).name or parsed.netloc

        return ExtractedDocument(
            path=url,
            title=title,
            suffix=suffix,
            markdown=truncated,
            chunks=chunks,
            concepts=concepts,
            extractor_used=extractor_used,
        )

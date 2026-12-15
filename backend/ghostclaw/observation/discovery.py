"""Local Resource Discovery — matches new projects against local files, repos, and tools."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from pydantic import BaseModel

from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.models.epistemic import EpistemicStatus
from ghostclaw.observation.base import PermissionManager

KNOWN_DEV_TOOLS: dict[str, tuple[str, ...]] = {
    "python3": ("python", "fastapi", "pytest", "ml", "ai", "agent", "script"),
    "uv": ("python", "uv", "package", "fastapi", "agent"),
    "node": ("react", "typescript", "javascript", "node", "vite", "frontend", "web"),
    "npm": ("react", "typescript", "javascript", "frontend", "web"),
    "git": ("repo", "git", "code", "project", "version"),
    "ollama": ("ollama", "llm", "local", "model", "ai", "agent"),
    "docker": ("docker", "container", "compose"),
    "rustc": ("rust", "cargo"),
    "go": ("golang", "go"),
}


class LocalMatch(BaseModel):
    """A locally available resource, workspace, or tool relevant to a user's topic."""

    source_type: str  # intention_graph | app_workspace | installed_tool
    title: str
    location: str
    reason: str
    epistemic_status: EpistemicStatus = EpistemicStatus.HYPOTHESIS


class LocalResourceDiscovery:
    """Finds relevant local resources across permitted scopes and indexed Intention Graph."""

    def __init__(self, memory: MemoryAgent, permissions: PermissionManager) -> None:
        self.memory = memory
        self.permissions = permissions

    @staticmethod
    def _keywords(topic: str) -> list[str]:
        return [t.lower() for t in re.findall(r"[A-Za-z0-9_]{3,}", topic)]

    async def discover_for_topic(
        self,
        topic: str,
        *,
        limit: int = 10,
    ) -> list[LocalMatch]:
        """Search indexed resources, permitted workspaces, and installed tools."""
        matches: list[LocalMatch] = []
        seen_keys: set[str] = set()
        terms = self._keywords(topic)

        # 1. Search previously observed/confirmed nodes & extracted concepts across projects
        if terms:
            nodes = await self.memory.store.search(
                " ".join(terms[:8]), limit=limit, match_any=True
            )
            for node in nodes:
                key = f"node:{node.id}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                location = str(node.metadata.get("path") or node.project_id or node.id)
                matches.append(
                    LocalMatch(
                        source_type="intention_graph",
                        title=node.title,
                        location=location,
                        reason=(
                            f"Matched indexed {node.node_type.value} "
                            f"({node.epistemic_status.value})"
                        ),
                        epistemic_status=EpistemicStatus.HYPOTHESIS,
                    )
                )

        # 2. Check explicitly permitted app_workspace directories
        workspace_grants = await self.permissions.list_grants(
            scope_type="app_workspace", only_granted=True
        )
        for grant in workspace_grants:
            ws_path = Path(grant.scope_value)
            name_lower = ws_path.name.lower()
            if any(t in name_lower for t in terms):
                key = f"ws:{ws_path}"
                if key not in seen_keys:
                    seen_keys.add(key)
                    matches.append(
                        LocalMatch(
                            source_type="app_workspace",
                            title=ws_path.name,
                            location=str(ws_path),
                            reason="Permitted local workspace name matches project topic",
                            epistemic_status=EpistemicStatus.OBSERVED,
                        )
                    )

        # 3. Check locally installed developer tools relevant to topic keywords
        for tool_bin, keywords in KNOWN_DEV_TOOLS.items():
            if any(k in terms for k in keywords):
                resolved = shutil.which(tool_bin)
                if resolved:
                    key = f"tool:{tool_bin}"
                    if key not in seen_keys:
                        seen_keys.add(key)
                        matches.append(
                            LocalMatch(
                                source_type="installed_tool",
                                title=tool_bin,
                                location=resolved,
                                reason="Installed locally and relevant to your stack",
                                epistemic_status=EpistemicStatus.OBSERVED,
                            )
                        )

        return matches[:limit]

"""ExecutionAgent — executes Tier 2/3 actions strictly behind approval & path boundaries."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ghostclaw.agents.base import AgentResult, BaseAgent
from ghostclaw.models.epistemic import (
    ActionTier,
    ApprovalItem,
    ApprovalStatus,
    EpistemicStatus,
    NodeType,
)


def ensure_within_allowed_dirs(target: Path, allowed_dirs: list[Path]) -> Path:
    """Canonicalize target and verify it resides inside an explicitly allowed directory."""
    if not allowed_dirs:
        raise PermissionError("No user-authorized directories are configured.")
    resolved = target.resolve()
    for root in allowed_dirs:
        if resolved.is_relative_to(root.resolve()):
            return resolved
    raise PermissionError(f"Path {resolved} is outside user-authorized directories.")


class ExecutionAgent(BaseAgent):
    """Converts approved intentions into practical actions with strict authorization."""

    name = "execution"
    automation_paused: bool = False

    async def request_action(
        self,
        *,
        action_type: str,
        summary: str,
        payload: dict[str, Any] | None = None,
        action_tier: ActionTier = ActionTier.USER_CONFIRMED,
    ) -> AgentResult:
        """Queue a Tier 2 or Tier 3 action for explicit user approval."""
        if action_tier == ActionTier.LOW_IMPACT:
            return AgentResult(
                agent_name=self.name,
                response_text=f"Low-impact assistance ready: {summary}",
                epistemic_status=EpistemicStatus.OBSERVED,
            )

        item: ApprovalItem = await self.memory.propose_consequential_update(
            proposed_by=self.name,
            summary=summary,
            target_type=action_type,
            payload=payload or {},
            action_tier=action_tier,
        )
        return AgentResult(
            agent_name=self.name,
            response_text=f"Action queued for your approval: {summary}",
            epistemic_status=EpistemicStatus.HYPOTHESIS,
            approval_ids=[item.id],
            metadata={"status": item.status.value, "action_tier": action_tier.value},
        )

    async def execute_approved(
        self,
        approval_id: str,
        *,
        allowed_dirs: list[Path] | None = None,
        notes_dir: Path | None = None,
        manifest_path: Path | None = None,
        dry_run: bool = False,
    ) -> AgentResult:
        """Execute a previously queued action ONLY if it has been explicitly approved."""
        from ghostclaw.execution.app_controller import AppController
        from ghostclaw.execution.manifest import CommandManifest, NotesManager

        if self.automation_paused:
            raise PermissionError("Automation is currently paused (kill switch active).")

        approvals = await self.memory.store.list_approvals()
        item = next((a for a in approvals if a.id == approval_id), None)
        if item is None:
            raise KeyError(f"Approval not found: {approval_id}")
        if item.status != ApprovalStatus.APPROVED:
            raise PermissionError(
                f"Action {approval_id} cannot execute while status is '{item.status.value}'."
            )

        controller = AppController()

        if item.target_type == "save_note":
            target_notes_dir = notes_dir or (Path.home() / "Notes" / "GhostClaw")
            mgr = NotesManager(target_notes_dir)
            title = str(item.payload.get("title", "Quick Note"))
            content = str(item.payload.get("content", ""))
            append = bool(item.payload.get("append", False))
            note_path = mgr.write_note(title=title, content=content, append=append)
            await self.memory.store.record_audit_log(
                action_type="save_note",
                target=str(note_path),
                ok=True,
                detail=f"Saved note '{title}'",
                approval_id=approval_id,
            )
            node = await self.memory.record_user_fact(
                node_type=NodeType.KNOWLEDGE,
                title=f"Note: {title}",
                content=content[:400],
                project_id=item.payload.get("project_id"),
                metadata={"path": str(note_path)},
                source_id=self.name,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=f"Saved note to {note_path}.",
                epistemic_status=EpistemicStatus.CONFIRMED,
                created_node_ids=[node.id],
                metadata={"path": str(note_path)},
            )

        if item.target_type == "run_manifest_command":
            target_manifest = manifest_path or (
                Path.home() / ".config" / "ghostclaw" / "commands.json"
            )
            manifest = CommandManifest(target_manifest)
            cmd_name = str(item.payload.get("command_name", ""))
            raw_cwd = item.payload.get("cwd")
            res = manifest.run(
                cmd_name,
                cwd=Path(raw_cwd) if raw_cwd else None,
                allowed_dirs=allowed_dirs,
                dry_run=dry_run,
            )
            await self.memory.store.record_audit_log(
                action_type="run_manifest_command",
                target=cmd_name,
                command=res.command,
                ok=res.ok,
                detail=res.stdout[:300] or res.stderr[:300],
                approval_id=approval_id,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=res.stdout or f"Command '{cmd_name}' exited ({res.returncode}).",
                epistemic_status=EpistemicStatus.CONFIRMED,
                metadata={"command": res.command, "ok": res.ok, "returncode": res.returncode},
            )

        if item.target_type == "open_app":
            res = controller.open_app(
                str(item.payload.get("app_name", "")),
                args=item.payload.get("args"),
                dry_run=dry_run,
            )
            await self.memory.store.record_audit_log(
                action_type="open_app",
                target=str(item.payload.get("app_name", "")),
                command=res.command,
                ok=res.ok,
                detail=res.message,
                approval_id=approval_id,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=res.message,
                epistemic_status=EpistemicStatus.CONFIRMED,
                metadata={"command": res.command, "ok": res.ok},
            )

        if item.target_type == "open_target":
            res = controller.open_target(
                str(item.payload.get("target", "")),
                allowed_dirs=allowed_dirs,
                dry_run=dry_run,
            )
            await self.memory.store.record_audit_log(
                action_type="open_target",
                target=str(item.payload.get("target", "")),
                command=res.command,
                ok=res.ok,
                detail=res.message,
                approval_id=approval_id,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=res.message,
                epistemic_status=EpistemicStatus.CONFIRMED,
                metadata={"command": res.command, "ok": res.ok},
            )

        if item.target_type == "media_control":
            res = controller.media_control(
                item.payload["action"],
                dry_run=dry_run,
            )
            await self.memory.store.record_audit_log(
                action_type="media_control",
                target=str(item.payload["action"]),
                command=res.command,
                ok=res.ok,
                detail=res.message,
                approval_id=approval_id,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=res.message,
                epistemic_status=EpistemicStatus.CONFIRMED,
                metadata={"command": res.command, "ok": res.ok},
            )

        if item.target_type == "write_project_note":
            raw_path = item.payload.get("path")
            content = str(item.payload.get("content", ""))
            if not raw_path:
                raise ValueError("write_project_note requires 'path' in payload.")
            safe_path = ensure_within_allowed_dirs(Path(raw_path), allowed_dirs or [])
            safe_path.parent.mkdir(parents=True, exist_ok=True)
            safe_path.write_text(content, encoding="utf-8")

            node = await self.memory.record_user_fact(
                node_type=NodeType.OUTCOME,
                title=f"Wrote note: {safe_path.name}",
                content=f"Authorized write to {safe_path}",
                project_id=item.payload.get("project_id"),
                source_id=self.name,
            )
            return AgentResult(
                agent_name=self.name,
                response_text=f"Executed approved note write to {safe_path}.",
                epistemic_status=EpistemicStatus.CONFIRMED,
                created_node_ids=[node.id],
                metadata={"path": str(safe_path)},
            )

        return AgentResult(
            agent_name=self.name,
            response_text=f"Executed approved action '{item.target_type}'.",
            epistemic_status=EpistemicStatus.CONFIRMED,
        )

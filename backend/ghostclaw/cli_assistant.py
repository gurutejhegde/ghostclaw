"""Interactive CLI & Kairo voice assistant loop for GhostClaw."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Literal

from ghostclaw.agents.execution_agent import ExecutionAgent
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator
from ghostclaw.cli_prompt import (
    ChoiceOption,
    build_prompt_session,
    format_bottom_toolbar,
    format_prompt_message,
    interactive_choose,
    is_interactive_tty,
)
from ghostclaw.cli_ui import (
    agent_route_for_turn,
    make_console,
    render_approvals_table,
    render_banner,
    render_discover_table,
    render_help,
    render_nodes_table,
    render_reply,
    render_review,
)
from ghostclaw.config import Settings, get_settings
from ghostclaw.llm import build_llm_client
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ActionTier, ApprovalStatus
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery
from ghostclaw.voice.kairo_bridge import KairoBridgeError, KairoProcessManager, KairoVoiceBridge

ChatMode = Literal["auto", "onboard", "reason", "recover", "proactive", "chat"]


EXECUTION_APPROVAL_TYPES = {
    "open_app",
    "open_target",
    "media_control",
    "save_note",
    "run_manifest_command",
}


async def _apply_or_reject_approval(
    approval_id: str,
    decision: str,
    *,
    memory: MemoryAgent,
    execution: ExecutionAgent,
    allowed_dirs: list[Path],
    cfg: Settings,
) -> None:
    """Apply or reject a queued approval item and print the outcome."""
    if decision == "approve":
        resolved = await memory.approve_and_apply(approval_id)
        print(f"[approved] {resolved.id}: {resolved.summary}")
        if resolved.target_type in EXECUTION_APPROVAL_TYPES:
            exec_res = await execution.execute_approved(
                resolved.id,
                allowed_dirs=allowed_dirs,
                notes_dir=cfg.notes_dir,
                manifest_path=cfg.commands_manifest_path,
            )
            print(f"[executed] {exec_res.response_text}")
    elif decision == "reject":
        await memory.store.resolve_approval(approval_id, ApprovalStatus.REJECTED)
        print(f"[rejected] {approval_id}")


async def _prompt_approval_selector(
    approval_id: str,
    *,
    summary: str,
    memory: MemoryAgent,
    execution: ExecutionAgent,
    allowed_dirs: list[Path],
    cfg: Settings,
) -> None:
    """Offer an inline ↑/↓ + Enter approval prompt when running in an interactive TTY."""
    choice = await interactive_choose(
        f"Action queued: {summary}",
        [
            ChoiceOption("approve", "Approve & execute", "Apply this action now"),
            ChoiceOption("defer", "Defer", "Keep pending in /approvals"),
            ChoiceOption("reject", "Reject", "Dismiss this action"),
        ],
    )
    if choice in {"approve", "reject"}:
        await _apply_or_reject_approval(
            approval_id,
            choice,
            memory=memory,
            execution=execution,
            allowed_dirs=allowed_dirs,
            cfg=cfg,
        )


async def _handle_slash_command(
    line: str,
    *,
    console: object,
    orchestrator: CentralOrchestrator,
    memory: MemoryAgent,
    execution: ExecutionAgent,
    allowed_dirs: list[Path],
    project_id: str,
    mode: ChatMode,
    cfg: Settings,
) -> tuple[bool, str, ChatMode]:
    """Handle local CLI slash commands. Returns (should_exit, project_id, mode)."""
    from rich.console import Console

    con = console if isinstance(console, Console) else make_console()
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/exit", "/quit", "exit", "quit"}:
        return True, project_id, mode

    if cmd == "/project" and arg:
        print(f"[scope] project_id={arg}")
        return False, arg, mode

    if cmd == "/mode":
        if arg in {"auto", "onboard", "reason", "recover", "proactive", "chat"}:
            new_mode: ChatMode = arg  # type: ignore[assignment]
            print(f"[mode] {new_mode}")
            return False, project_id, new_mode
        picked = await interactive_choose(
            "Select cognitive routing mode",
            [
                ChoiceOption("auto", "auto", "Route based on your message"),
                ChoiceOption("onboard", "onboard", "Capture goals & match local files"),
                ChoiceOption("reason", "reason", "Critique plans & assumptions"),
                ChoiceOption("recover", "recover", "Summarize recent work context"),
                ChoiceOption("proactive", "proactive", "Surface next steps & alerts"),
                ChoiceOption("chat", "chat", "Direct conversational assistant"),
            ],
        )
        if picked:
            print(f"[mode] {picked}")
            return False, project_id, picked  # type: ignore[return-value]
        return False, project_id, mode

    if cmd == "/nodes":
        nodes = await memory.store.list_nodes(project_id=project_id, limit=20)
        render_nodes_table(con, nodes, project_id)
        return False, project_id, mode

    if cmd == "/approvals":
        items = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
        render_approvals_table(con, items)
        if items and is_interactive_tty():
            picked_id = await interactive_choose(
                "Select a pending approval to act on",
                [ChoiceOption(it.id, it.summary, it.id) for it in items[:8]]
                + [ChoiceOption("__skip__", "Back", "Leave approvals pending")],
            )
            if picked_id and picked_id != "__skip__":
                target = next((it for it in items if it.id == picked_id), None)
                if target is not None:
                    await _prompt_approval_selector(
                        target.id,
                        summary=target.summary,
                        memory=memory,
                        execution=execution,
                        allowed_dirs=allowed_dirs,
                        cfg=cfg,
                    )
        return False, project_id, mode

    if cmd == "/approve" and arg:
        try:
            resolved = await memory.approve_and_apply(arg)
            print(f"[approved] {resolved.id}: {resolved.summary}")
            if resolved.target_type in {
                "open_app",
                "open_target",
                "media_control",
                "save_note",
                "run_manifest_command",
            }:
                exec_res = await execution.execute_approved(
                    resolved.id,
                    allowed_dirs=allowed_dirs,
                    notes_dir=cfg.notes_dir,
                    manifest_path=cfg.commands_manifest_path,
                )
                print(f"[executed] {exec_res.response_text}")
        except (KeyError, PermissionError, FileNotFoundError, ValueError) as exc:
            print(f"[error] {exc}")
        return False, project_id, mode

    if cmd == "/note" and arg:
        if "|" in arg:
            title, content = [p.strip() for p in arg.split("|", maxsplit=1)]
        else:
            title, content = arg[:50], arg
        queued = await execution.request_action(
            action_type="save_note",
            summary=f"Save note '{title}'",
            payload={"title": title, "content": content, "project_id": project_id},
            action_tier=ActionTier.USER_CONFIRMED,
        )
        print(f"[queued] {queued.response_text} -> run `/approve {queued.approval_ids[0]}`")
        return False, project_id, mode

    if cmd == "/run" and arg:
        queued = await execution.request_action(
            action_type="run_manifest_command",
            summary=f"Run manifest command '{arg}'",
            payload={"command_name": arg},
            action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
        )
        print(f"[queued] {queued.response_text} -> run `/approve {queued.approval_ids[0]}`")
        return False, project_id, mode

    if cmd == "/audit":
        logs = await memory.store.list_audit_logs(limit=10)
        if not logs:
            print("[audit] No executed actions recorded yet.")
        for entry in logs:
            print(f"- [{entry['action_type']}] ok={entry['ok']} target={entry['target']}")
        return False, project_id, mode

    if cmd == "/pause":
        execution.automation_paused = True
        print("[automation] Paused (kill switch active).")
        return False, project_id, mode

    if cmd == "/resume":
        execution.automation_paused = False
        print("[automation] Resumed.")
        return False, project_id, mode

    if cmd == "/open" and arg:
        is_target = arg.startswith(("https://", "http://", "/", "~"))
        action_type = "open_target" if is_target else "open_app"
        payload = {"target": arg} if is_target else {"app_name": arg}
        queued = await execution.request_action(
            action_type=action_type,
            summary=f"Open '{arg}'",
            payload=payload,
            action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
        )
        print(f"[queued] {queued.response_text} -> run `/approve {queued.approval_ids[0]}`")
        return False, project_id, mode

    if cmd == "/media" and arg:
        queued = await execution.request_action(
            action_type="media_control",
            summary=f"Media control: {arg}",
            payload={"action": arg},
            action_tier=ActionTier.EXPLICITLY_AUTHORIZED,
        )
        print(f"[queued] {queued.response_text} -> run `/approve {queued.approval_ids[0]}`")
        return False, project_id, mode

    if cmd == "/clear":
        con.clear()
        pending = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
        recent = await memory.store.list_nodes(project_id=project_id, limit=3)
        render_banner(
            con,
            provider=cfg.llm_provider,
            project_id=project_id,
            mode=mode,
            pending_approvals=len(pending),
            cat_mood="alert" if pending else "awake",
            kairo_ready=cfg.kairo_enabled,
            recent_nodes=recent,
        )
        return False, project_id, mode

    if cmd == "/status":
        ok = await orchestrator.llm.health_check()
        pending = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
        print(
            f"[status] provider={cfg.llm_provider} healthy={ok} "
            f"project={project_id} mode={mode} pending_approvals={len(pending)}"
        )
        return False, project_id, mode

    if cmd == "/discover" and arg:
        discovery = LocalResourceDiscovery(memory, PermissionManager(memory.store))
        matches = await discovery.discover_for_topic(arg, limit=8)
        render_discover_table(con, matches, arg)
        return False, project_id, mode

    if cmd == "/recover":
        res = await orchestrator.handle_user_message(
            "recover", project_id=project_id, mode="recover"
        )
        render_reply(
            con,
            reply=res.reply,
            epistemic_status=res.epistemic_status,
            clarifications=res.clarification_questions,
            approval_ids=res.approval_ids,
        )
        return False, project_id, mode

    if cmd == "/reason" and arg:
        res = await orchestrator.handle_user_message(arg, project_id=project_id, mode="reason")
        render_reply(
            con,
            reply=res.reply,
            epistemic_status=res.epistemic_status,
            clarifications=res.clarification_questions,
            approval_ids=res.approval_ids,
        )
        return False, project_id, mode

    if cmd == "/onboard" and arg:
        res = await orchestrator.handle_user_message(arg, project_id=project_id, mode="onboard")
        render_reply(
            con,
            reply=res.reply,
            epistemic_status=res.epistemic_status,
            clarifications=res.clarification_questions,
            approval_ids=res.approval_ids,
        )
        return False, project_id, mode

    if cmd == "/plan" and arg:
        res = await orchestrator.handle_user_message(arg, project_id=project_id, mode="plan")
        render_reply(
            con,
            reply=res.reply,
            epistemic_status=res.epistemic_status,
            clarifications=res.clarification_questions,
            approval_ids=res.approval_ids,
        )
        return False, project_id, mode

    if cmd == "/connect":
        res = await orchestrator.handle_user_message(
            "connect ideas", project_id=project_id, mode="connect"
        )
        render_reply(
            con,
            reply=res.reply,
            epistemic_status=res.epistemic_status,
            clarifications=res.clarification_questions,
            approval_ids=res.approval_ids,
        )
        return False, project_id, mode

    if cmd == "/review":
        review = await orchestrator.ppi.generate_weekly_review(project_id=project_id)
        render_review(con, review)
        return False, project_id, mode

    if cmd == "/track" and arg:
        parts_t = arg.split(maxsplit=2)
        if len(parts_t) >= 2 and parts_t[0].isdigit():
            mins = int(parts_t[0])
            cat = parts_t[1]
            summary = parts_t[2] if len(parts_t) > 2 else cat
            aid = await orchestrator.ppi.record_activity(
                project_id=project_id,
                category=cat,
                duration_minutes=mins,
                summary=summary,
                user_confirmed=True,
            )
            print(f"[ppi] Logged {mins}m ({cat}) [{aid}]")
        else:
            print("Usage: /track <minutes> <category> <summary>")
        return False, project_id, mode

    if cmd == "/feedback" and arg:
        parts_f = arg.split(maxsplit=1)
        if len(parts_f) == 2:
            fb_id = await orchestrator.ppi.record_feedback(
                recommendation_key=parts_f[0], outcome=parts_f[1]
            )
            print(f"[ppi] Feedback recorded [{fb_id}]")
        else:
            print("Usage: /feedback <rec_key> <helpful|not_helpful|deferred|adjusted>")
        return False, project_id, mode

    if cmd == "/read" and arg:
        from ghostclaw.models.epistemic import NodeType
        from ghostclaw.observation.extractor import MarkItDownExtractor

        try:
            doc = await MarkItDownExtractor().extract_url(arg)
            await memory.record_observation(
                node_type=NodeType.RESOURCE,
                title=doc.title,
                content=doc.chunks[0][:400] if doc.chunks else "",
                project_id=project_id,
                source_id="cli_url_reader",
                metadata={"url": doc.path, "concepts": doc.concepts},
            )
            print(f"[read] {doc.title} ({len(doc.chunks)} chunks) | concepts: {doc.concepts}")
        except Exception as exc:
            print(f"[error] Could not read URL: {exc}")
        return False, project_id, mode

    render_help(con)
    return False, project_id, mode


async def run_chat_loop(
    *,
    project_id: str = "proj_gc",
    mode: ChatMode = "auto",
    once: str | None = None,
    settings: Settings | None = None,
) -> int:
    """Run GhostClaw as an interactive terminal assistant (or single-shot with --once)."""
    cfg = settings or get_settings()
    store = IntentionGraphStore(cfg.db_path)
    await store.initialize()
    memory = MemoryAgent(store)
    llm = build_llm_client(cfg)
    orchestrator = CentralOrchestrator(llm=llm, memory=memory)
    kairo_bridge = KairoVoiceBridge(base_url=cfg.kairo_base_url, enabled=cfg.kairo_enabled)
    kairo_proc = KairoProcessManager(
        bridge=kairo_bridge, kairo_dir=cfg.kairo_dir, autostart=cfg.kairo_autostart
    )

    try:
        if once is not None:
            res = await orchestrator.handle_user_message(
                once, project_id=project_id, mode=mode
            )
            print(f"[{res.epistemic_status.value}] {res.reply}")
            if res.clarification_questions:
                print(f"Clarify: {' | '.join(res.clarification_questions)}")
            return 0

        console = make_console()
        kairo_ready = False
        if cfg.kairo_enabled:
            kairo_ready = await kairo_proc.ensure_running()
        pending = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
        recent_nodes = await memory.store.list_nodes(project_id=project_id, limit=3)
        render_banner(
            console,
            provider=cfg.llm_provider,
            project_id=project_id,
            mode=mode,
            pending_approvals=len(pending),
            cat_mood="alert" if pending else "awake",
            kairo_ready=kairo_ready,
            recent_nodes=recent_nodes,
        )

        use_tty_prompt = is_interactive_tty()
        prompt_session = (
            build_prompt_session(history_path=cfg.data_dir / "cli_history.txt")
            if use_tty_prompt
            else None
        )

        active_conv_id: str | None = None
        conv_history: list[dict[str, str]] = []

        while True:
            try:
                if prompt_session is not None:
                    pending_now = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
                    toolbar = format_bottom_toolbar(
                        provider=cfg.llm_provider,
                        project_id=project_id,
                        mode=mode,
                        pending_approvals=len(pending_now),
                        kairo_ready=kairo_ready,
                    )
                    raw_line = await prompt_session.prompt_async(
                        format_prompt_message(project_id),
                        bottom_toolbar=toolbar,
                    )
                    line = raw_line.strip()
                else:
                    line = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nBye.")
                break

            if not line:
                continue
            if line.startswith("/") or line.lower() in {"exit", "quit"}:
                lower_cmd = line.strip().lower()
                if lower_cmd == "/new":
                    active_conv_id = None
                    conv_history = []
                    print("[chat] Started a new conversation thread.")
                    continue
                if lower_cmd == "/resume" or lower_cmd.startswith("/resume "):
                    parts_r = line.strip().split(maxsplit=1)
                    arg_id = parts_r[1].strip() if len(parts_r) > 1 else ""
                    convs = await memory.store.list_conversations(project_id=project_id, limit=15)
                    if not convs:
                        print("[chat] No saved conversations for this project yet.")
                        continue
                    picked_conv = arg_id or await interactive_choose(
                        "Resume a conversation",
                        [
                            ChoiceOption(c["id"], c["title"], c["updated_at"][:16])
                            for c in convs[:8]
                        ],
                    )
                    if not picked_conv:
                        picked_conv = convs[0]["id"] if not use_tty_prompt else None
                    if picked_conv:
                        msgs = await memory.store.get_conversation_messages(picked_conv)
                        active_conv_id = picked_conv
                        conv_history = [
                            {"role": str(m["role"]), "content": str(m["content"])}
                            for m in msgs
                        ]
                        print(f"[resumed] {picked_conv} ({len(msgs)} messages)")
                        for m in msgs[-4:]:
                            who = "you" if m["role"] == "user" else "ghostclaw"
                            snippet = str(m["content"]).replace("\n", " ")[:120]
                            print(f"  {who}> {snippet}")
                    continue

                should_exit, project_id, mode = await _handle_slash_command(
                    line,
                    console=console,
                    orchestrator=orchestrator,
                    memory=memory,
                    execution=orchestrator.execution,
                    allowed_dirs=cfg.allowed_watch_dirs,
                    project_id=project_id,
                    mode=mode,
                    cfg=cfg,
                )
                if should_exit:
                    break
                continue

            route = agent_route_for_turn(mode, line)
            if console.is_terminal:
                with console.status(
                    f"[#38bdf8]GhostCat is thinking[/] · [#64748b]{route}[/]",
                    spinner="dots",
                ):
                    res = await orchestrator.handle_user_message(
                        line, project_id=project_id, history=conv_history, mode=mode
                    )
            else:
                res = await orchestrator.handle_user_message(
                    line, project_id=project_id, history=conv_history, mode=mode
                )
            if active_conv_id is None:
                created_conv = await memory.store.create_conversation(
                    project_id=project_id,
                    title=line[:60] or "CLI conversation",
                )
                active_conv_id = created_conv["id"]
            await memory.store.append_message(
                conversation_id=active_conv_id,
                role="user",
                content=line,
            )
            await memory.store.append_message(
                conversation_id=active_conv_id,
                role="assistant",
                content=res.reply,
                meta=res.model_dump(mode="json"),
            )
            conv_history.append({"role": "user", "content": line})
            conv_history.append({"role": "assistant", "content": res.reply})
            render_reply(
                console,
                reply=res.reply,
                epistemic_status=res.epistemic_status,
                clarifications=res.clarification_questions,
                approval_ids=res.approval_ids,
                route_label=route,
            )
            if res.approval_ids and use_tty_prompt:
                item = await memory.store.get_approval(res.approval_ids[0])
                summary = item.summary if item is not None else res.approval_ids[0]
                await _prompt_approval_selector(
                    res.approval_ids[0],
                    summary=summary,
                    memory=memory,
                    execution=orchestrator.execution,
                    allowed_dirs=cfg.allowed_watch_dirs,
                    cfg=cfg,
                )
        return 0
    finally:
        kairo_proc.stop()
        await store.close()


async def run_voice_turn(
    *,
    project_id: str = "proj_gc",
    mode: ChatMode = "auto",
    audio_file: Path | None = None,
    record_seconds: int = 5,
    loop: bool = False,
    settings: Settings | None = None,
) -> int:
    """Run one or more voice turns via Kairo (transcribe -> orchestrator -> TTS playback)."""
    cfg = settings or get_settings()
    kairo = KairoVoiceBridge(base_url=cfg.kairo_base_url, enabled=cfg.kairo_enabled)
    kairo_proc = KairoProcessManager(
        bridge=kairo, kairo_dir=cfg.kairo_dir, autostart=cfg.kairo_autostart
    )
    if cfg.kairo_enabled:
        await kairo_proc.ensure_running()

    if not await kairo.health_check():
        kairo_proc.stop()
        print(
            "Kairo voice service is disabled or offline. "
            "Start Kairo at /home/gurutejhegde/projects/voice (`uv run kairo serve`) "
            "or run with `--with-kairo` / `GHOSTCLAW_KAIRO_ENABLED=true`."
        )
        return 1

    store = IntentionGraphStore(cfg.db_path)
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        llm = build_llm_client(cfg)
        orchestrator = CentralOrchestrator(llm=llm, memory=memory)
        voice_history: list[dict[str, str]] = []

        while True:
            audio_bytes: bytes
            if audio_file is not None:
                audio_bytes = audio_file.read_bytes()
            else:
                arecord = shutil.which("arecord")
                if not arecord:
                    print("`arecord` not found. Pass --audio-file <path.wav> instead.")
                    return 1
                with tempfile.TemporaryDirectory() as tmpdir:
                    clip = Path(tmpdir) / "mic.wav"
                    print(f"Listening for {record_seconds}s... (Ctrl+C to stop)")
                    try:
                        subprocess.run(
                            [
                                arecord,
                                "-f",
                                "S16_LE",
                                "-r",
                                "16000",
                                "-c",
                                "1",
                                "-d",
                                str(record_seconds),
                                str(clip),
                            ],
                            check=True,
                            capture_output=True,
                        )
                    except KeyboardInterrupt:
                        print("\nStopped listening.")
                        return 0
                    audio_bytes = clip.read_bytes()

            try:
                transcript = (await kairo.transcribe(audio_bytes)).strip()
            except KairoBridgeError as exc:
                print(f"Voice transcription failed: {exc}")
                return 1

            if not transcript:
                print("No speech detected.")
                if not loop or audio_file is not None:
                    return 0
                continue

            print(f"you (voice)> {transcript}")
            if loop and transcript.lower().strip(".!? ") in {"exit", "quit", "stop listening"}:
                print("Stopping voice session.")
                return 0

            res = await orchestrator.handle_user_message(
                transcript, project_id=project_id, mode=mode, history=voice_history
            )
            voice_history.append({"role": "user", "content": transcript})
            voice_history.append({"role": "assistant", "content": res.reply})
            print(f"ghostclaw [{res.epistemic_status.value}]> {res.reply}")
            if res.approval_ids:
                print(f"  approve: /approve {res.approval_ids[0]}")

            player = shutil.which("pw-play") or shutil.which("aplay")
            if player and res.reply:
                try:
                    wav = await kairo.synthesize(res.reply)
                    with tempfile.TemporaryDirectory() as tmpdir:
                        out_wav = Path(tmpdir) / "reply.wav"
                        out_wav.write_bytes(wav)
                        subprocess.run([player, str(out_wav)], check=False, capture_output=True)
                except KairoBridgeError:
                    pass

            if not loop or audio_file is not None:
                return 0
    finally:
        kairo_proc.stop()
        await store.close()


async def _ghosty_voice_once(
    *,
    kairo: KairoVoiceBridge,
    orchestrator: CentralOrchestrator,
    project_id: str,
    record_seconds: int,
    history: list[dict[str, str]] | None = None,
) -> bool:
    """Capture one voice command for Ghosty, route it, and speak the reply."""
    arecord = shutil.which("arecord")
    if not arecord:
        print("[ghosty:voice] `arecord` not found.")
        return False
    with tempfile.TemporaryDirectory() as tmpdir:
        clip = Path(tmpdir) / "ghosty_mic.wav"
        print(f"[ghosty:voice] Listening for {record_seconds}s... (Ctrl+C to stop)")
        try:
            subprocess.run(
                [
                    arecord,
                    "-f",
                    "S16_LE",
                    "-r",
                    "16000",
                    "-c",
                    "1",
                    "-d",
                    str(record_seconds),
                    str(clip),
                ],
                check=True,
                capture_output=True,
            )
        except KeyboardInterrupt:
            print("\n[ghosty:voice] Stopped listening.")
            return False
        audio_bytes = clip.read_bytes()

    try:
        transcript = (await kairo.transcribe(audio_bytes)).strip()
    except KairoBridgeError as exc:
        print(f"[ghosty:voice] Transcription failed: {exc}")
        return True

    if not transcript:
        print("[ghosty:voice] No speech detected.")
        return True

    print(f"you (ghosty voice)> {transcript}")
    res = await orchestrator.handle_user_message(
        transcript, project_id=project_id, mode="auto", history=history
    )
    if history is not None:
        history.append({"role": "user", "content": transcript})
        history.append({"role": "assistant", "content": res.reply})
    print(f"ghosty [{res.epistemic_status.value}]> {res.reply}")
    if res.approval_ids:
        print(f"  approve: /approve {res.approval_ids[0]}")

    player = shutil.which("pw-play") or shutil.which("aplay")
    if player and res.reply:
        try:
            wav = await kairo.synthesize(res.reply)
            with tempfile.TemporaryDirectory() as tmpdir:
                out_wav = Path(tmpdir) / "ghosty_reply.wav"
                out_wav.write_bytes(wav)
                subprocess.run([player, str(out_wav)], check=False, capture_output=True)
        except KairoBridgeError:
            pass

    return orchestrator.ghosty.state == "running"


async def run_ghosty_loop(
    *,
    project_id: str = "proj_gc",
    mode: Literal["dry_run", "guide", "live"] = "dry_run",
    once: str | None = None,
    voice: bool = False,
    record_seconds: int = 5,
    status_only: bool = False,
    settings: Settings | None = None,
) -> int:
    """Run an interactive Ghosty screen-perception & safe computer-action session."""
    cfg = settings or get_settings()
    kairo = KairoVoiceBridge(base_url=cfg.kairo_base_url, enabled=cfg.kairo_enabled)
    kairo_proc = KairoProcessManager(
        bridge=kairo, kairo_dir=cfg.kairo_dir, autostart=cfg.kairo_autostart
    )
    if voice and cfg.kairo_enabled:
        await kairo_proc.ensure_running()

    store = IntentionGraphStore(cfg.db_path)
    await store.initialize()
    memory = MemoryAgent(store)
    llm = build_llm_client(cfg)
    orchestrator = CentralOrchestrator(llm=llm, memory=memory)
    ghosty_history: list[dict[str, str]] = []

    try:
        ghosty = orchestrator.ghosty
        if status_only:
            st = ghosty.status_dict()
            print(
                f"[ghosty] state={st['state']} mode={st['mode']} "
                f"frames={st['frame_seq']} obs={st['observation_mode']}"
            )
            return 0

        start_res = await ghosty.start(mode=mode, project_id=project_id)
        if not start_res.ok:
            print(f"[ghosty:error] {start_res.summary}")
            return 1

        if voice:
            if not await kairo.health_check():
                print(
                    "[ghosty:voice] Kairo is offline. Run with `--with-kairo` or "
                    "set `GHOSTCLAW_KAIRO_ENABLED=true`."
                )
                return 1
            print(f"[ghosty] {start_res.summary} (voice mode active)")
            while await _ghosty_voice_once(
                kairo=kairo,
                orchestrator=orchestrator,
                project_id=project_id,
                record_seconds=record_seconds,
            ):
                pass
            return 0

        if once is not None:
            res = await orchestrator.handle_user_message(
                f"ghosty {once}", project_id=project_id, mode="auto"
            )
            print(f"[{res.epistemic_status.value}] {res.reply}")
            if res.approval_ids:
                print(f"approve: /approve {res.approval_ids[0]}")
            return 0

        print(f"[ghosty] {start_res.summary}")
        print(
            "Commands: scroll down, open <app>, next tab, press <key>, continue, "
            "explain, /voice, /capture, /mode <dry_run|guide|live>, stop, /exit"
        )

        while True:
            try:
                line = input("\nghosty> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n[ghosty] Stopped.")
                break

            if not line:
                continue
            low = line.lower()
            if low in {"/exit", "/quit", "exit", "quit", "stop"}:
                stop_res = ghosty.stop()
                print(f"[ghosty] {stop_res.summary}")
                break
            if low == "/status":
                print(f"[ghosty] {ghosty.status_dict()}")
                continue
            if low == "/voice":
                if not await kairo.health_check():
                    print("[ghosty:voice] Kairo is offline. Launch with `--with-kairo`.")
                    continue
                await _ghosty_voice_once(
                    kairo=kairo,
                    orchestrator=orchestrator,
                    project_id=project_id,
                    record_seconds=record_seconds,
                    history=ghosty_history,
                )
                continue
            if low == "/capture":
                frame = ghosty.capture_once()
                print(
                    f"[ghosty] Captured {frame.source} frame #{frame.seq} "
                    f"({frame.width}x{frame.height})"
                )
                continue
            if low.startswith("/mode "):
                new_m = low.split(maxsplit=1)[1].strip()
                if new_m in {"dry_run", "guide", "live"}:
                    ghosty.mode = new_m  # type: ignore[assignment]
                    print(f"[ghosty] mode={new_m}")
                else:
                    print("[ghosty] Valid modes: dry_run, guide, live")
                continue

            res = await orchestrator.handle_user_message(
                line, project_id=project_id, mode="auto", history=ghosty_history
            )
            ghosty_history.append({"role": "user", "content": line})
            ghosty_history.append({"role": "assistant", "content": res.reply})
            print(f"ghosty [{res.epistemic_status.value}]> {res.reply}")
            if res.clarification_questions:
                print(f"  clarify: {' | '.join(res.clarification_questions)}")
            if res.approval_ids:
                print(f"  approve: /approve {res.approval_ids[0]}")
        return 0
    finally:
        orchestrator.ghosty.stop()
        kairo_proc.stop()
        await store.close()

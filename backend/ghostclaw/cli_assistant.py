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
from ghostclaw.config import Settings, get_settings
from ghostclaw.llm import build_llm_client
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ActionTier, ApprovalStatus
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery
from ghostclaw.voice.kairo_bridge import KairoBridgeError, KairoVoiceBridge

ChatMode = Literal["auto", "onboard", "reason", "recover", "proactive", "chat"]


async def _handle_slash_command(
    line: str,
    *,
    orchestrator: CentralOrchestrator,
    memory: MemoryAgent,
    execution: ExecutionAgent,
    allowed_dirs: list[Path],
    project_id: str,
    mode: ChatMode,
    cfg: Settings,
) -> tuple[bool, str, ChatMode]:
    """Handle local CLI slash commands. Returns (should_exit, project_id, mode)."""
    parts = line.strip().split(maxsplit=1)
    cmd = parts[0].lower()
    arg = parts[1].strip() if len(parts) > 1 else ""

    if cmd in {"/exit", "/quit", "exit", "quit"}:
        return True, project_id, mode

    if cmd == "/project" and arg:
        print(f"[scope] project_id={arg}")
        return False, arg, mode

    if cmd == "/mode" and arg in {"auto", "onboard", "reason", "recover", "proactive", "chat"}:
        new_mode: ChatMode = arg  # type: ignore[assignment]
        print(f"[mode] {new_mode}")
        return False, project_id, new_mode

    if cmd == "/nodes":
        nodes = await memory.store.list_nodes(project_id=project_id, limit=20)
        if not nodes:
            print(f"[graph] No nodes for project '{project_id}'.")
        for n in nodes:
            print(f"- [{n.epistemic_status.value}] ({n.node_type.value}) {n.title} [{n.id}]")
        return False, project_id, mode

    if cmd == "/approvals":
        items = await memory.store.list_approvals(status=ApprovalStatus.PENDING)
        if not items:
            print("[approvals] No pending approvals.")
        for item in items:
            print(f"- {item.id}: {item.summary} (by {item.proposed_by})")
        return False, project_id, mode

    if cmd == "/approve" and arg:
        try:
            resolved = await memory.approve_and_apply(arg)
            print(f"[approved] {resolved.id}: {resolved.summary}")
            if resolved.target_type in {"open_app", "open_target", "media_control"}:
                exec_res = await execution.execute_approved(
                    resolved.id, allowed_dirs=allowed_dirs
                )
                print(f"[executed] {exec_res.response_text}")
        except (KeyError, PermissionError, FileNotFoundError, ValueError) as exc:
            print(f"[error] {exc}")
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
        print("\033[2J\033[H", end="")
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
        if not matches:
            print(f"[discover] No local matches for '{arg}'.")
        for m in matches:
            print(f"- [{m.source_type}] {m.title} ({m.location}) — {m.reason}")
        return False, project_id, mode

    if cmd == "/recover":
        res = await orchestrator.handle_user_message(
            "recover", project_id=project_id, mode="recover"
        )
        print(f"\nghostclaw [{res.epistemic_status.value}]> {res.reply}")
        return False, project_id, mode

    if cmd == "/reason" and arg:
        res = await orchestrator.handle_user_message(arg, project_id=project_id, mode="reason")
        print(f"\nghostclaw [{res.epistemic_status.value}]> {res.reply}")
        return False, project_id, mode

    if cmd == "/onboard" and arg:
        res = await orchestrator.handle_user_message(arg, project_id=project_id, mode="onboard")
        print(f"\nghostclaw [{res.epistemic_status.value}]> {res.reply}")
        return False, project_id, mode

    print(
        "Commands:\n"
        "  /status                Show LLM, scope, mode, and pending approvals\n"
        "  /discover <topic>      Find related local files, workspaces, and tools\n"
        "  /onboard <goal>        Record confirmed goal + match local resources\n"
        "  /reason <thought>      Critique a plan or decision\n"
        "  /recover               Summarize latest work session\n"
        "  /mode <mode>           Switch mode (auto|onboard|reason|recover|proactive|chat)\n"
        "  /project <id>          Switch active project scope\n"
        "  /nodes                 List Intention Graph nodes\n"
        "  /approvals             List pending approvals\n"
        "  /approve <id>          Approve & execute a queued item\n"
        "  /open <app|url|path>   Queue app/URL/file launch\n"
        "  /media <action>        Queue media/volume control\n"
        "  /clear | /exit         Clear screen or quit"
    )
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

    try:
        if once is not None:
            res = await orchestrator.handle_user_message(
                once, project_id=project_id, mode=mode
            )
            print(f"[{res.epistemic_status.value}] {res.reply}")
            if res.clarification_questions:
                print(f"Clarify: {' | '.join(res.clarification_questions)}")
            return 0

        print(
            f"GhostClaw Assistant | provider={cfg.llm_provider} | "
            f"project={project_id} | mode={mode}"
        )
        print("Type /help for commands, /exit to quit.")

        while True:
            try:
                line = input("\nyou> ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nBye.")
                break

            if not line:
                continue
            if line.startswith("/") or line.lower() in {"exit", "quit"}:
                should_exit, project_id, mode = await _handle_slash_command(
                    line,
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

            res = await orchestrator.handle_user_message(
                line, project_id=project_id, mode=mode
            )
            print(f"\nghostclaw [{res.epistemic_status.value}]> {res.reply}")
            if res.clarification_questions:
                print(f"  clarify: {' | '.join(res.clarification_questions)}")
            if res.approval_ids:
                print(f"  approve: /approve {res.approval_ids[0]}")
        return 0
    finally:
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

    if not await kairo.health_check():
        print(
            "Kairo voice service is disabled or offline. "
            "Start Kairo at /home/gurutejhegde/projects/voice (`uv run kairo serve`) "
            "and set GHOSTCLAW_KAIRO_ENABLED=true in .env."
        )
        return 1

    store = IntentionGraphStore(cfg.db_path)
    await store.initialize()
    try:
        memory = MemoryAgent(store)
        llm = build_llm_client(cfg)
        orchestrator = CentralOrchestrator(llm=llm, memory=memory)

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
                transcript, project_id=project_id, mode=mode
            )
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
        await store.close()

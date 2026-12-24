"""Modular FastAPI routes for Platform, Directory Intelligence, Notes PKM,
Routines/Reminders, Recovery Ledger, PPI Feedback, and Live Agent Architecture.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ghostclaw.notes_service import NotesKnowledgeService
from ghostclaw.observation.directory_intelligence import (
    DirectoryIntelligenceService,
    default_authorized_scan_dirs,
)
from ghostclaw.platform import get_platform_controller
from ghostclaw.recovery.service import RecoveryService
from ghostclaw.routines.service import RoutineService

router = APIRouter()


class WindowActionRequest(BaseModel):
    action: Literal["focus", "minimize", "maximize", "restore", "close", "resize_move"]
    target: str
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None
    confirmed: bool = False


class DirectoryScanRequest(BaseModel):
    path: str
    project_id: str | None = None
    max_files: int = Field(default=300, ge=1, le=2000)
    ingest_to_graph: bool = True
    stale_days: int = Field(default=30, ge=1, le=365)


class DirectoryAskRequest(BaseModel):
    question: str
    path: str
    project_id: str | None = None


class CreateNoteRequest(BaseModel):
    title: str
    content: str
    category: str = "quick"
    tags: list[str] = Field(default_factory=list)
    project_id: str | None = None
    pinned: bool = False
    is_daily: bool = False
    append: bool = False


class PinNoteRequest(BaseModel):
    pinned: bool


class CreateRoutineRequest(BaseModel):
    name: str
    category: str = "custom"
    tasks: list[str] = Field(default_factory=list)
    time_preference: str = ""
    recurrence: str = "daily"
    priority: str = "medium"
    estimated_minutes: int = Field(default=30, ge=1, le=480)
    notes: str = ""
    project_id: str | None = None


class CompleteRoutineRequest(BaseModel):
    completed_tasks: list[str] = Field(default_factory=list)
    notes: str = ""


class CreateReminderRequest(BaseModel):
    title: str
    due_at: str
    timezone: str = "UTC"
    recurrence: Literal["once", "daily", "weekly"] = "once"
    linked_routine_id: str | None = None
    linked_task: str | None = None


def _state(req: Request) -> Any:
    return req.app.state.gc


# --- Platform & Window Management (Linux + Native Windows) ---


@router.get("/platform/capabilities")
async def platform_capabilities() -> dict[str, Any]:
    ctrl = get_platform_controller()
    return ctrl.detect_capabilities().model_dump(mode="json")


@router.get("/platform/windows")
async def list_windows() -> dict[str, Any]:
    ctrl = get_platform_controller()
    caps = ctrl.detect_capabilities()
    windows = [w.model_dump(mode="json") for w in ctrl.list_windows()]
    return {"capabilities": caps.model_dump(mode="json"), "windows": windows}


@router.get("/platform/apps")
async def list_running_apps(q: str | None = None) -> list[dict[str, Any]]:
    ctrl = get_platform_controller()
    return [a.model_dump(mode="json") for a in ctrl.list_running_apps(query=q)]


@router.post("/platform/window-action")
async def window_action(body: WindowActionRequest) -> dict[str, Any]:
    ctrl = get_platform_controller()
    if body.action == "close" and not body.confirmed:
        raise HTTPException(
            status_code=409,
            detail="Closing a window requires confirmed=true.",
        )
    if body.action == "focus":
        res = ctrl.focus_window(body.target)
    elif body.action == "minimize":
        res = ctrl.minimize_window(body.target)
    elif body.action == "maximize":
        res = ctrl.maximize_window(body.target)
    elif body.action == "restore":
        res = ctrl.restore_window(body.target)
    elif body.action == "close":
        res = ctrl.close_window(body.target)
    else:
        res = ctrl.resize_move_window(
            body.target, x=body.x, y=body.y, width=body.width, height=body.height
        )
    return res.model_dump(mode="json")


# --- Directory Intelligence (Read-Only by default) ---


@router.get("/directories/defaults")
async def list_default_directories() -> dict[str, Any]:
    """Return user-authorized default scan roots: Downloads, Documents, and launch cwd."""
    roots = [str(p) for p in default_authorized_scan_dirs()]
    return {"roots": roots}


@router.post("/directories/scan-defaults")
async def scan_default_directories(
    req: Request,
    project_id: str | None = None,
    max_files_per_dir: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    """Authorize watch_dir for Downloads, Documents, and cwd, scan read-only, and cross-link."""
    st = _state(req)
    roots = default_authorized_scan_dirs()
    for root in roots:
        await st.permissions.grant(
            scope_type="watch_dir",
            scope_value=str(root),
            notes="Default authorized scan root (Downloads/Documents/cwd)",
        )
    svc = DirectoryIntelligenceService(memory=st.memory)
    return await svc.scan_multiple(
        roots,
        project_id=project_id,
        max_files_per_dir=max_files_per_dir,
        ingest_to_graph=True,
    )


@router.post("/directories/scan")
async def scan_directory(body: DirectoryScanRequest, req: Request) -> dict[str, Any]:
    st = _state(req)
    svc = DirectoryIntelligenceService(memory=st.memory)
    try:
        report = await svc.scan(
            Path(body.path),
            project_id=body.project_id,
            max_files=body.max_files,
            ingest_to_graph=body.ingest_to_graph,
            stale_days=body.stale_days,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return report.model_dump(mode="json")


@router.get("/directories/scans")
async def list_directory_scans(
    req: Request, limit: int = Query(default=20, ge=1, le=100)
) -> list[dict[str, Any]]:
    st = _state(req)
    svc = DirectoryIntelligenceService(memory=st.memory)
    return await svc.list_scan_history(limit=limit)


@router.post("/directories/ask")
async def ask_directory(body: DirectoryAskRequest, req: Request) -> dict[str, Any]:
    st = _state(req)
    svc = DirectoryIntelligenceService(memory=st.memory)
    try:
        report = await svc.scan(
            Path(body.path),
            project_id=body.project_id,
            max_files=300,
            ingest_to_graph=False,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    answer = svc.answer_question(report, body.question)
    return {"answer": answer, "scan_id": report.scan_id, "file_count": report.file_count}


# --- Live Agent Architecture & Execution Showcase ---


@router.get("/architecture/graph")
async def architecture_graph(req: Request) -> dict[str, Any]:
    st = _state(req)
    recent = st.orchestrator.recent_activity[:25]
    active_agents: set[str] = set()
    if recent:
        active_agents.update(str(a) for a in recent[0].get("agents", []))
    if st.orchestrator.ghosty.state == "running":
        active_agents.add("ghosty_planner")

    agents = [
        {
            "id": "orchestrator",
            "label": "Central Orchestrator",
            "kind": "core",
            "role": "Coordinates intent interpretation, memory grounding, and specialist routing.",
            "tools": ["HybridIntentRouter", "MemoryAgent", "ApprovalQueue"],
            "status": "active" if "orchestrator" in active_agents else "idle",
        },
        {
            "id": "intent_router",
            "label": "Hybrid Intent Router",
            "kind": "core",
            "role": "Separates FAST deterministic commands, LLM workflows, and CLARIFY prompts.",
            "tools": ["IntentFrame", "ContextLevels L0-L4"],
            "status": (
                "active"
                if st.orchestrator.ghosty.last_route is not None
                else "idle"
            ),
        },
        {
            "id": "memory_agent",
            "label": "Memory Agent",
            "kind": "memory",
            "role": "Authoritative SQLite WAL + FTS5 Intention Graph & epistemic gatekeeper.",
            "tools": ["FTS5 Search", "1-hop Traversal", "Cross-project Scope"],
            "status": "active" if "memory_agent" in active_agents else "idle",
        },
        {
            "id": "ghosty_planner",
            "label": "Ghosty Companion",
            "kind": "automation",
            "role": "Hands-free desktop, browser CDP/Playwright, and Metrolist companion.",
            "tools": ["BrowserController", "PlatformController", "MetrolistMCP"],
            "status": st.orchestrator.ghosty.state,
        },
        {
            "id": "reasoning_partner",
            "label": "Reasoning Partner",
            "kind": "specialist",
            "role": "Challenges assumptions, evaluates trade-offs, and builds action plans.",
            "tools": ["complete_json", "ActionPlan"],
            "status": "active" if "reasoning_partner" in active_agents else "idle",
        },
        {
            "id": "intent_discovery",
            "label": "Intent Discovery",
            "kind": "specialist",
            "role": "Clarifies ambiguous observations without inventing user intentions.",
            "tools": ["Onboarding", "ObservationClarifier"],
            "status": "active" if "intent_discovery" in active_agents else "idle",
        },
        {
            "id": "work_session",
            "label": "Work Session / Recovery",
            "kind": "specialist",
            "role": "Tracks checkpoints and safely recovers interrupted work sessions.",
            "tools": ["WorkSessionCheckpoint", "RecoveryService"],
            "status": "active" if "work_session" in active_agents else "idle",
        },
        {
            "id": "proactive_intelligence",
            "label": "Proactive Intelligence",
            "kind": "specialist",
            "role": "Surfaces unresolved clarifications, local resources, and neglected goals.",
            "tools": ["LocalResourceDiscovery"],
            "status": "active" if "proactive_intelligence" in active_agents else "idle",
        },
        {
            "id": "idea_connector",
            "label": "Idea Connector",
            "kind": "specialist",
            "role": "Links related files, notes, and concepts across projects as hypotheses.",
            "tools": ["RELATES_TO Edge Builder"],
            "status": "active" if "idea_connector" in active_agents else "idle",
        },
        {
            "id": "ppi_engine",
            "label": "PPI Engine",
            "kind": "analytics",
            "role": "Personal Performance Intelligence: time, bottlenecks, habits, reviews.",
            "tools": ["ActivityLogs", "FeedbackLoop", "GoalAdjustProposals"],
            "status": "active" if "ppi_engine" in active_agents else "idle",
        },
        {
            "id": "directory_intelligence",
            "label": "Directory Intelligence",
            "kind": "observation",
            "role": "Read-only recursive scanner with SHA-256 dedupe and file relations.",
            "tools": ["SHA-256 Dedupe", "PurposeClassifier"],
            "status": "ready",
        },
        {
            "id": "execution_agent",
            "label": "Execution Gate",
            "kind": "automation",
            "role": "Permission-gated apps, URLs, notes, media, and allowlisted manifest.",
            "tools": ["AppController", "CommandManifest", "AuditLog"],
            "status": "paused" if st.orchestrator.execution.automation_paused else "ready",
        },
        {
            "id": "kairo_voice",
            "label": "Kairo Voice",
            "kind": "integration",
            "role": "Local STT/TTS & full-duplex realtime voice bridge (Emma default).",
            "tools": ["/v1/audio/speech", "/v1/audio/transcriptions", "/v1/realtime"],
            "status": "active" if st.settings.kairo_enabled else "offline",
        },
        {
            "id": "metrolist_mcp",
            "label": "Metrolist MCP",
            "kind": "integration",
            "role": "Outbound MCP client for music search, playlists, and playback control.",
            "tools": ["search_songs", "list_playlists", "play", "playback_control"],
            "status": "ready" if st.settings.metrolist_mcp_url else "unconfigured",
        },
    ]

    links = [
        {"source": "orchestrator", "target": "intent_router", "label": "route"},
        {"source": "orchestrator", "target": "memory_agent", "label": "retrieve"},
        {"source": "orchestrator", "target": "reasoning_partner", "label": "decide/plan"},
        {"source": "orchestrator", "target": "intent_discovery", "label": "clarify"},
        {"source": "orchestrator", "target": "work_session", "label": "recover"},
        {"source": "orchestrator", "target": "proactive_intelligence", "label": "nudge"},
        {"source": "orchestrator", "target": "idea_connector", "label": "link"},
        {"source": "orchestrator", "target": "ppi_engine", "label": "review"},
        {"source": "orchestrator", "target": "ghosty_planner", "label": "desktop"},
        {"source": "ghosty_planner", "target": "execution_agent", "label": "gated exec"},
        {"source": "ghosty_planner", "target": "metrolist_mcp", "label": "music MCP"},
        {"source": "ghosty_planner", "target": "kairo_voice", "label": "voice"},
        {"source": "directory_intelligence", "target": "memory_agent", "label": "ingest"},
        {"source": "idea_connector", "target": "memory_agent", "label": "RELATES_TO"},
        {"source": "ppi_engine", "target": "memory_agent", "label": "evidence"},
    ]

    last_route = st.orchestrator.ghosty.last_route
    return {
        "agents": agents,
        "links": links,
        "recent_events": recent,
        "last_ghosty_route": last_route.model_dump(mode="json") if last_route else None,
        "llm_provider": st.settings.llm_provider,
    }


# --- Enhanced Notes & PKM ---


@router.post("/notes")
async def create_note(body: CreateNoteRequest, req: Request) -> dict[str, Any]:
    st = _state(req)
    svc = NotesKnowledgeService(notes_dir=st.settings.notes_dir, store=st.store)
    return await svc.create_or_update_note(
        title=body.title,
        content=body.content,
        category=body.category,
        tags=body.tags,
        project_id=body.project_id,
        pinned=body.pinned,
        is_daily=body.is_daily,
        append=body.append,
    )


@router.post("/notes/daily")
async def get_daily_note(req: Request, project_id: str | None = None) -> dict[str, Any]:
    st = _state(req)
    svc = NotesKnowledgeService(notes_dir=st.settings.notes_dir, store=st.store)
    return await svc.get_or_create_daily_note(project_id=project_id)


@router.patch("/notes/{filename}/pin")
async def pin_note(filename: str, body: PinNoteRequest, req: Request) -> dict[str, bool]:
    st = _state(req)
    svc = NotesKnowledgeService(notes_dir=st.settings.notes_dir, store=st.store)
    ok = await svc.set_pinned(filename, body.pinned)
    if not ok:
        raise HTTPException(status_code=404, detail="Note metadata not found")
    return {"updated": True, "pinned": body.pinned}


# --- Routines, Reminders & Daily Overview ---


@router.get("/routines")
async def list_routines(req: Request, include_paused: bool = True) -> list[dict[str, Any]]:
    st = _state(req)
    return await RoutineService(store=st.store).list_routines(include_paused=include_paused)


@router.post("/routines")
async def create_routine(body: CreateRoutineRequest, req: Request) -> dict[str, Any]:
    st = _state(req)
    return await RoutineService(store=st.store).create_routine(**body.model_dump())


@router.patch("/routines/{routine_id}/pause")
async def pause_routine(
    routine_id: str, req: Request, paused: bool = True
) -> dict[str, Any]:
    st = _state(req)
    ok = await RoutineService(store=st.store).set_paused(routine_id, paused)
    if not ok:
        raise HTTPException(status_code=404, detail="Routine not found")
    return {"updated": True, "paused": paused}


@router.delete("/routines/{routine_id}")
async def delete_routine(routine_id: str, req: Request) -> dict[str, bool]:
    st = _state(req)
    ok = await RoutineService(store=st.store).delete_routine(routine_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Routine not found")
    return {"deleted": True}


@router.post("/routines/{routine_id}/complete")
async def complete_routine(
    routine_id: str, body: CompleteRoutineRequest, req: Request
) -> dict[str, Any]:
    st = _state(req)
    return await RoutineService(store=st.store).complete_routine(
        routine_id,
        completed_tasks=body.completed_tasks,
        notes=body.notes,
    )


@router.get("/reminders")
async def list_reminders(req: Request, enabled_only: bool = False) -> list[dict[str, Any]]:
    st = _state(req)
    return await RoutineService(store=st.store).list_reminders(enabled_only=enabled_only)


@router.post("/reminders")
async def create_reminder(body: CreateReminderRequest, req: Request) -> dict[str, Any]:
    st = _state(req)
    return await RoutineService(store=st.store).create_reminder(**body.model_dump())


@router.post("/reminders/check-due")
async def check_due_reminders(req: Request) -> list[dict[str, Any]]:
    st = _state(req)
    return await RoutineService(store=st.store).check_and_fire_due_reminders()


@router.get("/daily-overview")
async def get_daily_overview(
    req: Request, project_id: str | None = None
) -> dict[str, Any]:
    st = _state(req)
    return await RoutineService(store=st.store).daily_overview(project_id=project_id)


# --- Task Recovery Ledger & PPI Feedback History ---


@router.get("/recovery/runs")
async def list_recovery_runs(
    req: Request, status: str | None = None, limit: int = Query(default=40, ge=1, le=200)
) -> list[dict[str, Any]]:
    st = _state(req)
    return await RecoveryService(store=st.store).list_runs(status=status, limit=limit)


@router.post("/recovery/runs/{run_id}/resume")
async def resume_recovery_run(run_id: str, req: Request) -> dict[str, Any]:
    st = _state(req)
    svc = RecoveryService(store=st.store)
    try:
        return await svc.request_resume(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc


@router.post("/recovery/runs/{run_id}/dismiss")
async def dismiss_recovery_run(run_id: str, req: Request) -> dict[str, bool]:
    st = _state(req)
    ok = await RecoveryService(store=st.store).dismiss_run(run_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return {"dismissed": True}


@router.get("/ppi/feedback")
async def list_ppi_feedback(
    req: Request, limit: int = Query(default=50, ge=1, le=200)
) -> list[dict[str, Any]]:
    st = _state(req)
    return await st.store.list_ppi_feedback(limit=limit)

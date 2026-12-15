"""GhostClaw FastAPI application."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ghostclaw import __version__
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator, OrchestratorResponse
from ghostclaw.config import Settings, get_settings
from ghostclaw.llm import LLMClient, build_llm_client
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import ApprovalStatus, EpistemicStatus
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery
from ghostclaw.observation.simulated import SimulatedObservationAdapter
from ghostclaw.observation.watcher import WatchdogManager
from ghostclaw.voice.kairo_bridge import KairoBridgeError, KairoVoiceBridge


@dataclass
class AppState:
    settings: Settings
    store: IntentionGraphStore
    memory: MemoryAgent
    permissions: PermissionManager
    llm: LLMClient
    orchestrator: CentralOrchestrator
    kairo: KairoVoiceBridge
    watcher: WatchdogManager


class ChatRequest(BaseModel):
    message: str
    project_id: str | None = None
    mode: Literal["auto", "onboard", "reason", "recover", "proactive", "chat"] = "auto"


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected"]


class PermissionRequest(BaseModel):
    scope_type: str
    scope_value: str
    notes: str = ""


class SimulateObservationRequest(BaseModel):
    scenario: str | None = None
    title: str | None = None
    summary: str | None = None
    project_id: str | None = None
    ambiguous: bool = True


class SynthesizeRequest(BaseModel):
    text: str
    voice: str = "hinglish_warm_female"


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create the GhostClaw FastAPI app with local-first lifespan management."""
    cfg = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = IntentionGraphStore(cfg.db_path)
        await store.initialize()
        memory = MemoryAgent(store)
        permissions = PermissionManager(store)
        llm = build_llm_client(cfg)
        orchestrator = CentralOrchestrator(llm=llm, memory=memory)
        kairo = KairoVoiceBridge(
            base_url=cfg.kairo_base_url,
            enabled=cfg.kairo_enabled,
        )
        watcher = WatchdogManager(permissions=permissions, memory=memory)
        if cfg.observation_mode == "real":
            await watcher.start()
        app.state.gc = AppState(
            settings=cfg,
            store=store,
            memory=memory,
            permissions=permissions,
            llm=llm,
            orchestrator=orchestrator,
            kairo=kairo,
            watcher=watcher,
        )
        try:
            yield
        finally:
            watcher.stop()
            await store.close()

    app = FastAPI(
        title="GhostClaw",
        version=__version__,
        description="Local-first Personal Cognitive Agent API",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:5173",
            "http://localhost:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _state(req: Request) -> AppState:
        return req.app.state.gc

    dist_dir = Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if not dist_dir.is_dir():
        @app.get("/")
        async def root() -> dict[str, Any]:
            return {
                "service": "GhostClaw API",
                "version": __version__,
                "docs": "/docs",
                "health": "/health",
                "ui_dev_url": "http://127.0.0.1:5173",
            }

    @app.get("/health")
    async def health(req: Request) -> dict[str, Any]:
        st = _state(req)
        return {
            "status": "ok",
            "version": __version__,
            "llm_provider": st.settings.llm_provider,
            "llm_healthy": await st.llm.health_check(),
            "kairo_enabled": st.settings.kairo_enabled,
            "kairo_healthy": await st.kairo.health_check(),
            "observation_mode": st.settings.observation_mode,
            "watcher_active": st.watcher.is_running,
        }

    @app.post("/chat", response_model=OrchestratorResponse)
    async def chat(body: ChatRequest, req: Request) -> OrchestratorResponse:
        st = _state(req)
        return await st.orchestrator.handle_user_message(
            body.message,
            project_id=body.project_id,
            mode=body.mode,
        )

    @app.get("/graph/nodes")
    async def list_graph_nodes(
        req: Request,
        project_id: str | None = None,
        epistemic_status: EpistemicStatus | None = None,
        q: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        st = _state(req)
        if q:
            nodes = await st.store.search(
                q,
                project_id=project_id,
                epistemic_status=epistemic_status,
                limit=limit,
            )
        else:
            nodes = await st.store.list_nodes(
                project_id=project_id,
                epistemic_status=epistemic_status,
                limit=limit,
            )
        return [n.model_dump(mode="json") for n in nodes]

    @app.post("/graph/nodes/{node_id}/confirm")
    async def confirm_graph_node(node_id: str, req: Request) -> dict[str, Any]:
        st = _state(req)
        try:
            node = await st.store.confirm_node(node_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return node.model_dump(mode="json")

    @app.get("/recovery")
    async def recover_session(
        req: Request, project_id: str | None = None
    ) -> dict[str, Any]:
        st = _state(req)
        checkpoint = await st.memory.recover_context(project_id=project_id)
        summary = await st.orchestrator.work_session.summarize_for_recovery(
            project_id=project_id
        )
        return {
            "checkpoint": checkpoint.model_dump(mode="json") if checkpoint else None,
            "summary": summary.response_text,
        }

    @app.get("/discover")
    async def discover_local(
        req: Request,
        topic: str = Query(..., min_length=2),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> list[dict[str, Any]]:
        st = _state(req)
        discovery = LocalResourceDiscovery(st.memory, st.permissions)
        matches = await discovery.discover_for_topic(topic, limit=limit)
        return [m.model_dump(mode="json") for m in matches]

    @app.get("/approvals")
    async def list_approvals(
        req: Request, status: ApprovalStatus | None = None
    ) -> list[dict[str, Any]]:
        st = _state(req)
        items = await st.store.list_approvals(status=status)
        return [i.model_dump(mode="json") for i in items]

    @app.post("/approvals/{approval_id}/resolve")
    async def resolve_approval(
        approval_id: str,
        body: ApprovalDecisionRequest,
        req: Request,
    ) -> dict[str, Any]:
        st = _state(req)
        try:
            if body.decision == "approved":
                resolved = await st.memory.approve_and_apply(approval_id)
            else:
                resolved = await st.memory.reject_approval(approval_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return resolved.model_dump(mode="json")

    @app.get("/permissions")
    async def list_permissions(req: Request) -> list[dict[str, Any]]:
        st = _state(req)
        grants = await st.permissions.list_grants(only_granted=False)
        return [g.model_dump(mode="json") for g in grants]

    @app.post("/permissions/grant")
    async def grant_permission(body: PermissionRequest, req: Request) -> dict[str, Any]:
        st = _state(req)
        grant = await st.permissions.grant(
            scope_type=body.scope_type,
            scope_value=body.scope_value,
            notes=body.notes,
        )
        return grant.model_dump(mode="json")

    @app.post("/permissions/revoke")
    async def revoke_permission(body: PermissionRequest, req: Request) -> dict[str, str]:
        st = _state(req)
        await st.permissions.revoke(
            scope_type=body.scope_type,
            scope_value=body.scope_value,
        )
        return {"status": "revoked"}

    @app.post("/observations/simulate")
    async def simulate_observation(
        body: SimulateObservationRequest, req: Request
    ) -> list[dict[str, Any]]:
        st = _state(req)
        if body.title:
            res = await st.orchestrator.handle_observation(
                title=body.title,
                summary=body.summary or body.title,
                source_id="simulated",
                project_id=body.project_id,
                ambiguous=body.ambiguous,
            )
            return [res.model_dump(mode="json")]

        sim = SimulatedObservationAdapter(scenario=body.scenario or "tutorial_download")
        events = await sim.collect(project_id=body.project_id)
        results: list[dict[str, Any]] = []
        for ev in events:
            res = await st.orchestrator.handle_observation(
                title=ev.title,
                summary=ev.summary,
                source_id=ev.adapter,
                project_id=ev.project_id,
                ambiguous=body.ambiguous,
            )
            results.append(res.model_dump(mode="json"))
        return results

    @app.post("/voice/transcribe")
    async def voice_transcribe(file: UploadFile, req: Request) -> dict[str, str]:
        st = _state(req)
        try:
            text = await st.kairo.transcribe(
                await file.read(), filename=file.filename or "audio.wav"
            )
            return {"text": text}
        except KairoBridgeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.post("/voice/synthesize")
    async def voice_synthesize(body: SynthesizeRequest, req: Request) -> Response:
        st = _state(req)
        try:
            wav = await st.kairo.synthesize(body.text, voice=body.voice)
            return Response(content=wav, media_type="audio/wav")
        except KairoBridgeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")

    return app

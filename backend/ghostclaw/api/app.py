"""GhostClaw FastAPI application."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ghostclaw import __version__
from ghostclaw.agents.memory_agent import MemoryAgent
from ghostclaw.agents.orchestrator import CentralOrchestrator, OrchestratorResponse
from ghostclaw.config import Settings, get_settings
from ghostclaw.execution.manifest import CommandManifest
from ghostclaw.llm import LLMClient, build_llm_client
from ghostclaw.llm.base import (
    LLMProviderError,
    build_llm_client_for,
    default_model_for_provider,
)
from ghostclaw.memory.graph_store import IntentionGraphStore
from ghostclaw.models.epistemic import (
    ApprovalStatus,
    EdgeType,
    EpistemicStatus,
    LifecycleState,
    NodeType,
)
from ghostclaw.observation.base import PermissionManager
from ghostclaw.observation.discovery import LocalResourceDiscovery
from ghostclaw.observation.extractor import MarkItDownExtractor
from ghostclaw.observation.simulated import SimulatedObservationAdapter
from ghostclaw.observation.watcher import WatchdogManager
from ghostclaw.voice.kairo_bridge import KairoBridgeError, KairoProcessManager, KairoVoiceBridge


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
    mode: Literal[
        "auto", "onboard", "reason", "recover", "proactive", "plan", "connect", "ppi", "chat"
    ] = "auto"
    conversation_id: str | None = None
    ephemeral: bool = False
    provider: Literal["ollama", "gemini_free", "openai_compatible", "mock"] | None = None
    model: str | None = None


class ChatResponse(OrchestratorResponse):
    conversation_id: str | None = None
    ephemeral: bool = False


class CreateConversationRequest(BaseModel):
    project_id: str | None = None
    title: str = "New conversation"
    provider: Literal["ollama", "gemini_free", "openai_compatible", "mock"] | None = None
    model: str | None = None


class UpdateConversationModelRequest(BaseModel):
    provider: Literal["ollama", "gemini_free", "openai_compatible", "mock"]
    model: str


class PpiActivityRequest(BaseModel):
    project_id: str | None = None
    category: str = "coding"
    duration_minutes: int = 30
    summary: str = ""
    user_confirmed: bool = False


class PpiFeedbackRequest(BaseModel):
    recommendation_key: str
    outcome: Literal["helpful", "not_helpful", "deferred", "adjusted"]
    user_note: str = ""


class PpiGoalAdjustRequest(BaseModel):
    node_id: str
    proposed_title: str | None = None
    proposed_lifecycle: LifecycleState | None = None
    rationale: str


class ReadUrlRequest(BaseModel):
    url: str
    project_id: str | None = None


class GhostyStartRequest(BaseModel):
    mode: Literal["dry_run", "guide", "live"] = "dry_run"
    project_id: str | None = None


class GhostyStepRequest(BaseModel):
    instruction: str
    mode: Literal["dry_run", "guide", "live"] | None = None
    project_id: str | None = None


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
    voice: str = "emma"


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
        orchestrator.ghosty.observation_mode = cfg.observation_mode
        kairo = KairoVoiceBridge(
            base_url=cfg.kairo_base_url,
            enabled=cfg.kairo_enabled,
        )
        kairo_proc = KairoProcessManager(
            bridge=kairo,
            kairo_dir=cfg.kairo_dir,
            autostart=cfg.kairo_autostart,
        )
        if cfg.kairo_enabled:
            await kairo_proc.ensure_running()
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
            kairo_proc.stop()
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
            "automation_paused": st.orchestrator.execution.automation_paused,
        }

    @app.get("/models")
    async def list_available_models(req: Request) -> dict[str, Any]:
        """Discover available models across configured providers without silent fallbacks."""
        st = _state(req)
        cfg = st.settings
        providers: list[dict[str, Any]] = []

        # Ollama (local, discover via /api/tags)
        ollama_client = build_llm_client_for(cfg, provider="ollama")
        ollama_models = await ollama_client.list_models()  # type: ignore[attr-defined]
        providers.append({
            "provider": "ollama",
            "label": "Ollama (Local)",
            "configured": True,
            "default_model": cfg.ollama_model,
            "models": ollama_models or [cfg.ollama_model],
            "discovered": bool(ollama_models),
        })

        # Gemini Free Tier (requires user API key)
        gemini_configured = bool(cfg.gemini_api_key)
        gemini_models: list[str] = []
        if gemini_configured:
            gemini_client = build_llm_client_for(cfg, provider="gemini_free")
            gemini_models = await gemini_client.list_models()  # type: ignore[attr-defined]
        providers.append({
            "provider": "gemini_free",
            "label": "Gemini",
            "configured": gemini_configured,
            "default_model": cfg.gemini_model,
            "models": gemini_models or [cfg.gemini_model],
            "discovered": bool(gemini_models),
        })

        # OpenAI-compatible endpoint
        oai_configured = bool(cfg.openai_compatible_base_url)
        oai_models: list[str] = []
        if oai_configured and cfg.openai_compatible_api_key:
            oai_client = build_llm_client_for(cfg, provider="openai_compatible")
            oai_models = await oai_client.list_models()  # type: ignore[attr-defined]
        providers.append({
            "provider": "openai_compatible",
            "label": "OpenAI-compatible",
            "configured": bool(oai_configured and cfg.openai_compatible_api_key),
            "default_model": cfg.openai_compatible_model,
            "models": oai_models or [cfg.openai_compatible_model],
            "discovered": bool(oai_models),
        })

        if cfg.llm_provider == "mock":
            providers.append({
                "provider": "mock",
                "label": "Mock (Offline Test)",
                "configured": True,
                "default_model": "mock-1",
                "models": ["mock-1"],
                "discovered": True,
            })

        return {
            "default_provider": cfg.llm_provider,
            "default_model": default_model_for_provider(cfg, cfg.llm_provider),
            "providers": providers,
        }

    @app.post("/chat", response_model=ChatResponse)
    async def chat(body: ChatRequest, req: Request) -> ChatResponse:
        st = _state(req)
        prior_history: list[dict[str, str]] = []
        conv_record: dict[str, Any] | None = None
        if not body.ephemeral and body.conversation_id:
            conv_record = await st.store.get_conversation(body.conversation_id)
            prior_msgs = await st.store.get_conversation_messages(body.conversation_id)
            prior_history = [
                {"role": str(m["role"]), "content": str(m["content"])}
                for m in prior_msgs
            ]

        # Explicit user selection > conversation scope > configured default.
        # Never silently switch providers/models on failure.
        selected_provider = (
            body.provider
            or (conv_record.get("provider") if conv_record else None)
            or st.settings.llm_provider
        )
        selected_model = (
            body.model
            or (conv_record.get("model") if conv_record else None)
            or default_model_for_provider(st.settings, selected_provider)
        )
        uses_override = (
            selected_provider != st.settings.llm_provider
            or selected_model != default_model_for_provider(st.settings, selected_provider)
        )
        override_llm: LLMClient | None = None
        if uses_override:
            try:
                override_llm = build_llm_client_for(
                    st.settings,
                    provider=selected_provider,
                    model=selected_model,
                )
            except LLMProviderError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

        res = await st.orchestrator.handle_user_message(
            body.message,
            project_id=body.project_id,
            history=prior_history,
            llm=override_llm,
            provider_name=selected_provider,
            model_name=selected_model,
            mode=body.mode,
        )
        conv_id: str | None = None
        if not body.ephemeral:
            conv_id = body.conversation_id
            if not conv_id:
                created = await st.store.create_conversation(
                    project_id=body.project_id,
                    title=body.message.strip()[:60] or "New conversation",
                    provider=selected_provider,
                    model=selected_model,
                )
                conv_id = created["id"]
            elif body.provider or body.model:
                await st.store.set_conversation_model(
                    conv_id, provider=selected_provider, model=selected_model
                )
            await st.store.append_message(
                conversation_id=conv_id,
                role="user",
                content=body.message,
            )
            await st.store.append_message(
                conversation_id=conv_id,
                role="assistant",
                content=res.reply,
                meta=res.model_dump(mode="json"),
            )
        return ChatResponse(**res.model_dump(), conversation_id=conv_id, ephemeral=body.ephemeral)

    @app.get("/conversations")
    async def list_conversations(
        req: Request,
        project_id: str | None = None,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> list[dict[str, Any]]:
        st = _state(req)
        return await st.store.list_conversations(project_id=project_id, limit=limit)

    @app.post("/conversations")
    async def create_conversation(
        body: CreateConversationRequest, req: Request
    ) -> dict[str, Any]:
        st = _state(req)
        provider = body.provider or st.settings.llm_provider
        model = body.model or default_model_for_provider(st.settings, provider)
        return await st.store.create_conversation(
            project_id=body.project_id,
            title=body.title,
            provider=provider,
            model=model,
        )

    @app.patch("/conversations/{conversation_id}/model")
    async def set_conversation_model(
        conversation_id: str, body: UpdateConversationModelRequest, req: Request
    ) -> dict[str, Any]:
        st = _state(req)
        updated = await st.store.set_conversation_model(
            conversation_id, provider=body.provider, model=body.model
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"updated": True, "provider": body.provider, "model": body.model}

    @app.get("/conversations/{conversation_id}/messages")
    async def get_conversation_messages(
        conversation_id: str, req: Request
    ) -> list[dict[str, Any]]:
        st = _state(req)
        return await st.store.get_conversation_messages(conversation_id)

    @app.patch("/conversations/{conversation_id}")
    async def rename_conversation(
        conversation_id: str, body: CreateConversationRequest, req: Request
    ) -> dict[str, bool]:
        st = _state(req)
        updated = await st.store.rename_conversation(conversation_id, body.title)
        return {"updated": updated}

    @app.delete("/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str, req: Request) -> dict[str, bool]:
        st = _state(req)
        deleted = await st.store.delete_conversation(conversation_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"deleted": True}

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

    @app.get("/graph/edges")
    async def list_graph_edges(
        req: Request,
        project_id: str | None = None,
        limit: int = Query(default=200, ge=1, le=500),
    ) -> list[dict[str, Any]]:
        st = _state(req)
        edges = await st.store.list_edges(project_id=project_id, limit=limit)
        return [e.model_dump(mode="json") for e in edges]

    @app.post("/graph/nodes/{node_id}/confirm")
    async def confirm_graph_node(node_id: str, req: Request) -> dict[str, Any]:
        st = _state(req)
        try:
            node = await st.store.confirm_node(node_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return node.model_dump(mode="json")

    @app.post("/graph/connect")
    async def connect_graph_ideas(
        req: Request, project_id: str | None = None
    ) -> dict[str, Any]:
        st = _state(req)
        res = await st.orchestrator.idea_connector.connect_ideas(project_id=project_id)
        return res.model_dump(mode="json")

    @app.post("/observations/read-url")
    async def read_url_and_ingest(body: ReadUrlRequest, req: Request) -> dict[str, Any]:
        st = _state(req)
        extractor = MarkItDownExtractor()
        try:
            doc = await extractor.extract_url(body.url)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        preview = doc.chunks[0][:400] if doc.chunks else ""
        res_node = await st.memory.record_observation(
            node_type=NodeType.RESOURCE,
            title=doc.title,
            content=preview,
            project_id=body.project_id,
            source_type="observation",
            source_id="url_reader",
            epistemic_status=EpistemicStatus.OBSERVED,
            metadata={"url": doc.path, "concepts": doc.concepts, "chunk_count": len(doc.chunks)},
        )
        for concept in doc.concepts[:5]:
            c_node = await st.memory.record_hypothesis(
                node_type=NodeType.KNOWLEDGE,
                title=f"Concept: {concept}",
                content=f"Extracted from {doc.path}",
                project_id=body.project_id,
                source_id="url_reader",
            )
            await st.memory.link_nodes(
                source_node_id=c_node.id,
                target_node_id=res_node.id,
                edge_type=EdgeType.DERIVED_FROM,
                rationale="Deep reading URL extraction",
                source_type="observation",
                source_id="url_reader",
                epistemic_status=EpistemicStatus.HYPOTHESIS,
            )
        return {
            "resource_id": res_node.id,
            "title": doc.title,
            "concepts": doc.concepts,
            "chunk_count": len(doc.chunks),
        }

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
                if resolved.target_type in {
                    "open_app",
                    "open_target",
                    "media_control",
                    "save_note",
                    "run_manifest_command",
                }:
                    try:
                        await st.orchestrator.execution.execute_approved(
                            resolved.id,
                            allowed_dirs=st.settings.allowed_watch_dirs,
                            notes_dir=st.settings.notes_dir,
                            manifest_path=st.settings.commands_manifest_path,
                        )
                    except (PermissionError, FileNotFoundError, ValueError) as exc:
                        raise HTTPException(status_code=400, detail=str(exc)) from exc
                elif resolved.target_type == "ghosty_command":
                    from ghostclaw.ghosty.commands import GhostyCommand

                    cmd = GhostyCommand(
                        verb=str(resolved.payload.get("verb", "")),
                        args=dict(resolved.payload.get("args", {})),
                        raw=str(resolved.payload.get("raw", "")),
                    )
                    from ghostclaw.ghosty.desktop_driver import execute_linux_command

                    outcome = execute_linux_command(
                        cmd, st.orchestrator.ghosty.last_snapshot
                    )
                    await st.store.record_audit_log(
                        action_type=f"ghosty_{cmd.verb}",
                        target=cmd.raw,
                        command=[cmd.verb],
                        ok=outcome.ok,
                        detail=outcome.message,
                        approval_id=resolved.id,
                    )
            else:
                resolved = await st.memory.reject_approval(approval_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return resolved.model_dump(mode="json")

    @app.get("/activity")
    async def list_agent_activity(req: Request) -> dict[str, Any]:
        st = _state(req)
        audit = await st.store.list_audit_logs(limit=20)
        return {
            "turns": st.orchestrator.recent_activity[:20],
            "audit": audit,
        }

    @app.get("/audit")
    async def list_audit(
        req: Request, limit: int = Query(default=50, ge=1, le=200)
    ) -> list[dict[str, Any]]:
        st = _state(req)
        return await st.store.list_audit_logs(limit=limit)

    @app.get("/notes")
    async def list_notes(
        req: Request,
        q: str | None = None,
        category: str | None = None,
        tag: str | None = None,
        project_id: str | None = None,
        pinned_only: bool = False,
    ) -> list[dict[str, Any]]:
        st = _state(req)
        from ghostclaw.notes_service import NotesKnowledgeService

        svc = NotesKnowledgeService(notes_dir=st.settings.notes_dir, store=st.store)
        return await svc.list_notes(
            q=q, category=category, tag=tag, project_id=project_id, pinned_only=pinned_only
        )

    @app.get("/notes/{filename}")
    async def read_note(filename: str, req: Request) -> dict[str, Any]:
        st = _state(req)
        from ghostclaw.notes_service import NotesKnowledgeService

        svc = NotesKnowledgeService(notes_dir=st.settings.notes_dir, store=st.store)
        try:
            return await svc.get_note_detail(filename)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/commands")
    async def list_commands(req: Request) -> dict[str, dict[str, object]]:
        st = _state(req)
        return CommandManifest(st.settings.commands_manifest_path).load_commands()

    @app.post("/automation/pause")
    async def pause_automation(req: Request) -> dict[str, bool]:
        st = _state(req)
        st.orchestrator.execution.automation_paused = True
        return {"automation_paused": True}

    @app.post("/automation/resume")
    async def resume_automation(req: Request) -> dict[str, bool]:
        st = _state(req)
        st.orchestrator.execution.automation_paused = False
        return {"automation_paused": False}

    @app.post("/ppi/activity")
    async def log_ppi_activity(body: PpiActivityRequest, req: Request) -> dict[str, str]:
        st = _state(req)
        act_id = await st.orchestrator.ppi.record_activity(
            project_id=body.project_id,
            category=body.category,
            duration_minutes=body.duration_minutes,
            summary=body.summary,
            user_confirmed=body.user_confirmed,
        )
        return {"id": act_id}

    @app.get("/ppi/review")
    async def get_ppi_review(
        req: Request,
        days: int = Query(default=7, ge=1, le=90),
        project_id: str | None = None,
    ) -> dict[str, Any]:
        st = _state(req)
        report = await st.orchestrator.ppi.generate_weekly_review(
            window_days=days, project_id=project_id
        )
        return report.model_dump(mode="json")

    @app.post("/ppi/feedback")
    async def submit_ppi_feedback(body: PpiFeedbackRequest, req: Request) -> dict[str, str]:
        st = _state(req)
        fb_id = await st.orchestrator.ppi.record_feedback(
            recommendation_key=body.recommendation_key,
            outcome=body.outcome,
            user_note=body.user_note,
        )
        return {"id": fb_id}

    @app.post("/ppi/adjust-goal")
    async def propose_ppi_goal_adjustment(
        body: PpiGoalAdjustRequest, req: Request
    ) -> dict[str, Any]:
        st = _state(req)
        item = await st.orchestrator.ppi.propose_goal_adjustment(
            node_id=body.node_id,
            proposed_title=body.proposed_title,
            proposed_lifecycle=body.proposed_lifecycle,
            rationale=body.rationale,
        )
        return item.model_dump(mode="json")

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

    @app.get("/voice/voices")
    async def voice_list(req: Request) -> list[dict[str, Any]]:
        st = _state(req)
        return await st.kairo.list_voices()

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

    @app.websocket("/ws/voice")
    async def voice_realtime_ws(
        websocket: WebSocket,
        project_id: str | None = None,
        voice: str = "emma",
        language_mode: str = "hinglish",
        target: Literal["chat", "ghosty"] = "chat",
        ghosty_mode: Literal["dry_run", "guide", "live"] = "live",
    ) -> None:
        """Full-duplex voice relay: browser PCM16 <-> Kairo WS /v1/realtime <-> Orchestrator."""
        import asyncio
        import json

        import websockets

        st: AppState = websocket.app.state.gc
        await websocket.accept()
        if not st.settings.kairo_enabled:
            await websocket.send_json({"type": "error", "detail": "Kairo voice is disabled."})
            await websocket.close(code=1008)
            return

        try:
            async with websockets.connect(st.kairo.realtime_ws_url) as kairo_ws:
                await kairo_ws.send(
                    json.dumps(
                        {
                            "type": "session.update",
                            "data": {"language_mode": language_mode, "voice": voice},
                        }
                    )
                )

                async def browser_to_kairo() -> None:
                    while True:
                        msg = await websocket.receive()
                        if msg.get("bytes") is not None:
                            await kairo_ws.send(msg["bytes"])
                        elif msg.get("text") is not None:
                            await kairo_ws.send(msg["text"])

                async def kairo_to_browser() -> None:
                    async for raw in kairo_ws:
                        if isinstance(raw, bytes):
                            await websocket.send_bytes(raw)
                            continue
                        await websocket.send_text(raw)
                        try:
                            ev = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if ev.get("type") == "stt.final":
                            transcript = str(ev.get("data", {}).get("text", "")).strip()
                            if transcript:
                                if target == "ghosty":
                                    from ghostclaw.ghosty.narrator import sanitize_for_speech

                                    low = transcript.lower().rstrip(".!?")
                                    if low in {"pause", "hold on"}:
                                        g_res = st.orchestrator.ghosty.pause()
                                    elif low in {"resume", "unpause"}:
                                        g_res = await st.orchestrator.ghosty.resume()
                                    elif low in {"stop", "stop listening", "cancel"}:
                                        g_res = st.orchestrator.ghosty.stop()
                                        st.memory.working.put("ghosty", "active", False)
                                    elif low in {"quit", "exit", "exit ghosty"}:
                                        g_res = st.orchestrator.ghosty.exit_session()
                                        st.memory.working.put("ghosty", "active", False)
                                    elif "explain" in low or "what are you doing" in low:
                                        g_res = st.orchestrator.ghosty.explain()
                                    elif low in {"continue", "do it", "do that"}:
                                        g_res = await st.orchestrator.ghosty.continue_session()
                                    else:
                                        st.memory.working.put(
                                            "ghosty", "active", True, ttl_seconds=1800
                                        )
                                        g_res = await st.orchestrator.ghosty.step(
                                            transcript,
                                            mode=ghosty_mode,
                                            project_id=project_id,
                                        )
                                    payload = {
                                        "ok": g_res.ok,
                                        "summary": g_res.summary,
                                        "command": g_res.command,
                                        "approval_id": g_res.approval_id,
                                        **st.orchestrator.ghosty.status_dict(),
                                    }
                                    await websocket.send_json(
                                        {"type": "ghosty.result", "data": payload}
                                    )
                                    reply_speech = (
                                        g_res.speech_text or sanitize_for_speech(g_res.summary)
                                    )
                                else:
                                    orch_res = await st.orchestrator.handle_user_message(
                                        transcript, project_id=project_id, mode="auto"
                                    )
                                    await websocket.send_json(
                                        {
                                            "type": "ghostclaw.reply",
                                            "data": orch_res.model_dump(mode="json"),
                                        }
                                    )
                                    reply_speech = orch_res.reply
                                if reply_speech:
                                    await kairo_ws.send(
                                        json.dumps(
                                            {
                                                "type": "tts.synthesize",
                                                "data": {"text": reply_speech, "final": True},
                                            }
                                        )
                                    )

                t1 = asyncio.create_task(browser_to_kairo())
                t2 = asyncio.create_task(kairo_to_browser())
                _, pending = await asyncio.wait(
                    {t1, t2}, return_when=asyncio.FIRST_COMPLETED
                )
                for p in pending:
                    p.cancel()
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            try:
                await websocket.send_json({"type": "error", "detail": str(exc)})
            except Exception:
                pass

    @app.get("/ghosty/state")
    async def ghosty_state(req: Request) -> dict[str, Any]:
        return _state(req).orchestrator.ghosty.status_dict()

    @app.get("/ghosty/doctor")
    async def ghosty_doctor(req: Request) -> dict[str, Any]:
        from ghostclaw.ghosty.doctor import diagnose_ghosty_env

        return diagnose_ghosty_env(display=_state(req).orchestrator.ghosty.display)

    @app.post("/ghosty/start")
    async def ghosty_start(body: GhostyStartRequest, req: Request) -> dict[str, Any]:
        st = _state(req)
        res = await st.orchestrator.ghosty.start(mode=body.mode, project_id=body.project_id)
        st.memory.working.put("ghosty", "active", res.ok, ttl_seconds=1800)
        return {
            "ok": res.ok,
            "summary": res.summary,
            "error": res.error,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/step")
    async def ghosty_step(body: GhostyStepRequest, req: Request) -> dict[str, Any]:
        st = _state(req)
        res = await st.orchestrator.ghosty.step(
            body.instruction, mode=body.mode, project_id=body.project_id
        )
        return {
            "ok": res.ok,
            "summary": res.summary,
            "command": res.command,
            "approval_id": res.approval_id,
            "needs_clarification": res.needs_clarification,
            "clarification_question": res.clarification_question,
            "error": res.error,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/capture")
    async def ghosty_capture(req: Request) -> dict[str, Any]:
        st = _state(req)
        try:
            frame = st.orchestrator.ghosty.capture_once()
        except RuntimeError as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {
            "ok": True,
            "frame": {
                "seq": frame.seq,
                "width": frame.width,
                "height": frame.height,
                "changed": frame.changed,
                "diff_score": frame.diff_score,
                "source": frame.source,
            },
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/stop")
    async def ghosty_stop(req: Request) -> dict[str, Any]:
        st = _state(req)
        res = st.orchestrator.ghosty.stop()
        st.memory.working.put("ghosty", "active", False)
        return {
            "ok": res.ok,
            "summary": res.summary,
            "speech_text": res.speech_text,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/pause")
    async def ghosty_pause(req: Request) -> dict[str, Any]:
        st = _state(req)
        res = st.orchestrator.ghosty.pause()
        return {
            "ok": res.ok,
            "summary": res.summary,
            "speech_text": res.speech_text,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/resume")
    async def ghosty_resume(req: Request) -> dict[str, Any]:
        st = _state(req)
        res = await st.orchestrator.ghosty.resume()
        st.memory.working.put("ghosty", "active", True, ttl_seconds=1800)
        return {
            "ok": res.ok,
            "summary": res.summary,
            "speech_text": res.speech_text,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/exit")
    async def ghosty_exit(req: Request) -> dict[str, Any]:
        st = _state(req)
        res = st.orchestrator.ghosty.exit_session()
        st.memory.working.put("ghosty", "active", False)
        return {
            "ok": res.ok,
            "summary": res.summary,
            "speech_text": res.speech_text,
            **st.orchestrator.ghosty.status_dict(),
        }

    @app.post("/ghosty/float")
    async def ghosty_launch_float(req: Request) -> dict[str, Any]:
        import subprocess
        import sys

        st = _state(req)
        base_url = f"http://{st.settings.host}:{st.settings.port}"
        subprocess.Popen(
            [sys.executable, "-m", "ghostclaw.ghosty.floating_ui", "--server-url", base_url],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return {"ok": True, "summary": "Launched floating Ghosty desktop window."}

    from ghostclaw.api.enhanced_routes import router as enhanced_router

    app.include_router(enhanced_router)

    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")

    return app

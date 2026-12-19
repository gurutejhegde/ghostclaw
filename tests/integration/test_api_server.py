"""Integration tests for GhostClaw FastAPI endpoints and Kairo voice fallback."""

from pathlib import Path

from fastapi.testclient import TestClient

from ghostclaw.api.app import create_app
from ghostclaw.config import Settings


def test_fastapi_full_workflow(tmp_path: Path) -> None:
    cfg = Settings(data_dir=tmp_path, llm_provider="mock", kairo_enabled=False)
    app = create_app(cfg)

    with TestClient(app) as client:
        # 0. Root serves built frontend/dist HTML when present
        root = client.get("/")
        assert root.status_code == 200

        # 1. Health check
        h = client.get("/health")
        assert h.status_code == 200
        h_data = h.json()
        assert h_data["status"] == "ok"
        assert h_data["llm_provider"] == "mock"
        assert h_data["llm_healthy"] is True
        assert h_data["kairo_healthy"] is False

        # 2. Onboarding via /chat
        chat_res = client.post(
            "/chat",
            json={
                "message": "My goal is to build GhostClaw V1.",
                "project_id": "proj_gc",
                "mode": "onboard",
            },
        )
        assert chat_res.status_code == 200
        assert chat_res.json()["epistemic_status"] == "confirmed"

        # 3. Simulated observation -> creates observed/hypothesis/unknown nodes
        sim_res = client.post(
            "/observations/simulate",
            json={"scenario": "tutorial_download", "project_id": "proj_gc"},
        )
        assert sim_res.status_code == 200
        assert len(sim_res.json()) == 1

        nodes_res = client.get("/graph/nodes", params={"project_id": "proj_gc"})
        assert nodes_res.status_code == 200
        nodes = nodes_res.json()
        assert len(nodes) >= 2

        hyp = next((n for n in nodes if n["epistemic_status"] == "hypothesis"), None)
        assert hyp is not None

        # Explicit confirmation via endpoint
        conf_res = client.post(f"/graph/nodes/{hyp['id']}/confirm")
        assert conf_res.status_code == 200
        assert conf_res.json()["epistemic_status"] == "confirmed"

        # 4. Permissions grant & revoke
        watch_dir = tmp_path / "downloads"
        watch_dir.mkdir()
        grant_res = client.post(
            "/permissions/grant",
            json={"scope_type": "watch_dir", "scope_value": str(watch_dir)},
        )
        assert grant_res.status_code == 200
        assert grant_res.json()["granted"] is True

        list_perms = client.get("/permissions")
        assert len(list_perms.json()) == 1

        rev_res = client.post(
            "/permissions/revoke",
            json={"scope_type": "watch_dir", "scope_value": str(watch_dir)},
        )
        assert rev_res.status_code == 200

        # 5. Recovery endpoint
        rec_res = client.get("/recovery", params={"project_id": "proj_gc"})
        assert rec_res.status_code == 200
        assert "summary" in rec_res.json()

        # 6. Kairo voice disabled returns 503 cleanly and empty voices list
        voice_res = client.post("/voice/synthesize", json={"text": "Hello"})
        assert voice_res.status_code == 503
        voices_list = client.get("/voice/voices")
        assert voices_list.status_code == 200
        assert voices_list.json() == []

        # 7. Visual Graph edges & Real Agent Activity endpoints
        edges_res = client.get("/graph/edges", params={"project_id": "proj_gc"})
        assert edges_res.status_code == 200
        assert isinstance(edges_res.json(), list)

        act_res = client.get("/activity")
        assert act_res.status_code == 200
        assert "turns" in act_res.json() and len(act_res.json()["turns"]) >= 1
        assert "audit" in act_res.json()

"""Integration tests for Ghosty FastAPI endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from ghostclaw.api.app import create_app
from ghostclaw.config import Settings


def test_ghosty_api_lifecycle(monkeypatch, tmp_path: Path) -> None:
    from types import SimpleNamespace

    from ghostclaw.execution.app_controller import ControlResult
    from ghostclaw.ghosty.browser import BrowserUnavailableError

    monkeypatch.setattr(
        "ghostclaw.execution.app_controller.AppController.open_target",
        lambda self, target, **kw: ControlResult(
            ok=True, command=["xdg-open"], message=f"Opened {target}"
        ),
    )

    async def _no_browser(self, **kw):
        raise BrowserUnavailableError("No browser in test sandbox")

    monkeypatch.setattr(
        "ghostclaw.ghosty.browser.BrowserController.ensure_connected",
        _no_browser,
    )
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=""),
    )
    settings = Settings(
        data_dir=tmp_path,
        db_path=tmp_path / "ghostclaw.db",
        llm_provider="mock",
        observation_mode="simulated",
    )
    with TestClient(create_app(settings)) as client:
        st = client.get("/ghosty/state").json()
        assert st["state"] == "idle"
        assert st["mode"] == "dry_run"

        started = client.post(
            "/ghosty/start", json={"mode": "dry_run", "project_id": "proj_api"}
        ).json()
        assert started["ok"] is True
        assert started["state"] == "running"
        assert started["frame_seq"] >= 1

        step = client.post("/ghosty/step", json={"instruction": "scroll down"}).json()
        assert step["ok"] is True
        assert "scroll" in step["command"]

        cap = client.post("/ghosty/capture").json()
        assert cap["ok"] is True
        assert cap["frame"]["source"] == "simulated"

        # Safe everyday command in live mode executes directly
        live_open = client.post(
            "/ghosty/step", json={"instruction": "open https://github.com", "mode": "live"}
        ).json()
        assert live_open["ok"] is True
        assert live_open["approval_id"] is None

        # Destructive shortcut in live mode queues inline approval and resolves cleanly
        live_step = client.post(
            "/ghosty/step", json={"instruction": "press ctrl+q", "mode": "live"}
        ).json()
        assert live_step["ok"] is True
        aid = live_step["approval_id"]
        assert aid is not None
        resolved = client.post(f"/approvals/{aid}/resolve", json={"decision": "approved"})
        assert resolved.status_code == 200

        paused = client.post("/ghosty/pause").json()
        assert paused["state"] == "paused"
        resumed = client.post("/ghosty/resume").json()
        assert resumed["state"] == "running"

        stopped = client.post("/ghosty/stop").json()
        assert stopped["ok"] is True
        assert stopped["state"] == "stopped"

        exited = client.post("/ghosty/exit").json()
        assert exited["state"] == "idle"

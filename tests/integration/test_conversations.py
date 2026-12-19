"""Integration tests for persistent conversation history and temporary/ephemeral chat."""

from pathlib import Path

from fastapi.testclient import TestClient

from ghostclaw.api.app import create_app
from ghostclaw.config import Settings


def test_persistent_conversation_and_temporary_chat(tmp_path: Path) -> None:
    app = create_app(Settings(data_dir=tmp_path, llm_provider="mock"))
    with TestClient(app) as client:
        # 1. Persistent chat auto-creates a conversation thread
        r1 = client.post(
            "/chat",
            json={"message": "Hello GhostClaw", "project_id": "proj_hist"},
        )
        assert r1.status_code == 200
        conv_id = r1.json()["conversation_id"]
        assert conv_id is not None
        assert r1.json()["ephemeral"] is False

        # Second turn appends to the same thread
        r2 = client.post(
            "/chat",
            json={
                "message": "Second turn",
                "project_id": "proj_hist",
                "conversation_id": conv_id,
            },
        )
        assert r2.status_code == 200
        assert r2.json()["conversation_id"] == conv_id

        convs = client.get("/conversations", params={"project_id": "proj_hist"}).json()
        assert len(convs) == 1
        assert convs[0]["id"] == conv_id

        msgs = client.get(f"/conversations/{conv_id}/messages").json()
        assert len(msgs) == 4
        assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]

        # 2. Temporary (ephemeral) chat does NOT create a thread or messages
        r_tmp = client.post(
            "/chat",
            json={
                "message": "Secret temporary thought",
                "project_id": "proj_hist",
                "ephemeral": True,
            },
        )
        assert r_tmp.status_code == 200
        assert r_tmp.json()["conversation_id"] is None
        assert r_tmp.json()["ephemeral"] is True

        convs_after = client.get("/conversations", params={"project_id": "proj_hist"}).json()
        assert len(convs_after) == 1

        # 3. Delete conversation
        del_res = client.delete(f"/conversations/{conv_id}")
        assert del_res.status_code == 200
        assert client.get("/conversations", params={"project_id": "proj_hist"}).json() == []

"""Server smoke tests via FastAPI TestClient (scripted seats, no network)."""

from fastapi.testclient import TestClient

from mafia.enums import Role
from mafia.server.app import app, manager

client = TestClient(app)


def test_create_start_and_stream_god_view():
    n = 7
    resp = client.post("/api/game", json={
        "roles": {"godfather": 1, "mafia": 1, "detective": 1, "doctor": 0, "citizen": 4},
        "controllers": ["scripted"] * n,
        "seed": 4,
        "reaction_policy": "off",
        "challenge_policy": "off",
    })
    assert resp.status_code == 200
    body = resp.json()
    gid = body["game_id"]
    assert len(body["seats"]) == 7

    with client.websocket_connect(f"/ws/{gid}?viewer=god") as ws:
        ws.send_json({"kind": "start"})
        seen = set()
        for _ in range(400):
            msg = ws.receive_json()
            if msg.get("kind") == "event":
                seen.add(msg["type"])
                if msg["type"] == "game_over":
                    break
        assert "game_started" in seen
        assert "game_over" in seen


def test_player_view_hides_secrets():
    n = 7
    resp = client.post("/api/game", json={
        "roles": {"godfather": 1, "mafia": 1, "detective": 1, "doctor": 0, "citizen": 4},
        "controllers": ["scripted"] * n, "seed": 9,
        "reaction_policy": "off", "challenge_policy": "off",
    })
    gid = resp.json()["game_id"]
    # white-box: pick a basic-citizen seat (not mafia, not detective) for the viewer,
    # so mafia chat / detective results are genuinely off-limits to it.
    sess = manager.get(gid)
    citizen = next(p.id for p in sess.players
                   if not p.role.is_mafia and p.role == Role.CITIZEN)

    with client.websocket_connect(f"/ws/{gid}?viewer={citizen}") as ws:
        ws.send_json({"kind": "start"})
        leaked_roles = 0
        forbidden = {"mafia_chat", "mafia_kill_choice", "detective_result", "belief_updated"}
        leaked_forbidden = 0
        seat0 = citizen
        for _ in range(600):
            msg = ws.receive_json()
            if msg.get("kind") != "event":
                continue
            if msg["type"] == "role_assigned" and seat0 not in msg.get("audience", []):
                leaked_roles += 1
            if msg["type"] in forbidden:
                leaked_forbidden += 1
            if msg["type"] == "game_over":
                break
        assert leaked_roles == 0
        assert leaked_forbidden == 0


def test_log_endpoint():
    resp = client.post("/api/game", json={
        "roles": {"godfather": 1, "mafia": 1, "detective": 1, "doctor": 0, "citizen": 4},
        "controllers": ["scripted"] * 7,
        "reaction_policy": "off", "challenge_policy": "off"})
    gid = resp.json()["game_id"]
    client.post(f"/api/game/{gid}/start")
    log = client.get(f"/api/game/{gid}/log")
    assert log.status_code == 200

"""FastAPI app: create/start games, stream events over WebSocket, serve the UI.

Run:  uvicorn mafia.server.app:app --reload     (or: python scripts/run_server.py)
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ..config import GameConfig, RoleSpec
from .hub import LOG_DIR, SessionManager

WEB_DIR = Path(__file__).resolve().parents[2] / "web"

app = FastAPI(title="Mafia (مافیا) — LLM & Human")
manager = SessionManager()


class CreateGame(BaseModel):
    players: int = 10                       # 7 or 10 (preset rosters) unless `roles` given
    roles: Optional[dict] = None            # optional explicit RoleSpec fields
    controllers: Optional[List[str]] = None  # per-seat: "llm" | "human" | "scripted"
    human_seats: Optional[List[int]] = None  # convenience: which seats are human (rest llm)
    names: Optional[List[str]] = None
    seed: int = 1
    model: Optional[str] = None
    reaction_policy: str = "sampled"
    challenge_policy: str = "gated"


def _build_config(req: CreateGame) -> GameConfig:
    if req.roles:
        roles = RoleSpec(**req.roles)
    else:
        roles = RoleSpec() if req.players == 10 else RoleSpec(
            godfather=1, mafia=1, detective=1, doctor=1, citizen=3)
    cfg = GameConfig(roles=roles, seed=req.seed,
                     reaction_policy=req.reaction_policy, challenge_policy=req.challenge_policy)
    if req.model:
        cfg.model = req.model
    cfg.validate()
    return cfg


@app.post("/api/game")
def create_game(req: CreateGame):
    cfg = _build_config(req)
    n = cfg.roles.total
    if req.controllers and len(req.controllers) == n:
        controllers = req.controllers
    else:
        controllers = ["llm"] * n
        for s in (req.human_seats or []):
            if 0 <= s < n:
                controllers[s] = "human"
    session = manager.create(cfg, controllers, req.names)
    return {
        "game_id": session.id,
        "seats": [{"id": p.id, "name": p.name, "seat": p.seat, "controller": p.controller}
                  for p in session.players],
    }


@app.post("/api/game/{gid}/start")
async def start_game(gid: str):
    s = manager.get(gid)
    if not s:
        return JSONResponse({"error": "no such game"}, status_code=404)
    s.start()
    return {"ok": True, "running": s.is_running()}


@app.post("/api/game/{gid}/control")
async def control_game(gid: str, body: dict):
    s = manager.get(gid)
    if not s:
        return JSONResponse({"error": "no such game"}, status_code=404)
    s.control(body.get("action", ""), body.get("value"))
    return {"ok": True}


@app.get("/api/game/{gid}/log", response_class=PlainTextResponse)
def get_log(gid: str):
    s = manager.get(gid)
    if not s:
        return PlainTextResponse("no such game", status_code=404)
    return s.engine.log.to_jsonl()


@app.get("/api/logs")
def list_logs():
    if not LOG_DIR.exists():
        return {"logs": []}
    items = []
    for p in sorted(LOG_DIR.glob("*.jsonl"), key=lambda x: x.stat().st_mtime, reverse=True):
        items.append({"name": p.name, "size": p.stat().st_size, "mtime": p.stat().st_mtime})
    return {"logs": items}


@app.get("/api/logs/{name}", response_class=PlainTextResponse)
def get_saved_log(name: str):
    # only a bare filename inside LOG_DIR (no path traversal)
    safe = Path(name).name
    path = LOG_DIR / safe
    if not safe.endswith(".jsonl") or not path.exists():
        return PlainTextResponse("no such log", status_code=404)
    return path.read_text(encoding="utf-8")


@app.websocket("/ws/{gid}")
async def ws_endpoint(ws: WebSocket, gid: str, viewer: str = "god"):
    await ws.accept()
    session = manager.get(gid)
    if not session:
        await ws.send_json({"kind": "error", "error": "no such game"})
        await ws.close()
        return
    conn = await session.add_connection(ws, viewer)

    async def writer():
        while True:
            msg = await conn.queue.get()
            await ws.send_json(msg)

    import asyncio
    writer_task = asyncio.create_task(writer())
    try:
        while True:
            data = await ws.receive_json()
            kind = data.get("kind")
            if kind == "action_response":
                session.resolve(data.get("request_id"), data.get("payload") or {})
            elif kind == "control":
                session.control(data.get("action", ""), data.get("value"))
            elif kind == "start":
                session.start()
    except WebSocketDisconnect:
        pass
    finally:
        writer_task.cancel()
        session.remove_connection(conn)


@app.get("/")
def index():
    idx = WEB_DIR / "index.html"
    if idx.exists():
        return FileResponse(str(idx))
    return JSONResponse({"error": "UI not built yet"}, status_code=404)


if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

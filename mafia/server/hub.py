"""GameSession + connection hub (DESIGN §9).

Owns one engine, runs it as a task, fans visibility-filtered events out to every
connected viewer, and bridges human seats: when the engine asks a human to act,
the hub sends an ACTION_REQUEST and awaits the browser's ACTION_RESPONSE.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Dict, List, Optional
from uuid import uuid4

LOG_DIR = Path(__file__).resolve().parents[2] / "logs"

from ..agents import LLMAgent, ScriptedAgent
from ..agents.human import HumanAgent
from ..config import GameConfig
from ..engine import GameEngine
from ..models import deal_players
from ..rng import GameRandom
from .protocol import Pacing, event_visible, serialize_event, serialize_request


class Connection:
    def __init__(self, ws, viewer: str) -> None:
        self.ws = ws
        self.viewer = viewer                 # "god" or a player id
        self.queue: asyncio.Queue = asyncio.Queue()

    def put(self, msg: dict) -> None:
        self.queue.put_nowait(msg)


class GameSession:
    def __init__(self, game_id: str, config: GameConfig,
                 controllers: List[str], names: Optional[List[str]] = None) -> None:
        self.id = game_id
        self.config = config
        rng = GameRandom(config.seed)
        players = deal_players(config, rng, controllers=controllers, names=names)
        self.players = players
        self.pacing = Pacing()
        self.connections: List[Connection] = []
        self.pending: Dict[str, asyncio.Future] = {}
        self._client = None

        agents = {}
        for p in players:
            if p.controller == "llm":
                agents[p.id] = LLMAgent(p.id, self._llm_client(), config, n_players=len(players))
            elif p.controller == "human":
                agents[p.id] = HumanAgent(p.id, bridge=self)
            else:
                agents[p.id] = ScriptedAgent(p.id)

        self.engine = GameEngine(config, players, agents, rng=rng)
        self.engine.pacing = self.pacing
        self.engine.log.subscribe(self._on_event)
        self.task: Optional[asyncio.Task] = None

    def _llm_client(self):
        if self._client is None:
            import os
            from llm import LLMClient
            # Pass a placeholder key if none is set so construction never throws;
            # real calls will fail and the agent falls back to a safe default.
            self._client = LLMClient(
                model=self.config.model,
                api_key=os.environ.get("OPENAI_API_KEY") or "MISSING",
                base_url=os.environ.get("OPENAI_BASE_URL"),
                max_retries=4, timeout=90)
        return self._client

    # ---- lifecycle ----
    def start(self) -> None:
        if self.task is None:
            self.task = asyncio.create_task(self._run_and_save())

    async def _run_and_save(self) -> None:
        try:
            await self.engine.run()
        finally:
            self.save_log()

    def save_log(self) -> Path:
        LOG_DIR.mkdir(exist_ok=True)
        path = LOG_DIR / f"{self.id}.jsonl"
        path.write_text(self.engine.log.to_jsonl(), encoding="utf-8")
        return path

    def is_running(self) -> bool:
        return self.task is not None and not self.task.done()

    # ---- event fan-out ----
    def _on_event(self, ev) -> None:
        msg = serialize_event(ev)
        for conn in list(self.connections):
            if event_visible(ev, self.engine.state, conn.viewer):
                conn.put(msg)

    async def add_connection(self, ws, viewer: str) -> Connection:
        conn = Connection(ws, viewer)
        # replay the backlog so a late joiner reconstructs current state
        for ev in self.engine.log.events:
            if event_visible(ev, self.engine.state, viewer):
                conn.put(serialize_event(ev))
        conn.put({"kind": "hello", "viewer": viewer, "game_id": self.id,
                  "running": self.is_running()})
        self.connections.append(conn)
        return conn

    def remove_connection(self, conn: Connection) -> None:
        if conn in self.connections:
            self.connections.remove(conn)

    # ---- human-input bridge (used by HumanAgent) ----
    async def request(self, player_id: str, req, view) -> Optional[dict]:
        rid = uuid4().hex
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self.pending[rid] = fut
        msg = serialize_request(rid, player_id, req, view)
        sent = False
        for conn in self.connections:
            if conn.viewer == player_id:
                conn.put(msg)
                sent = True
        timeout = (req.deadline_s if req.deadline_s and req.deadline_s > 0 else 45) + (5 if sent else 0)
        try:
            return await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError:
            return None
        finally:
            self.pending.pop(rid, None)

    def resolve(self, rid: str, data: dict) -> None:
        fut = self.pending.get(rid)
        if fut and not fut.done():
            fut.set_result(data)

    # ---- spectator controls ----
    def control(self, action: str, value=None) -> None:
        if action == "pause":
            self.pacing.pause()
        elif action == "resume":
            self.pacing.resume()
        elif action == "step":
            self.pacing.step()
        elif action == "speed":
            self.pacing.set_speed(value or 0.0)


class SessionManager:
    def __init__(self) -> None:
        self.sessions: Dict[str, GameSession] = {}

    def create(self, config: GameConfig, controllers: List[str],
               names: Optional[List[str]] = None) -> GameSession:
        gid = uuid4().hex[:8]
        s = GameSession(gid, config, controllers, names)
        self.sessions[gid] = s
        return s

    def get(self, gid: str) -> Optional[GameSession]:
        return self.sessions.get(gid)

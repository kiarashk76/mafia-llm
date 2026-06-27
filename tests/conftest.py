"""Shared test helpers: build engines with explicit roles + scripted handlers."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mafia import GameConfig, GameEngine, GameRandom, Role, deal_players  # noqa: E402
from mafia.agents import ScriptedAgent  # noqa: E402
from mafia.enums import DecisionKind  # noqa: E402


def make_engine(
    config: GameConfig,
    role_assignment: List[Role],
    handlers_by_seat: Optional[Dict[int, Dict[DecisionKind, object]]] = None,
) -> GameEngine:
    rng = GameRandom(config.seed)
    players = deal_players(config, rng, role_assignment=role_assignment)
    handlers_by_seat = handlers_by_seat or {}
    agents = {p.id: ScriptedAgent(p.id, handlers=handlers_by_seat.get(p.seat, {}))
              for p in players}
    return GameEngine(config, players, agents, rng=rng)


def vote_for(*pids: str):
    """Handler factory: always cast these votes."""
    return lambda req, view: {"votes": list(pids)}


def run(coro):
    return asyncio.run(coro)

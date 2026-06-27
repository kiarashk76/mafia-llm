"""Serialization + visibility projection for the WebSocket protocol (DESIGN §9).

A connection is either the omniscient God view or a specific seat. Each event is
filtered with the engine's own visibility rules before it leaves the server, so
a human can never receive another player's secrets.
"""

from __future__ import annotations

import asyncio
from typing import Optional

from ..events import Event
from ..models import GameState
from ..views import visible_to


class Pacing:
    """Pause / resume / speed for spectator control of all-LLM games."""
    def __init__(self) -> None:
        self._resume = asyncio.Event()
        self._resume.set()
        self.delay = 0.0
        self._step = False

    async def tick(self) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)
        await self._resume.wait()
        if self._step:               # one-shot: allow this tick, then pause again
            self._step = False
            self._resume.clear()

    def pause(self) -> None:
        self._resume.clear()

    def resume(self) -> None:
        self._step = False
        self._resume.set()

    def step(self) -> None:
        self._step = True
        self._resume.set()

    def set_speed(self, delay: float) -> None:
        self.delay = max(0.0, float(delay))


def serialize_event(ev: Event) -> dict:
    return {"kind": "event", **ev.to_dict()}


def event_visible(ev: Event, state: GameState, viewer: str) -> bool:
    """viewer is 'god' or a player id."""
    if viewer == "god":
        return visible_to(ev, None, omniscient=True)
    try:
        player = state.by_id(viewer)
    except KeyError:
        return visible_to(ev, None, omniscient=False)  # treat unknown as public-only
    return visible_to(ev, player, omniscient=False)


def serialize_request(request_id: str, player_id: str, req, view) -> dict:
    """An ACTION_REQUEST pushed to a human seat."""
    return {
        "kind": "action_request",
        "request_id": request_id,
        "player": player_id,
        "decision": req.kind.value,
        "context": req.context,
        "deadline_s": req.deadline_s,
        "view": {
            "day": view.day, "phase": view.phase,
            "living": [r for r in view.roster if r["alive"]],
            "candidates": req.candidates,
        },
    }

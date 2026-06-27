"""HumanAgent — a seat driven by a person through the web UI.

`decide` delegates to a `bridge` (the server hub) which sends an ACTION_REQUEST
to that player's browser and awaits their ACTION_RESPONSE, with the request's
deadline as a countdown. On timeout/disconnect the bridge returns None and we
fall back to a safe, legal default so the game never stalls.
"""

from __future__ import annotations

from ..decisions import DecisionRequest, DecisionResponse
from ..views import PlayerView
from .base import Agent
from .scripted import ScriptedAgent


class HumanAgent(Agent):
    def __init__(self, player_id: str, bridge) -> None:
        super().__init__(player_id)
        self.bridge = bridge                 # object with: async request(player_id, req, view) -> dict|None
        self._fallback = ScriptedAgent(player_id)

    async def decide(self, req: DecisionRequest, view: PlayerView) -> DecisionResponse:
        data = await self.bridge.request(self.player_id, req, view)
        if not data:
            data = self._fallback._default(req, view)
        return DecisionResponse(req.kind, data)

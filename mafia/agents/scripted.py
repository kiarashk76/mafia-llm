"""ScriptedAgent — deterministic, no network.

Used (a) by the test suite to drive the engine into precise situations, and
(b) as the per-decision fallback when an LLM returns unrecoverable garbage.

Inject behavior with `handlers={DecisionKind.X: fn(req, view) -> data_dict}`.
Anything not overridden uses a safe, legal default.
"""

from __future__ import annotations

from typing import Callable, Dict, Optional

from ..decisions import DecisionRequest, DecisionResponse
from ..enums import DecisionKind
from ..views import PlayerView
from .base import Agent

Handler = Callable[[DecisionRequest, PlayerView], dict]


class ScriptedAgent(Agent):
    def __init__(self, player_id: str, handlers: Optional[Dict[DecisionKind, Handler]] = None) -> None:
        super().__init__(player_id)
        self.handlers: Dict[DecisionKind, Handler] = handlers or {}

    async def decide(self, req: DecisionRequest, view: PlayerView) -> DecisionResponse:
        h = self.handlers.get(req.kind)
        data = h(req, view) if h else self._default(req, view)
        return DecisionResponse(req.kind, data)

    # ---- safe, legal defaults ----
    def _default(self, req: DecisionRequest, view: PlayerView) -> dict:
        k = req.kind
        cands = req.candidates
        if k == DecisionKind.SPEAK:
            return {"speech": "", "confidence": 0, "belief_update": {}}
        if k == DecisionKind.WANT_CHALLENGE:
            return {"want": False}
        if k == DecisionKind.CHOOSE_CHALLENGER:
            return {"choice": None}
        if k == DecisionKind.REACT:
            return {"reaction": "none"}
        if k in (DecisionKind.ACCUSATION_VOTE, DecisionKind.FINAL_VOTE):
            return {"votes": []}
        if k == DecisionKind.MAFIA_DELIBERATE:
            return {"to_team": "", "proposed_target": cands[0] if cands else None}
        if k == DecisionKind.HEAD_MAFIA_DECIDE:
            props = list(req.context.get("proposals", {}).values())
            target = props[0] if props else (cands[0] if cands else None)
            return {"final_target": target}
        if k == DecisionKind.DETECTIVE_QUERY:
            return {"target": cands[0] if cands else None}
        if k == DecisionKind.DOCTOR_SAVE:
            return {"target": cands[0] if cands else None}
        return {}

"""The Agent interface — one method the engine calls for every choice.

The engine is decision-agnostic (DESIGN.md §1A): it does not care whether a
human, a script, or an LLM produced the DecisionResponse.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from ..decisions import DecisionRequest, DecisionResponse
from ..views import PlayerView


class Agent(ABC):
    def __init__(self, player_id: str) -> None:
        self.player_id = player_id

    @abstractmethod
    async def decide(self, req: DecisionRequest, view: PlayerView) -> DecisionResponse:
        """Return a response appropriate to req.kind. Must not mutate game state."""
        raise NotImplementedError

    # Optional lifecycle hooks (no-ops by default).
    async def on_game_start(self, view: PlayerView) -> None:  # pragma: no cover - hook
        pass

    async def on_event(self, ev, view: PlayerView) -> None:  # pragma: no cover - hook
        pass

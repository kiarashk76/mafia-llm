"""Mafia (مافیا) game engine — LLM & human players, Persian rules.

Public surface for building games:
    from mafia import GameConfig, RoleSpec, GameEngine, deal_players, GameRandom
    from mafia.agents import ScriptedAgent
"""

from .config import GameConfig, RoleSpec, ROSTER_7, ROSTER_10
from .engine import GameEngine
from .enums import DecisionKind, EventType, Phase, Role, Side, Visibility
from .events import Event, EventLog
from .models import GameState, Player, deal_players
from .rng import GameRandom

__all__ = [
    "GameConfig", "RoleSpec", "ROSTER_7", "ROSTER_10",
    "GameEngine", "GameState", "Player", "deal_players", "GameRandom",
    "Event", "EventLog",
    "DecisionKind", "EventType", "Phase", "Role", "Side", "Visibility",
]

"""Player and GameState — the live projection the engine mutates and reads.

The event log is authoritative; GameState is a convenience cache (DESIGN.md §4.2),
plus the few pieces of hidden truth the engine must track (roles, head mafia,
detective results, doctor history, pending dawn report).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .config import GameConfig
from .enums import Phase, Role, Side
from .rng import GameRandom


@dataclass
class Player:
    id: str
    name: str
    seat: int
    role: Role
    controller: str = "scripted"      # "scripted" | "llm" | "human"
    alive: bool = True
    strikes: int = 0                  # illegal role-claim strikes (DESIGN §2.9)
    died_phase: Optional[Phase] = None
    died_day: Optional[int] = None

    @property
    def side(self) -> Side:
        return self.role.side


@dataclass
class DawnReport:
    victims: List[str] = field(default_factory=list)   # night-kill victim ids (may be empty)
    saved: bool = False                                # doctor saved the night target


@dataclass
class GameState:
    players: List[Player]
    config: GameConfig
    day: int = 1
    phase: Phase = Phase.SETUP
    head_mafia_id: Optional[str] = None                       # current kill-tiebreaker
    last_speaking_order: List[str] = field(default_factory=list)  # for rotating the starter
    pending_dawn: DawnReport = field(default_factory=DawnReport)
    detective_results: Dict[int, Tuple[str, bool]] = field(default_factory=dict)  # day -> (target, is_mafia)
    doctor_saves: List[str] = field(default_factory=list)     # target id per night the doctor acted
    doctor_save_log: List[dict] = field(default_factory=list)  # {day, target, success(blocked a kill)}
    winner: Optional[Side] = None

    # ---------- lookups ----------
    def by_id(self, pid: str) -> Player:
        for p in self.players:
            if p.id == pid:
                return p
        raise KeyError(pid)

    def by_name(self, name: str) -> Optional[Player]:
        for p in self.players:
            if p.name == name:
                return p
        return None

    def resolve(self, token: str) -> Optional[Player]:
        """Accept an id or a (case-insensitive) name; used to sanitize agent output."""
        for p in self.players:
            if p.id == token:
                return p
        low = (token or "").strip().lower()
        for p in self.players:
            if p.name.lower() == low:
                return p
        return None

    # ---------- groups ----------
    def living(self) -> List[Player]:
        return [p for p in sorted(self.players, key=lambda x: x.seat) if p.alive]

    def living_ids(self) -> List[str]:
        return [p.id for p in self.living()]

    def living_mafia(self) -> List[Player]:
        return [p for p in self.living() if p.role.is_mafia]

    def living_of_role(self, role: Role) -> List[Player]:
        return [p for p in self.living() if p.role == role]

    def name(self, pid: str) -> str:
        return self.by_id(pid).name

    # ---------- counts ----------
    def living_mafia_count(self) -> int:
        return len(self.living_mafia())

    def living_citizen_count(self) -> int:
        return len([p for p in self.living() if not p.role.is_mafia])

    def dead_count_side(self, side: Side) -> int:
        return len([p for p in self.players if not p.alive and p.side == side])

    # ---------- head-mafia succession ----------
    def ensure_head_mafia(self, rng: GameRandom) -> Optional[str]:
        """Make sure head_mafia_id points at a LIVING mafioso; (re)assign if needed.

        Returns the new head id if it changed, else None. Detective-invisibility is
        NOT involved here — only the kill-tiebreaker title (DESIGN.md §2.1).
        """
        living_mafia = self.living_mafia()
        if not living_mafia:
            self.head_mafia_id = None
            return None
        current = self.head_mafia_id
        if current is not None and any(m.id == current for m in living_mafia):
            return None  # still valid
        # promote: prefer the Godfather if (re)assigning at setup; otherwise random living mafia
        gf = [m for m in living_mafia if m.role == Role.GODFATHER]
        if current is None and gf:
            chosen = gf[0]
        else:
            chosen = rng.choice(living_mafia)
        self.head_mafia_id = chosen.id
        return chosen.id


def deal_players(
    config: GameConfig,
    rng: GameRandom,
    controllers: Optional[List[str]] = None,
    names: Optional[List[str]] = None,
    role_assignment: Optional[List[Role]] = None,
) -> List[Player]:
    """Create the seated, role-assigned players.

    role_assignment: if given (len == roster total), used verbatim by seat — handy
    for deterministic tests. Otherwise the role deck is shuffled with the seeded RNG.
    """
    config.validate()
    n = config.roles.total
    if role_assignment is None:
        deck = config.roles.role_deck()
        rng.shuffle(deck)
    else:
        if len(role_assignment) != n:
            raise ValueError("role_assignment length must equal roster total.")
        deck = list(role_assignment)

    names = names or [f"P{i}" for i in range(n)]
    controllers = controllers or ["scripted"] * n
    if len(names) != n or len(controllers) != n:
        raise ValueError("names/controllers length must equal roster total.")

    return [
        Player(id=f"p{i}", name=names[i], seat=i, role=deck[i], controller=controllers[i])
        for i in range(n)
    ]

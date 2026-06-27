"""Game configuration: roster, rules, timing, and agent/cost knobs.

Every tunable lives here so games are reproducible and the rule variants from
DESIGN.md §12 are switchable without touching the engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .enums import Role


@dataclass
class RoleSpec:
    """How many of each role to deal. Defaults = the 10-player classic roster."""
    godfather: int = 1
    mafia: int = 2
    detective: int = 1
    doctor: int = 1
    citizen: int = 5

    def counts(self) -> Dict[Role, int]:
        return {
            Role.GODFATHER: self.godfather,
            Role.MAFIA: self.mafia,
            Role.DETECTIVE: self.detective,
            Role.DOCTOR: self.doctor,
            Role.CITIZEN: self.citizen,
        }

    @property
    def total(self) -> int:
        return sum(self.counts().values())

    @property
    def mafia_count(self) -> int:
        return self.godfather + self.mafia

    @property
    def citizen_count(self) -> int:
        return self.detective + self.doctor + self.citizen

    def role_deck(self) -> list[Role]:
        """A flat list of Role values, one per seat, in canonical order."""
        deck: list[Role] = []
        for role, n in self.counts().items():
            deck.extend([role] * n)
        return deck


# Presets (also exposed in scripts / server).
ROSTER_10 = RoleSpec()  # 3 mafia / 7 citizen
ROSTER_7 = RoleSpec(godfather=1, mafia=1, detective=1, doctor=1, citizen=3)  # 2 mafia / 5 citizen


@dataclass
class GameConfig:
    # --- roster ---
    roles: RoleSpec = field(default_factory=RoleSpec)
    seed: int = 0

    # --- timing budgets (seconds) -> word caps for LLMs / countdowns for humans ---
    turn_seconds: int = 45
    challenge_seconds: int = 25
    defense_seconds: int = 45
    vote_seconds: int = 20
    night_action_seconds: int = 30
    words_per_second: float = 2.5

    # --- rule variants (DESIGN.md §12) ---
    majority_rule: str = "floor_half"        # "floor_half" | "floor_half_plus_one"
    # who starts the day's discussion (DESIGN §2.4):
    #   "offset" -> day 1 random; each later day the previous day's Nth speaker starts
    #   "fixed"  -> always the lowest living seat (deterministic)
    #   "random" -> a random living player each day
    start_rotation: str = "offset"
    start_rotation_offset: int = 2           # 0-based index into prior order -> 2 = the 3rd speaker
    first_action_night: int = 2              # detective/doctor first act this night (Night 1 = mafia only)
    doctor_self_save_limit: int = 2          # max doctor self-saves per game (§2.6); 0 = never
    # "defense_history": on a tie>=M, the defendant with the most prior defense
    #   appearances dies; if still tied, no one dies. "all"/"none" are alternatives.
    final_tie_rule: str = "defense_history"
    win_mafia_ge_citizens: bool = True       # mafia win when living mafia >= living citizens

    # --- role-claim prohibition (DESIGN.md §2.9) ---
    forbid_role_claim: bool = True           # claiming a role is illegal
    role_claim_max_strikes: int = 1          # strikes allowed; the next claim kicks the player
    role_claim_keywords: Optional[List[str]] = None  # None -> built-in EN+FA detector set

    # --- agent / cost knobs (DESIGN.md §11) ---
    model: str = "gemini-2.5-flash-lite"
    temperature_speech: float = 0.7
    temperature_decision: float = 0.2
    reaction_policy: str = "all"             # "all" | "sampled" | "off"
    reaction_sample_k: int = 3
    challenge_policy: str = "gated"          # "gated" | "all" | "off"
    mafia_rounds: int = 2
    context_recent_speeches: int = 14   # cover a full 10-player round so agents can react to it
    json_retries: int = 2
    max_concurrency: int = 4

    # ---- derived helpers ----
    def word_cap(self, seconds: int) -> int:
        return max(1, int(round(seconds * self.words_per_second)))

    def majority(self, living_count: int) -> int:
        """Vote threshold M. 'majority rounded down' => floor(living/2)."""
        m = living_count // 2
        if self.majority_rule == "floor_half_plus_one":
            m += 1
        return m

    def validate(self) -> None:
        r = self.roles
        if r.total < 4:
            raise ValueError("Need at least 4 players.")
        if r.mafia_count < 1:
            raise ValueError("Need at least one mafia.")
        if r.mafia_count >= r.citizen_count:
            raise ValueError(
                f"Mafia ({r.mafia_count}) must be fewer than citizens ({r.citizen_count})."
            )
        for k, v in r.counts().items():
            if v < 0:
                raise ValueError(f"Negative count for {k}.")
        if self.majority_rule not in ("floor_half", "floor_half_plus_one"):
            raise ValueError(f"Bad majority_rule: {self.majority_rule}")
        if self.doctor_self_save_limit < 0:
            raise ValueError("doctor_self_save_limit must be >= 0")
        if self.final_tie_rule not in ("defense_history", "all", "none"):
            raise ValueError(f"Bad final_tie_rule: {self.final_tie_rule}")
        if self.reaction_policy not in ("all", "sampled", "off"):
            raise ValueError(f"Bad reaction_policy: {self.reaction_policy}")
        if self.challenge_policy not in ("gated", "all", "off"):
            raise ValueError(f"Bad challenge_policy: {self.challenge_policy}")
        if self.start_rotation not in ("offset", "fixed", "random"):
            raise ValueError(f"Bad start_rotation: {self.start_rotation}")

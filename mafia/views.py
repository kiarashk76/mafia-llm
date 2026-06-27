"""PlayerView — the visibility-filtered snapshot the engine hands an agent.

A player sees PUBLIC events, their own PRIVATE events, and (if mafia) MAFIA
events. The omniscient God view additionally sees SPECTATOR events. Objective
tables are folded from the filtered events; subjective perception is NOT here
(it lives in each agent's notebook).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .enums import EventType, Visibility
from .events import Event
from .models import GameState, Player
from .tables import ObjectiveTables, build_objective_tables


def visible_to(ev: Event, player: Optional[Player], omniscient: bool) -> bool:
    if omniscient:
        return True
    if ev.visibility == Visibility.PUBLIC:
        return True
    if player is None:
        return False
    if ev.visibility == Visibility.MAFIA:
        return player.role.is_mafia
    if ev.visibility == Visibility.PRIVATE:
        return player.id in ev.audience
    if ev.visibility == Visibility.SPECTATOR:
        return False
    return False


def filter_events(events: List[Event], player: Optional[Player], omniscient: bool) -> List[Event]:
    return [e for e in events if visible_to(e, player, omniscient)]


@dataclass
class PlayerView:
    me: Dict[str, Any]
    day: int
    phase: str
    roster: List[Dict[str, Any]]
    living_ids: List[str]
    tables: ObjectiveTables
    recent_speeches: List[Dict[str, Any]] = field(default_factory=list)
    private: Dict[str, Any] = field(default_factory=dict)
    deductions: List[str] = field(default_factory=list)
    proven: Dict[str, str] = field(default_factory=dict)   # player_id -> 'mafia'|'citizen'
    setup: Dict[str, Any] = field(default_factory=dict)    # public roster composition

    def name_of(self, pid: str) -> str:
        for r in self.roster:
            if r["id"] == pid:
                return r["name"]
        return pid

    def living_roster(self) -> List[Dict[str, Any]]:
        return [r for r in self.roster if r["alive"]]


def proven_sides(vis: List[Event], state: GameState) -> Dict[str, str]:
    """Deterministically prove dead players' sides from the dawn counts (DESIGN §2.8).

    Mafia only kill citizens -> every night victim is a citizen. And the cumulative
    counts reveal the side of the previous day's removal: if mafia_out rose, a
    mafioso was removed; otherwise a citizen. Returns {player_id: 'mafia'|'citizen'}.
    """
    proven: Dict[str, str] = {}
    prev_m = 0
    removed: List[str] = []   # day removals (lynch/kick) awaiting the next dawn
    for e in vis:
        t, p = e.type, e.payload
        if t == EventType.FINAL_RESULT:
            removed += list(p.get("eliminated", []))
        elif t == EventType.PLAYER_KICKED:
            removed.append(p["player"])
        elif t == EventType.DAWN:
            m = p.get("mafia_out", prev_m)
            dm = m - prev_m
            for v in p.get("night_victims", []):
                proven[v] = "citizen"
            if len(removed) == 1:
                proven[removed[0]] = "mafia" if dm >= 1 else "citizen"
            elif removed:
                if dm == 0:
                    for pid in removed:
                        proven[pid] = "citizen"
                elif dm == len(removed):
                    for pid in removed:
                        proven[pid] = "mafia"
            removed = []
            prev_m = m
    return proven


def deduce_sides(vis: List[Event], state: GameState) -> List[str]:
    """Human-readable form of `proven_sides`, fed into agent prompts."""
    out = []
    for pid, side in proven_sides(vis, state).items():
        out.append(f"{state.name(pid)} (out) was {'a CITIZEN' if side == 'citizen' else 'MAFIA'} — proven by the death counts.")
    return out[-10:]


def build_player_view(state: GameState, events: List[Event], player_id: Optional[str],
                      omniscient: bool = False) -> PlayerView:
    player = state.by_id(player_id) if player_id else None
    vis = filter_events(events, player, omniscient)
    tables = build_objective_tables(vis, recent_speeches=state.config.context_recent_speeches)
    proven = proven_sides(vis, state)
    deductions = deduce_sides(vis, state)

    roster = [{"id": p.id, "name": p.name, "seat": p.seat, "alive": p.alive}
              for p in sorted(state.players, key=lambda x: x.seat)]
    rs = state.config.roles
    setup = {"n_players": rs.total, "mafia_total": rs.mafia_count,
             "citizen_total": rs.citizen_count,
             "roles_in_play": {r.value: n for r, n in rs.counts().items() if n}}

    me: Dict[str, Any] = {}
    private: Dict[str, Any] = {}
    if player is not None:
        me = {"id": player.id, "name": player.name, "seat": player.seat,
              "role": player.role.value, "side": player.side.value, "alive": player.alive}
        if player.role.is_mafia:
            mates = [{"id": p.id, "name": p.name, "alive": p.alive, "role": p.role.value}
                     for p in state.players if p.role.is_mafia and p.id != player.id]
            private["mafia_team"] = mates
            private["head_mafia"] = state.head_mafia_id
            private["is_head_mafia"] = (state.head_mafia_id == player.id)
        if player.role.value == "detective":
            private["detective_results"] = [
                {"day": d, "target": tgt, "name": state.name(tgt), "is_mafia_aligned": res}
                for d, (tgt, res) in sorted(state.detective_results.items())
            ]
        if player.role.value == "doctor":
            private["doctor_saves"] = [
                {"day": e["day"], "target": e["target"], "name": state.name(e["target"]),
                 "success": e["success"]} for e in state.doctor_save_log
            ]
            # a successful save means the mafia targeted that player -> they are a citizen
            private["doctor_confirmed_citizens"] = sorted(
                {e["target"] for e in state.doctor_save_log if e["success"]})

    if omniscient:
        # God view: reveal true roles + current head mafia
        me = me or {"id": None, "name": "GOD", "role": "spectator", "side": "spectator"}
        private["true_roles"] = {p.id: p.role.value for p in state.players}
        private["head_mafia"] = state.head_mafia_id
        if state.winner:
            private["winner"] = state.winner.value

    return PlayerView(
        me=me, day=state.day, phase=state.phase.value, roster=roster,
        living_ids=state.living_ids(), tables=tables,
        recent_speeches=tables.speech_log, private=private, deductions=deductions, proven=proven,
        setup=setup,
    )

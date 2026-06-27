"""Objective projections of the event log (DESIGN.md §4.4).

These are FACTS, identical for everyone: reactions, votes, role-claims, deaths,
dawn side-counts, and the windowed raw speech log. There is deliberately no
shared targeting/covering table — that interpretation is subjective and lives in
each agent's own notebook.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple

from .enums import EventType, Visibility
from .events import Event


@dataclass
class ObjectiveTables:
    # reactions[reactor][speaker] = [ups, downs]
    reactions: Dict[str, Dict[str, List[int]]] = field(default_factory=dict)
    # accusation_votes[day][voter] = [target ids]; final_votes likewise
    accusation_votes: Dict[int, Dict[str, List[str]]] = field(default_factory=dict)
    final_votes: Dict[int, Dict[str, List[str]]] = field(default_factory=dict)
    # violations[player] = strike count (illegal role claims, §2.9)
    violations: Dict[str, int] = field(default_factory=dict)
    kicked: List[str] = field(default_factory=list)
    # deaths: (player_id, cause, day) — identities only, NO side
    deaths: List[Tuple[str, str, int]] = field(default_factory=list)
    mafia_out: int = 0
    citizen_out: int = 0
    # speech_log: recent raw speeches (speaker, mode, text, seq)
    speech_log: List[Dict[str, Any]] = field(default_factory=list)

    def reaction_tally(self, speaker: str) -> Tuple[int, int]:
        ups = downs = 0
        for _, by_speaker in self.reactions.items():
            u, d = by_speaker.get(speaker, [0, 0])
            ups += u
            downs += d
        return ups, downs


def build_objective_tables(events: List[Event], recent_speeches: int = 8) -> ObjectiveTables:
    """Fold the (already visibility-filtered) events into objective tables."""
    t = ObjectiveTables()
    speeches: List[Dict[str, Any]] = []
    cur_day = 1
    for e in events:
        p = e.payload
        if e.type == EventType.PHASE_CHANGED:
            cur_day = p.get("day", cur_day)
        elif e.type == EventType.DAWN:
            t.mafia_out = p.get("mafia_out", t.mafia_out)
            t.citizen_out = p.get("citizen_out", t.citizen_out)
        elif e.type in (EventType.SPEECH, EventType.DEFENSE):
            speeches.append({"speaker": p.get("speaker"), "mode": p.get("mode"),
                             "text": p.get("text", ""), "seq": e.seq})
        elif e.type == EventType.ROLE_CLAIM_VIOLATION:
            t.violations[p["player"]] = p.get("strike", t.violations.get(p["player"], 0) + 1)
        elif e.type == EventType.PLAYER_KICKED:
            if p["player"] not in t.kicked:
                t.kicked.append(p["player"])
            t.deaths.append((p["player"], "kicked", cur_day))
        elif e.type == EventType.REACTION:
            by = p["by"]
            spk = p["speaker"]
            slot = t.reactions.setdefault(by, {}).setdefault(spk, [0, 0])
            if p.get("value", 0) > 0:
                slot[0] += 1
            else:
                slot[1] += 1
        elif e.type == EventType.ACCUSATION_VOTE:
            t.accusation_votes.setdefault(cur_day, {})[p["voter"]] = list(p.get("votes", []))
        elif e.type == EventType.FINAL_VOTE:
            t.final_votes.setdefault(cur_day, {})[p["voter"]] = list(p.get("votes", []))
        elif e.type == EventType.FINAL_RESULT:
            for pid in p.get("eliminated", []):
                t.deaths.append((pid, "lynch", cur_day))
        elif e.type == EventType.DAWN:
            for pid in p.get("night_victims", []):
                t.deaths.append((pid, "kill", cur_day))
    # de-dupe deaths preserving order (DAWN handled twice above for counts vs victims)
    seen = set()
    uniq = []
    for d in t.deaths:
        if d[0] not in seen:
            uniq.append(d)
            seen.add(d[0])
    t.deaths = uniq
    t.speech_log = speeches[-recent_speeches:] if recent_speeches > 0 else speeches
    return t


def tally_votes(vote_map: Dict[str, List[str]]) -> Dict[str, int]:
    """voter -> [targets]  =>  target -> count."""
    out: Dict[str, int] = {}
    for _voter, targets in vote_map.items():
        for tgt in targets:
            out[tgt] = out.get(tgt, 0) + 1
    return out

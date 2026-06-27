"""The Notebook — an LLM agent's persistent, compact memory (DESIGN.md §7.1).

Holds the agent's OWN per-day target/cover perception (subjective) + suspicion
reads + plan/story, plus read-only role secrets. Objective per-day votes are
merged in from the PlayerView when building DayRecords for the facts engine.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from ..facts import DayRecord, compute_facts, top_facts


@dataclass
class Read:
    suspicion: int = 50          # 0 (trusted) .. 100 (sure mafia)
    guess: str = "unknown"       # "mafia" | "citizen" | "unknown"
    confidence: int = 30         # 0..100
    note: str = ""               # <= ~15 words

    def to_dict(self) -> dict:
        return {"suspicion": self.suspicion, "guess": self.guess,
                "confidence": self.confidence, "note": self.note}


@dataclass
class DayPerception:
    targets: Dict[str, List[str]] = field(default_factory=dict)  # speaker_id -> accused ids
    covers: Dict[str, List[str]] = field(default_factory=dict)   # speaker_id -> defended ids


@dataclass
class Notebook:
    player_id: str
    role_secret: Dict = field(default_factory=dict)
    perception: Dict[int, DayPerception] = field(default_factory=dict)  # day -> perception
    reads: Dict[str, Read] = field(default_factory=dict)               # other_id -> Read
    public_story: str = ""
    plan: str = ""
    scratch: str = ""

    # ---- updates from an LLM belief_update ----
    def apply_update(self, belief: dict, day: int, resolve: Callable[[str], Optional[str]]) -> None:
        if not isinstance(belief, dict):
            return
        per = belief.get("perception") or {}
        if per:
            dp = self.perception.setdefault(day, DayPerception())
            for kind, store in (("targets", dp.targets), ("covers", dp.covers)):
                table = per.get(kind) or {}
                for speaker, lst in table.items():
                    sid = resolve(speaker)
                    if not sid:
                        continue
                    ids = [resolve(x) for x in (lst or [])]
                    store[sid] = [x for x in ids if x and x != sid]
        for name, r in (belief.get("reads") or {}).items():
            rid = resolve(name)
            if not rid or rid == self.player_id:
                continue
            cur = self.reads.setdefault(rid, Read())
            if isinstance(r, dict):
                cur.suspicion = _clamp(r.get("suspicion", cur.suspicion))
                cur.confidence = _clamp(r.get("confidence", cur.confidence))
                g = r.get("guess", cur.guess)
                cur.guess = g if g in ("mafia", "citizen", "unknown") else cur.guess
                cur.note = str(r.get("note", cur.note))[:120]
        for key in ("plan", "public_story", "scratch"):
            if key in belief and belief[key] is not None:
                setattr(self, key, str(belief[key])[:400])

    def enforce_proven(self, proven: Dict[str, str]) -> None:
        """Overwrite reads for players whose side is deterministically proven."""
        for pid, side in (proven or {}).items():
            if pid == self.player_id:
                continue
            r = self.reads.setdefault(pid, Read())
            r.guess = side
            r.suspicion = 100 if side == "mafia" else 0
            r.confidence = 100
            r.note = "proven by death counts"

    def set_read(self, pid: str, guess: str, suspicion: int, confidence: int, note: str) -> None:
        if pid == self.player_id:
            return
        r = self.reads.setdefault(pid, Read())
        r.guess = guess
        r.suspicion = _clamp(suspicion)
        r.confidence = _clamp(confidence)
        r.note = note

    def clear_citizen(self, pid: str, note: str, suspicion: int = 5, confidence: int = 90) -> None:
        """Mark a player as an (almost) certain citizen — e.g. a successful doctor save."""
        self.set_read(pid, "citizen", suspicion, confidence, note)

    # ---- build the MafiaNote-style record (subjective targets/covers + objective votes) ----
    def records(self, accusation_votes: Dict[int, Dict[str, List[str]]],
                final_votes: Dict[int, Dict[str, List[str]]]) -> List[DayRecord]:
        days = sorted(set(self.perception) | set(accusation_votes) | set(final_votes))
        out: List[DayRecord] = []
        for d in days:
            dp = self.perception.get(d, DayPerception())
            fv = final_votes.get(d, {})
            out.append(DayRecord(
                day=d,
                targets={k: list(v) for k, v in dp.targets.items()},
                covers={k: list(v) for k, v in dp.covers.items()},
                first_votes={k: list(v) for k, v in accusation_votes.get(d, {}).items()},
                second_votes={k: list(v) for k, v in fv.items()},
                has_second_round=bool(fv),
            ))
        return out

    def facts(self, player_ids, names, accusation_votes, final_votes, limit=10, about=None):
        recs = self.records(accusation_votes, final_votes)
        allf = compute_facts(player_ids, recs, names)
        return top_facts(allf, limit=limit, about=about)

    # ---- compact snapshot for the God view (BELIEF_UPDATED) ----
    def snapshot(self, names: Dict[str, str]) -> dict:
        return {
            "reads": {names.get(k, k): v.to_dict() for k, v in self.reads.items()},
            "plan": self.plan,
            "public_story": self.public_story,
            "scratch": self.scratch,
            "perception": {
                str(d): {"targets": {names.get(s, s): [names.get(x, x) for x in lst]
                                     for s, lst in dp.targets.items()},
                         "covers": {names.get(s, s): [names.get(x, x) for x in lst]
                                    for s, lst in dp.covers.items()}}
                for d, dp in self.perception.items()
            },
        }


def _clamp(v, lo=0, hi=100):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return lo

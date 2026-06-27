"""Typed decision requests/responses exchanged between the engine and agents.

The engine never knows whether the responder is a human (UI input) or an LLM.
Payloads are plain dicts so they map 1:1 to the LLM's JSON output and to the
WebSocket protocol. Helper builders document the per-kind shape.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .enums import DecisionKind


@dataclass
class DecisionRequest:
    kind: DecisionKind
    context: Dict[str, Any] = field(default_factory=dict)
    deadline_s: float = 0.0          # human countdown / informational for LLMs

    # convenience accessors
    @property
    def candidates(self) -> List[str]:
        return list(self.context.get("candidates", []))


@dataclass
class DecisionResponse:
    kind: DecisionKind
    data: Dict[str, Any] = field(default_factory=dict)


# ---- request builders (context shapes documented here) ----

def speak_request(mode: str, word_cap: int, deadline_s: float) -> DecisionRequest:
    # mode: "turn" | "challenge" | "defense"
    return DecisionRequest(DecisionKind.SPEAK,
                           {"mode": mode, "word_cap": word_cap}, deadline_s)


def want_challenge_request(speaker_id: str, deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.WANT_CHALLENGE, {"speaker": speaker_id}, deadline_s)


def choose_challenger_request(requesters: List[str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.CHOOSE_CHALLENGER,
                           {"requesters": requesters, "candidates": requesters}, deadline_s)


def react_request(speech_seq: int, speaker_id: str, text: str) -> DecisionRequest:
    return DecisionRequest(DecisionKind.REACT,
                           {"speech_seq": speech_seq, "speaker": speaker_id, "text": text}, 0.0)


def accusation_vote_request(candidates: List[str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.ACCUSATION_VOTE, {"candidates": candidates}, deadline_s)


def final_vote_request(candidates: List[str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.FINAL_VOTE, {"candidates": candidates}, deadline_s)


def mafia_deliberate_request(candidates: List[str], round_i: int,
                             proposals: Dict[str, str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.MAFIA_DELIBERATE,
                           {"candidates": candidates, "round": round_i,
                            "proposals": proposals}, deadline_s)


def head_mafia_decide_request(candidates: List[str], proposals: Dict[str, str],
                              deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.HEAD_MAFIA_DECIDE,
                           {"candidates": candidates, "proposals": proposals}, deadline_s)


def detective_query_request(candidates: List[str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.DETECTIVE_QUERY, {"candidates": candidates}, deadline_s)


def doctor_save_request(candidates: List[str], deadline_s: float) -> DecisionRequest:
    return DecisionRequest(DecisionKind.DOCTOR_SAVE, {"candidates": candidates}, deadline_s)


# ---- response builders ----

def speak_response(text: str, confidence: int = 0,
                   belief_update: Optional[dict] = None) -> DecisionResponse:
    # Note: no role_claim field — claiming a role is illegal (DESIGN §2.9).
    return DecisionResponse(DecisionKind.SPEAK,
                            {"speech": text, "confidence": confidence,
                             "belief_update": belief_update or {}})


def votes_response(kind: DecisionKind, votes: List[str],
                   belief_update: Optional[dict] = None) -> DecisionResponse:
    return DecisionResponse(kind, {"votes": list(votes), "belief_update": belief_update or {}})

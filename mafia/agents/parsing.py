"""Robust JSON parsing for LLM output (DESIGN.md §7.5).

LLMs wrap JSON in prose or fences. `extract_json` pulls the first balanced JSON
object; `required_keys` lists what each decision kind must contain so the agent
can decide whether to ask the model to repair its output.
"""

from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from ..enums import DecisionKind

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)

REQUIRED_KEYS: Dict[DecisionKind, List[str]] = {
    DecisionKind.SPEAK: ["speech"],
    DecisionKind.WANT_CHALLENGE: ["want"],
    DecisionKind.CHOOSE_CHALLENGER: ["choice"],
    DecisionKind.REACT: ["reaction"],
    DecisionKind.ACCUSATION_VOTE: ["votes"],
    DecisionKind.FINAL_VOTE: ["votes"],
    DecisionKind.MAFIA_DELIBERATE: ["proposed_target"],
    DecisionKind.HEAD_MAFIA_DECIDE: ["final_target"],
    DecisionKind.DETECTIVE_QUERY: ["target"],
    DecisionKind.DOCTOR_SAVE: ["target"],
}


def extract_json(text: str) -> Optional[dict]:
    """Return the first JSON object found in `text`, or None."""
    if not text:
        return None
    # straight parse
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except (json.JSONDecodeError, TypeError):
        pass
    # fenced block
    m = _FENCE.search(text)
    if m:
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    # first balanced {...}
    snippet = _first_balanced_object(text)
    if snippet:
        try:
            obj = json.loads(snippet)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def _first_balanced_object(text: str) -> Optional[str]:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def is_valid(kind: DecisionKind, data: Optional[dict]) -> bool:
    if not isinstance(data, dict):
        return False
    return all(k in data for k in REQUIRED_KEYS.get(kind, []))

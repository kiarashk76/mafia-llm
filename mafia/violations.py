"""Detect illegal role-claims in speech (DESIGN.md §2.9).

Players may NOT claim a role ("I'm the detective"). They must argue from facts
and behavior instead. This is a heuristic safety net over the raw speech text:
it catches first-person self-claims (English + basic Persian) while ignoring
denials ("I'm not the doctor") and claims *about other people* ("I think Bob is
the cop"), which are legal. The LLM agents are also instructed never to claim,
so this mostly guards accidents.

`detect_role_claim(text)` -> the claimed role keyword, or None.
The keyword set is configurable via GameConfig.role_claim_keywords.
"""

from __future__ import annotations

import re
from typing import List, Optional

# English role words + a few common Mafia synonyms, plus Persian (مافیا) terms.
DEFAULT_ROLE_WORDS: List[str] = [
    "godfather", "mafia", "mafioso", "detective", "cop", "sheriff", "investigator",
    "doctor", "medic", "healer", "citizen", "townsperson", "villager",
    "پدرخوانده", "مافیا", "کاراگاه", "کارآگاه", "دکتر", "شهروند",
]

_NEG = r"(?:not|never|n't|aint|ain't|نیستم|نیست|نه)"


def _build_patterns(role_words: List[str]) -> List[re.Pattern]:
    roles = "|".join(sorted((re.escape(w) for w in role_words), key=len, reverse=True))
    det = r"(?:a|an|the|your|our|real|secret)\s+"
    pats = [
        # "I am / I'm (the) <role>"  (negation handled separately below)
        rf"\bi\s*(?:am|'m)\s+(?:{det})*(?P<role>{roles})\b",
        # "my role is (the) <role>" / "my role: <role>"
        rf"\bmy\s+role\s*(?:is|:)\s*(?:{det})*(?P<role>{roles})\b",
        # "as (the) <role>, I ..."
        rf"\bas\s+(?:{det})*(?P<role>{roles})\s*,?\s+i\b",
        # "I'm playing (as) (the) <role>"
        rf"\bi\s*(?:am|'m)\s+playing\s+(?:as\s+)?(?:{det})*(?P<role>{roles})\b",
        # Persian: "من <role> هستم" / "من <role>م"
        rf"\bمن\s+(?P<rolefa>{roles})\s*(?:هستم|م)\b",
        rf"\bمن\s+(?P<rolefa2>{roles})\b",
    ]
    return [re.compile(p, re.IGNORECASE | re.UNICODE) for p in pats]


_DEFAULT_PATTERNS = _build_patterns(DEFAULT_ROLE_WORDS)


def detect_role_claim(text: str, role_words: Optional[List[str]] = None) -> Optional[str]:
    if not text:
        return None
    patterns = _DEFAULT_PATTERNS if role_words is None else _build_patterns(role_words)
    for pat in patterns:
        for m in pat.finditer(text):
            role = m.groupdict().get("role") or m.groupdict().get("rolefa") \
                or m.groupdict().get("rolefa2")
            if not role:
                continue
            # ignore denials: a negation token within the ~20 chars before the match
            pre = text[max(0, m.start() - 20):m.start()].lower()
            if re.search(_NEG, pre):
                continue
            return role.lower()
    return None

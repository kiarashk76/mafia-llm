"""LLMAgent — an autonomous player driven by an LLM (DESIGN.md §7).

For each decision it assembles a bounded prompt (objective state + its own
notebook + the top derived FACTS + recent speeches), calls the model, parses
strict JSON (repairing once or twice if needed), updates its notebook, and
returns the action. On unrecoverable output it falls back to a legal default so
the game never stalls.
"""

from __future__ import annotations

import asyncio
import re
from typing import Dict, List, Optional, Tuple

from ..decisions import DecisionRequest, DecisionResponse
from ..enums import DecisionKind
from ..views import PlayerView
from .base import Agent
from .memory import Notebook
from .parsing import extract_json, is_valid
from .prompts import build_system, build_user
from .scripted import ScriptedAgent

def _salvage_speech(raw: str, word_cap: int) -> str:
    """Pull a usable speech out of a non-JSON / malformed model reply so the
    player isn't silenced by a formatting failure."""
    if not raw:
        return ""
    t = raw.strip()
    m = re.search(r'"speech"\s*:\s*"((?:[^"\\]|\\.){1,1200})"', t)  # a speech field in broken JSON
    if m:
        return m.group(1).encode().decode("unicode_escape", "ignore")
    t = re.sub(r"```[a-zA-Z]*", "", t).replace("```", "")            # strip code fences
    t = re.sub(r'^\s*[\{\[].*?[:\]]', "", t, flags=re.DOTALL).strip()  # drop a leading json-ish blob
    t = t.strip().strip("{}[]\"").strip()
    words = t.split()
    return " ".join(words[: max(20, int(word_cap * 1.3))]) if words else ""


_SPEECH_KINDS = {DecisionKind.SPEAK, DecisionKind.MAFIA_DELIBERATE, DecisionKind.CHOOSE_CHALLENGER}
_BIG_OUTPUT = {DecisionKind.SPEAK, DecisionKind.ACCUSATION_VOTE, DecisionKind.FINAL_VOTE,
               DecisionKind.MAFIA_DELIBERATE}


class LLMAgent(Agent):
    def __init__(self, player_id: str, client, config, n_players: int) -> None:
        super().__init__(player_id)
        self.client = client
        self.config = config
        self.n_players = n_players
        self.nb = Notebook(player_id)
        self._system: Optional[str] = None
        self._fallback = ScriptedAgent(player_id)

    async def on_game_start(self, view: PlayerView) -> None:
        self._seed(view)

    def _seed(self, view: PlayerView) -> None:
        if not self.nb.role_secret:
            self.nb.role_secret = {"role": view.me.get("role"), "side": view.me.get("side"),
                                   **{k: v for k, v in view.private.items()}}
        if self._system is None:
            self._system = build_system(view, self.n_players)

    # ---------------- main entry ----------------
    async def decide(self, req: DecisionRequest, view: PlayerView) -> DecisionResponse:
        self._seed(view)
        names = {r["id"]: r["name"] for r in view.roster}
        name_to_id = {r["name"].lower(): r["id"] for r in view.roster}

        def resolve(token: str) -> Optional[str]:
            if token is None:
                return None
            tok = str(token).strip()
            if tok in names:
                return tok
            if tok.lower() == "self":
                return self.player_id
            return name_to_id.get(tok.lower())

        player_ids = [r["id"] for r in view.roster]
        facts = self.nb.facts(player_ids, names,
                              view.tables.accusation_votes, view.tables.final_votes,
                              limit=14)
        # Drop facts about ITSELF (caused self-accusation) and facts that involve
        # only DEAD players (caused agents to keep "lynching" people already out).
        living = set(view.living_ids)
        facts = [f for f in facts
                 if self.player_id not in f.players
                 and any(pid in living for pid in f.players)][:10]

        user = build_user(req.kind, req, view, self.nb, facts)
        # Run the (blocking) LLM call off the event loop so the server keeps
        # streaming and same-phase calls (votes, reactions) run in parallel.
        data, raw = await asyncio.to_thread(self._call_llm, req.kind, user)
        if data is None:
            data = self._fallback._default(req, view)
        else:
            self.nb.apply_update(data.get("belief_update") or {}, view.day, resolve)
        # A speech must NEVER be silent just because the model ignored the JSON
        # format — salvage its prose so the player actually talks.
        if req.kind == DecisionKind.SPEAK and not str(data.get("speech", "")).strip():
            salvaged = _salvage_speech(raw, req.context.get("word_cap", 110))
            if salvaged:
                data["speech"] = salvaged
        # Deterministic truth wins over the model: overwrite reads for any player
        # whose side is PROVEN by the death counts (fixes stale "95% mafia" on a
        # player who died and is now confirmed a citizen).
        self.nb.enforce_proven(view.proven)
        # Doctor's private deduction: anyone whose save BLOCKED the mafia kill was
        # the mafia's target, so they are a citizen — clear them.
        for pid in view.private.get("doctor_confirmed_citizens", []):
            self.nb.clear_citizen(pid, note="I blocked the mafia kill on them -> citizen")
        # Detective acts on its own results: a 'mafia' read is certain; a 'clean'
        # read mostly clears them (but the Godfather reads clean, so not absolute).
        for r in view.private.get("detective_results", []):
            if r["is_mafia_aligned"]:
                self.nb.set_read(r["target"], "mafia", 100, 100, "I investigated them: MAFIA")
            else:
                self.nb.set_read(r["target"], "citizen", 15, 80,
                                 "I investigated them: clean (could be the Godfather)")

        # attach a notebook snapshot (+ derived facts) for the God view (BELIEF_UPDATED)
        snap = self.nb.snapshot(names)
        snap["facts"] = [f.to_text(view.name_of) for f in facts[:6]]
        data["belief_update"] = snap
        return DecisionResponse(req.kind, data)

    # ---------------- LLM call + JSON repair ----------------
    def _call_llm(self, kind: DecisionKind, user: str) -> Tuple[Optional[dict], str]:
        """Returns (valid_data_or_None, last_raw_text). The raw text lets the
        caller salvage a speech if the model never produced valid JSON."""
        temp = self.config.temperature_speech if kind in _SPEECH_KINDS else self.config.temperature_decision
        max_tokens = 1100 if kind in _BIG_OUTPUT else 350
        text = ""
        try:
            from llm import ChatSession  # local import keeps engine import-light
            session = ChatSession(self.client, system=self._system)
            text = session.send(user, temperature=temp, max_tokens=max_tokens)
            data = extract_json(text)
            attempts = 0
            while not is_valid(kind, data) and attempts < self.config.json_retries:
                attempts += 1
                text = session.send(
                    "Your previous message was not a single valid JSON object with the required "
                    "fields. Reply with ONLY the JSON object, nothing else.",
                    temperature=0.0, max_tokens=max_tokens)
                data = extract_json(text)
            return (data if is_valid(kind, data) else None, text)
        except Exception:
            return (None, text)

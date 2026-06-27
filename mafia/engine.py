"""GameEngine — the async state machine (DESIGN.md §5).

The engine owns the only true game state and the event log. For every choice it
calls `ask(player_id, request)`, awaits a typed response from that seat's Agent
(human / LLM / scripted), sanitizes it, and advances. It never inspects agent
internals, so any mix of controllers plays one game.
"""

from __future__ import annotations

import asyncio
from typing import Dict, List, Optional

from . import decisions as D
from .agents.base import Agent
from .agents.scripted import ScriptedAgent
from .config import GameConfig
from .enums import DecisionKind, EventType, Phase, Role, Side, Visibility
from .events import EventLog
from .models import DawnReport, GameState, Player
from .rng import GameRandom
from .tables import tally_votes
from .views import build_player_view
from .violations import detect_role_claim


class GameEngine:
    def __init__(self, config: GameConfig, players: List[Player],
                 agents: Dict[str, Agent], rng: Optional[GameRandom] = None,
                 log: Optional[EventLog] = None) -> None:
        self.config = config
        self.state = GameState(players=players, config=config)
        self.agents = agents
        self.rng = rng or GameRandom(config.seed)
        self.log = log or EventLog()
        self.pacing = None      # optional Pacing (server sets it for pause/step/speed)

    async def _tick(self) -> None:
        if self.pacing is not None:
            await self.pacing.tick()

    # ============================ public API ============================
    async def run(self) -> Optional[Side]:
        self.setup()
        await self._notify_game_start()
        day = 1
        while self.state.winner is None:
            self.state.day = day
            await self.run_day(day)
            if self.state.winner is not None:
                break
            await self.run_night(day)
            if self.state.winner is not None:
                break
            day += 1
            # hard safety stop (should never trigger in a legal game)
            if day > 100:
                break
        return self.state.winner

    # ============================ setup ============================
    def setup(self) -> None:
        self.config.validate()
        self.state.phase = Phase.SETUP
        roster = [{"id": p.id, "name": p.name, "seat": p.seat, "controller": p.controller}
                  for p in sorted(self.state.players, key=lambda x: x.seat)]
        self.log.emit(EventType.GAME_STARTED, Visibility.PUBLIC, "engine",
                      {"roster": roster,
                       "roles_in_play": {r.value: n for r, n in self.config.roles.counts().items()},
                       "n_players": self.config.roles.total})
        for p in self.state.players:
            self.log.emit(EventType.ROLE_ASSIGNED, Visibility.PRIVATE, "engine",
                          {"player": p.id, "role": p.role.value, "side": p.side.value},
                          audience=[p.id])
        self.state.ensure_head_mafia(self.rng)
        if self.state.head_mafia_id:
            self.log.emit(EventType.HEAD_MAFIA_CHANGED, Visibility.MAFIA, "engine",
                          {"new_head": self.state.head_mafia_id})

    async def _notify_game_start(self) -> None:
        for p in self.state.players:
            view = self._view(p.id)
            await self.agents[p.id].on_game_start(view)

    # ============================ day ============================
    async def run_day(self, day: int) -> None:
        self.state.day = day
        self.state.phase = Phase.DAY_DISCUSSION
        self.log.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine",
                      {"phase": self.state.phase.value, "day": day})

        if day >= 2:
            self._announce_dawn(day)
            if self._check_win_dawn():
                return

        order = self._speaking_order_for_day(day)
        self.state.last_speaking_order = order
        self.log.emit(EventType.SPEAKING_ORDER, Visibility.PUBLIC, "engine",
                      {"day": day, "order": order, "starter": order[0] if order else None})
        for sid in order:
            if self.state.winner is not None:
                return
            speaker = self.state.by_id(sid)
            if speaker.alive:
                await self._discussion_turn(speaker)

        if day >= 2:
            defendants = await self._run_accusation_vote(day)
            if defendants:
                await self._run_defense(defendants)
                eliminated = await self._run_final_vote(day, defendants)
                for pid in eliminated:
                    self._kill(pid, cause="lynch")
                # Citizens win the instant the last mafia is lynched (DESIGN §2.7).
                if self.state.living_mafia_count() == 0:
                    self._finish(Side.CITIZEN)

    def _announce_dawn(self, day: int) -> None:
        dr: DawnReport = self.state.pending_dawn
        self.log.emit(EventType.DAWN, Visibility.PUBLIC, "engine", {
            "day": day,
            "night_victims": list(dr.victims),
            "victim_names": [self.state.name(v) for v in dr.victims],
            "saved": dr.saved,
            "mafia_out": self.state.dead_count_side(Side.MAFIA),
            "citizen_out": self.state.dead_count_side(Side.CITIZEN),
        })
        self.state.pending_dawn = DawnReport()

    async def _discussion_turn(self, speaker: Player) -> None:
        requesters = await self._collect_challenge_requests(speaker)
        if requesters:
            req = D.choose_challenger_request(requesters, self.config.challenge_seconds)
            resp = await self.ask(speaker.id, req)
            choice = resp.data.get("choice")
            if choice and choice in requesters:
                self.log.emit(EventType.CHALLENGE_GRANTED, Visibility.PUBLIC, speaker.id,
                              {"speaker": speaker.id, "challenger": choice})
                await self._do_speech(self.state.by_id(choice), mode="challenge")
        await self._do_speech(speaker, mode="turn")

    async def _collect_challenge_requests(self, speaker: Player) -> List[str]:
        # No challenges on Day 1 — reactions only (DESIGN §2.3).
        if self.config.challenge_policy == "off" or self.state.day < 2:
            return []
        others = [p for p in self.state.living() if p.id != speaker.id]
        if self.config.challenge_policy == "gated":
            others = self._gated_challengers(speaker, others)
        if not others:
            return []
        reqs = [D.want_challenge_request(speaker.id, self.config.challenge_seconds) for _ in others]
        responses = await self._gather([self.ask(p.id, r) for p, r in zip(others, reqs)])
        requesters: List[str] = []
        for p, resp in zip(others, responses):
            if resp.data.get("want"):
                requesters.append(p.id)
                self.log.emit(EventType.CHALLENGE_REQUESTED, Visibility.PUBLIC, p.id,
                              {"by": p.id, "against": speaker.id})
        return requesters

    def _gated_challengers(self, speaker: Player, others: List[Player]) -> List[Player]:
        recent = self._recent_public_speeches(self.config.context_recent_speeches)
        spk_name = speaker.name.lower()
        selected: List[Player] = []
        for q in others:
            qname = q.name.lower()
            for e in recent:
                who = e.payload.get("speaker")
                txt = (e.payload.get("text") or "").lower()
                if (who == speaker.id and qname in txt) or (who == q.id and spk_name in txt):
                    selected.append(q)
                    break
        return selected

    async def _do_speech(self, speaker: Player, mode: str) -> None:
        await self._tick()
        budget = {"turn": self.config.turn_seconds,
                  "challenge": self.config.challenge_seconds,
                  "defense": self.config.defense_seconds}[mode]
        word_cap = self.config.word_cap(budget)
        self.log.emit(EventType.TURN_STARTED, Visibility.PUBLIC, "engine",
                      {"speaker": speaker.id, "mode": mode, "budget_s": budget, "word_cap": word_cap})
        resp = await self.ask(speaker.id, D.speak_request(mode, word_cap, budget))
        text = resp.data.get("speech", "")
        etype = EventType.DEFENSE if mode == "defense" else EventType.SPEECH
        ev = self.log.emit(etype, Visibility.PUBLIC, speaker.id, {
            "speaker": speaker.id, "mode": mode,
            "text": text,
            "confidence": resp.data.get("confidence", 0),
        })
        if self._enforce_role_claim(speaker, text):
            return  # speaker was kicked; turn ends, no reactions
        if mode != "defense":
            await self._collect_reactions(ev)

    def _enforce_role_claim(self, speaker: Player, text: str) -> bool:
        """Detect an illegal role claim; apply a strike, kicking on repeat. Returns
        True if the speaker was kicked (DESIGN §2.9)."""
        if not self.config.forbid_role_claim or not text:
            return False
        claimed = detect_role_claim(text, self.config.role_claim_keywords)
        if not claimed:
            return False
        speaker.strikes += 1
        kicked = speaker.strikes > self.config.role_claim_max_strikes
        self.log.emit(EventType.ROLE_CLAIM_VIOLATION, Visibility.PUBLIC, "engine", {
            "player": speaker.id, "claimed_role": claimed,
            "strike": speaker.strikes, "max_strikes": self.config.role_claim_max_strikes,
            "kicked": kicked,
        })
        if kicked:
            self._kill(speaker.id, cause="kicked")
            self.log.emit(EventType.PLAYER_KICKED, Visibility.PUBLIC, "engine",
                          {"player": speaker.id, "reason": "repeated_role_claim"})
            if self.state.living_mafia_count() == 0:
                self._finish(Side.CITIZEN)
        return kicked

    async def _collect_reactions(self, speech_ev) -> None:
        if self.config.reaction_policy == "off":
            return
        speaker_id = speech_ev.payload["speaker"]
        listeners = [p for p in self.state.living() if p.id != speaker_id]
        if self.config.reaction_policy == "sampled":
            listeners = self.rng.sample(listeners, self.config.reaction_sample_k)
        if not listeners:
            return
        req = D.react_request(speech_ev.seq, speaker_id, speech_ev.payload.get("text", ""))
        responses = await self._gather([self.ask(p.id, req) for p in listeners])
        for p, resp in zip(listeners, responses):
            val = resp.data.get("reaction", "none")
            if val in ("up", "down"):
                self.log.emit(EventType.REACTION, Visibility.PUBLIC, p.id, {
                    "by": p.id, "speaker": speaker_id,
                    "toward_speech_seq": speech_ev.seq,
                    "value": 1 if val == "up" else -1,
                })

    # ============================ voting ============================
    async def _run_accusation_vote(self, day: int) -> List[str]:
        self.state.phase = Phase.DAY_ACCUSATION_VOTE
        self.log.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine",
                      {"phase": self.state.phase.value, "day": day})
        await self._tick()
        living = self._living_in_speaking_order()
        candidates = [p.id for p in self.state.living()]
        M = self.config.majority(len(living))
        responses = await self._gather(
            [self.ask(v.id, D.accusation_vote_request(candidates, self.config.vote_seconds)) for v in living]
        )
        votemap: Dict[str, List[str]] = {}
        for v, resp in zip(living, responses):
            votes = self._sanitize_votes(resp.data.get("votes", []), candidates)
            votemap[v.id] = votes
            self.log.emit(EventType.ACCUSATION_VOTE, Visibility.PUBLIC, v.id,
                          {"voter": v.id, "votes": votes})
        tally = tally_votes(votemap)
        defendants = [p.id for p in living if tally.get(p.id, 0) >= M and M > 0]
        self.log.emit(EventType.ACCUSATION_RESULT, Visibility.PUBLIC, "engine",
                      {"to_defense": defendants, "tally": tally, "threshold": M})
        return defendants

    async def _run_defense(self, defendants: List[str]) -> None:
        self.state.phase = Phase.DAY_DEFENSE
        self.log.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine",
                      {"phase": self.state.phase.value, "day": self.state.day,
                       "defendants": defendants})
        for pid in defendants:
            p = self.state.by_id(pid)
            if p.alive:
                await self._do_speech(p, mode="defense")

    async def _run_final_vote(self, day: int, defendants: List[str]) -> List[str]:
        self.state.phase = Phase.DAY_FINAL_VOTE
        self.log.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine",
                      {"phase": self.state.phase.value, "day": day})
        await self._tick()
        voters = self._living_in_speaking_order()
        M = self.config.majority(len(voters))
        responses = await self._gather(
            [self.ask(v.id, D.final_vote_request(defendants, self.config.vote_seconds)) for v in voters]
        )
        votemap: Dict[str, List[str]] = {}
        for v, resp in zip(voters, responses):
            votes = self._sanitize_votes(resp.data.get("votes", []), defendants)
            votemap[v.id] = votes
            self.log.emit(EventType.FINAL_VOTE, Visibility.PUBLIC, v.id,
                          {"voter": v.id, "votes": votes})
        tally = tally_votes(votemap)
        top = max(tally.values()) if tally else 0
        eliminated: List[str] = []
        tie_break = None
        if top >= M and top > 0:
            tops = [p.id for p in self.state.living() if p.id in defendants and tally.get(p.id, 0) == top]
            if len(tops) == 1:
                eliminated = tops
            elif self.config.final_tie_rule == "all":
                eliminated = tops
            elif self.config.final_tie_rule == "none":
                eliminated = []
            else:  # "defense_history": most prior defenses dies; if still tied, no one
                counts = {pid: self._defense_count(pid) for pid in tops}
                mx = max(counts.values())
                leaders = [pid for pid in tops if counts[pid] == mx]
                eliminated = leaders if len(leaders) == 1 else []
                tie_break = {"rule": "defense_history", "defense_counts": counts,
                             "tied": tops, "result": eliminated}
        self.log.emit(EventType.FINAL_RESULT, Visibility.PUBLIC, "engine",
                      {"eliminated": eliminated, "tally": tally, "threshold": M,
                       "tie_break": tie_break})
        return eliminated

    # ============================ night ============================
    async def run_night(self, day: int) -> None:
        self.state.phase = Phase.NIGHT
        self.log.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine",
                      {"phase": self.state.phase.value, "day": day})
        self.log.emit(EventType.NIGHT_FELL, Visibility.PUBLIC, "engine", {"day": day})
        await self._tick()

        kill_target: Optional[str] = None
        if self.state.living_mafia():
            kill_target = await self._mafia_phase(day)

        save_target = await self._doctor_phase(day)
        await self._detective_phase(day)

        if day >= 2:
            victims: List[str] = []
            blocked = bool(kill_target and kill_target == save_target)
            if kill_target and not blocked:
                victims = [kill_target]
            for pid in victims:
                self._kill(pid, cause="kill")
            if save_target is not None:
                # the doctor privately learns whether the save blocked the kill;
                # a successful block means the mafia targeted that player -> citizen.
                self.state.doctor_save_log.append(
                    {"day": day, "target": save_target, "success": blocked})
            self.state.pending_dawn = DawnReport(victims=victims, saved=blocked)

    async def _mafia_phase(self, day: int) -> Optional[str]:
        self.state.ensure_head_mafia(self.rng)
        mafia = self.state.living_mafia()
        candidates = [p.id for p in self.state.living() if not p.role.is_mafia]
        decide_kill = day >= 2
        proposals: Dict[str, str] = {}
        for round_i in range(self.config.mafia_rounds):
            for m in mafia:
                req = D.mafia_deliberate_request(candidates, round_i, dict(proposals),
                                                 self.config.night_action_seconds)
                resp = await self.ask(m.id, req)
                tgt = resp.data.get("proposed_target")
                if tgt in candidates:
                    proposals[m.id] = tgt
                self.log.emit(EventType.MAFIA_CHAT, Visibility.MAFIA, m.id, {
                    "speaker": m.id, "text": resp.data.get("to_team", ""),
                    "proposed_target": tgt if tgt in candidates else None,
                })
        if not decide_kill or not candidates:
            return None

        counts = tally_votes({k: [v] for k, v in proposals.items()})
        target: Optional[str] = None
        decided_by = "consensus"
        if counts:
            top = max(counts.values())
            tops = [t for t, c in counts.items() if c == top]
            if len(tops) == 1:
                target = tops[0]
        if target is None:
            target, decided_by = await self._head_mafia_decide(candidates, proposals)
        self.log.emit(EventType.MAFIA_KILL_CHOICE, Visibility.MAFIA, "engine",
                      {"target": target, "decided_by": decided_by})
        return target

    async def _head_mafia_decide(self, candidates, proposals):
        head_id = self.state.head_mafia_id
        if head_id and any(m.id == head_id for m in self.state.living_mafia()):
            resp = await self.ask(head_id, D.head_mafia_decide_request(
                candidates, proposals, self.config.night_action_seconds))
            target = self._sanitize_target(resp.data.get("final_target"), candidates, None)
            if target:
                return target, f"head:{head_id}"
        # no valid head decision -> most-proposed then seeded RNG
        counts = tally_votes({k: [v] for k, v in proposals.items()})
        if counts:
            top = max(counts.values())
            tops = [t for t, c in counts.items() if c == top]
            return self.rng.choice(tops), "rng"
        return (self.rng.choice(candidates) if candidates else None), "rng"

    async def _detective_phase(self, day: int) -> None:
        dets = self.state.living_of_role(Role.DETECTIVE)
        if not dets or day < self.config.first_action_night:
            return
        det = dets[0]
        candidates = [p.id for p in self.state.living() if p.id != det.id]
        resp = await self.ask(det.id, D.detective_query_request(candidates, self.config.night_action_seconds))
        target = self._sanitize_target(resp.data.get("target"), candidates,
                                       candidates[0] if candidates else None)
        if target is None:
            return
        tp = self.state.by_id(target)
        is_aligned = tp.role.is_mafia and tp.role != Role.GODFATHER
        self.state.detective_results[day] = (target, is_aligned)
        self.log.emit(EventType.DETECTIVE_QUERY, Visibility.PRIVATE, det.id,
                      {"detective": det.id, "target": target}, audience=[det.id])
        self.log.emit(EventType.DETECTIVE_RESULT, Visibility.PRIVATE, det.id,
                      {"detective": det.id, "target": target, "is_mafia_aligned": is_aligned},
                      audience=[det.id])

    async def _doctor_phase(self, day: int) -> Optional[str]:
        docs = self.state.living_of_role(Role.DOCTOR)
        if not docs or day < self.config.first_action_night:
            return None
        doc = docs[0]
        candidates = self._doctor_targets(doc)
        if not candidates:
            return None
        resp = await self.ask(doc.id, D.doctor_save_request(candidates, self.config.night_action_seconds))
        target = self._sanitize_target(resp.data.get("target"), candidates, candidates[0])
        if target:
            self.state.doctor_saves.append(target)
            self.log.emit(EventType.DOCTOR_SAVE, Visibility.PRIVATE, doc.id,
                          {"doctor": doc.id, "target": target}, audience=[doc.id])
        return target

    def _doctor_targets(self, doc: Player) -> List[str]:
        living = [p.id for p in self.state.living()]
        self_saves = sum(1 for s in self.state.doctor_saves if s == doc.id)
        if self_saves >= self.config.doctor_self_save_limit:
            return [pid for pid in living if pid != doc.id]  # self-save quota used up
        return living

    # ============================ death & win ============================
    def _kill(self, pid: str, cause: str) -> None:
        p = self.state.by_id(pid)
        if not p.alive:
            return
        p.alive = False
        p.died_phase = self.state.phase
        p.died_day = self.state.day
        if pid == self.state.head_mafia_id:
            new_head = self.state.ensure_head_mafia(self.rng)
            if new_head:
                self.log.emit(EventType.HEAD_MAFIA_CHANGED, Visibility.MAFIA, "engine",
                              {"new_head": new_head, "reason": "succession"})

    def _check_win_dawn(self) -> bool:
        if self.state.living_mafia_count() == 0:
            self._finish(Side.CITIZEN)
            return True
        if self.config.win_mafia_ge_citizens and \
                self.state.living_mafia_count() >= self.state.living_citizen_count():
            self._finish(Side.MAFIA)
            return True
        return False

    def _finish(self, side: Side) -> None:
        if self.state.winner is not None:
            return
        self.state.winner = side
        self.state.phase = Phase.GAME_OVER
        summary = {
            "winner": side.value,
            "final_roles": {p.id: p.role.value for p in self.state.players},
            "living": self.state.living_ids(),
            "names": {p.id: p.name for p in self.state.players},
        }
        self.log.emit(EventType.GAME_OVER, Visibility.PUBLIC, "engine", summary)

    # ============================ ask + sanitize ============================
    def _view(self, player_id: Optional[str], omniscient: bool = False):
        return build_player_view(self.state, self.log.events, player_id, omniscient)

    async def ask(self, player_id: str, req: D.DecisionRequest) -> D.DecisionResponse:
        view = self._view(player_id)
        agent = self.agents[player_id]
        try:
            resp = await agent.decide(req, view)
            data = self._sanitize(req, resp.data, view)
        except Exception as e:  # never let one bad decision stall the game
            data = ScriptedAgent(player_id)._default(req, view)
            self.log.emit(EventType.DECISION_DEFAULTED, Visibility.SPECTATOR, "engine",
                          {"player": player_id, "kind": req.kind.value, "error": repr(e)})
        self._maybe_emit_belief(player_id, data)
        return D.DecisionResponse(req.kind, data)

    def _maybe_emit_belief(self, player_id: str, data: dict) -> None:
        bu = data.get("belief_update")
        if bu:
            self.log.emit(EventType.BELIEF_UPDATED, Visibility.SPECTATOR, player_id,
                          {"player": player_id, "belief": bu})

    def _sanitize(self, req: D.DecisionRequest, data: dict, view) -> dict:
        data = dict(data or {})
        k = req.kind
        cands = req.candidates
        if k == DecisionKind.SPEAK:
            data["speech"] = str(data.get("speech", "") or "")
            try:
                data["confidence"] = max(0, min(100, int(data.get("confidence", 0) or 0)))
            except (TypeError, ValueError):
                data["confidence"] = 0
        elif k == DecisionKind.WANT_CHALLENGE:
            data["want"] = bool(data.get("want"))
        elif k == DecisionKind.CHOOSE_CHALLENGER:
            data["choice"] = self._sanitize_target(data.get("choice"), cands, None)
        elif k == DecisionKind.REACT:
            data["reaction"] = data.get("reaction") if data.get("reaction") in ("up", "down", "none") else "none"
        elif k in (DecisionKind.ACCUSATION_VOTE, DecisionKind.FINAL_VOTE):
            data["votes"] = self._sanitize_votes(data.get("votes", []), cands)
        elif k == DecisionKind.MAFIA_DELIBERATE:
            data["proposed_target"] = self._sanitize_target(data.get("proposed_target"), cands, None)
        elif k == DecisionKind.HEAD_MAFIA_DECIDE:
            data["final_target"] = self._sanitize_target(data.get("final_target"), cands, None)
        elif k in (DecisionKind.DETECTIVE_QUERY, DecisionKind.DOCTOR_SAVE):
            data["target"] = self._sanitize_target(data.get("target"), cands,
                                                   cands[0] if cands else None)
        return data

    def _sanitize_votes(self, tokens, candidates) -> List[str]:
        out: List[str] = []
        seen = set()
        for tok in (tokens or []):
            p = self.state.resolve(str(tok))
            if p and p.id in candidates and p.id not in seen:
                out.append(p.id)
                seen.add(p.id)
        return out

    def _sanitize_target(self, token, candidates, fallback):
        if token is None:
            return fallback
        p = self.state.resolve(str(token))
        if p and p.id in candidates:
            return p.id
        return fallback

    # ============================ helpers ============================
    def _recent_public_speeches(self, k: int):
        sp = self.log.by_type(EventType.SPEECH, EventType.DEFENSE)
        return sp[-k:] if k > 0 else sp

    def _defense_count(self, pid: str) -> int:
        """How many times this player has appeared in defense (tie-break, §2.5)."""
        return sum(1 for e in self.log.by_type(EventType.DEFENSE)
                   if e.payload.get("speaker") == pid)

    def _speaking_order_for_day(self, day: int) -> List[str]:
        """Rotating start (DESIGN §2.4): day 1 random; later days the previous day's
        Nth speaker starts (skipping the dead), then seat order wraps from there."""
        living = self.state.living()                       # seat-sorted
        if not living:
            return []
        ids = [p.id for p in living]
        mode = self.config.start_rotation
        if mode == "fixed":
            return ids
        if mode == "random" or day <= 1 or not self.state.last_speaking_order:
            starter = self.rng.choice(living).id
        else:  # "offset": previous day's Nth speaker (then next living by seat)
            prev = self.state.last_speaking_order
            off = min(self.config.start_rotation_offset, len(prev) - 1)
            starter = self._next_living_from(prev[off])
        idx = ids.index(starter)
        return ids[idx:] + ids[:idx]

    def _next_living_from(self, pid: str) -> str:
        """First living player at seat >= pid's seat (wrapping)."""
        seat = self.state.by_id(pid).seat
        living = self.state.living()
        for p in living:
            if p.seat >= seat:
                return p.id
        return living[0].id

    def _living_in_speaking_order(self) -> List[Player]:
        """Living players ordered by the current day's speaking order (votes start
        from the first speaker, §2.5); falls back to seat order."""
        order = self.state.last_speaking_order
        if not order:
            return self.state.living()
        ranked = sorted(self.state.living(),
                        key=lambda p: order.index(p.id) if p.id in order else 1_000 + p.seat)
        return ranked

    async def _gather(self, coros):
        sem = asyncio.Semaphore(self.config.max_concurrency)

        async def _run(c):
            async with sem:
                return await c
        return await asyncio.gather(*[_run(c) for c in coros])

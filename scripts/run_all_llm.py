#!/usr/bin/env python3
"""Run a headless all-LLM (or mixed) Mafia game and print a live God-view transcript.

Usage:
    # real model (OpenAI-compatible / Gemini): set env first
    export OPENAI_API_KEY=...           # your key
    export OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
    python scripts/run_all_llm.py --players 10 --model gemini-2.5-flash --seed 1

    # offline smoke (no network) with a built-in mock client:
    python scripts/run_all_llm.py --players 7 --mock --beliefs

Writes the full event log to game_log.jsonl (override with --jsonl).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mafia import GameConfig, GameEngine, GameRandom, RoleSpec, ROSTER_7, ROSTER_10, deal_players  # noqa: E402
from mafia.agents import LLMAgent  # noqa: E402
from mafia.enums import EventType  # noqa: E402


class MockClient:
    """Offline stand-in for llm.LLMClient (valid JSON, no network)."""
    def _send(self, messages, temperature=0.0, max_tokens=None):
        return json.dumps({
            "speech": "I'm watching how people vote — talk is cheap, patterns aren't.",
            "want": False, "choice": None, "reaction": "none",
            "votes": [], "proposed_target": None, "final_target": None, "target": None,
            "confidence": 50,
            "belief_update": {"perception": {"targets": {}, "covers": {}}, "reads": {},
                              "plan": "track contradictions", "public_story": "a careful citizen",
                              "scratch": ""},
        })


def make_client(args):
    if args.mock:
        return MockClient()
    from llm import LLMClient
    return LLMClient(model=args.model, max_retries=4, timeout=90)


class Renderer:
    """Prints a readable God-view transcript as events stream."""
    def __init__(self, show_beliefs: bool):
        self.names = {}
        self.roles = {}
        self.show_beliefs = show_beliefs

    def nm(self, pid):
        return self.names.get(pid, pid)

    def __call__(self, ev):
        p = ev.payload
        t = ev.type
        if t == EventType.GAME_STARTED:
            for r in p["roster"]:
                self.names[r["id"]] = r["name"]
            print(f"\n=== GAME START: {p['n_players']} players — {p['roles_in_play']} ===")
        elif t == EventType.ROLE_ASSIGNED:
            self.roles[p["player"]] = p["role"]
            if len(self.roles) == len(self.names):
                print("Secret roles: " + ", ".join(
                    f"{self.nm(i)}={self.roles[i]}" for i in sorted(self.roles)))
        elif t == EventType.PHASE_CHANGED:
            ph = p["phase"]
            if ph == "day_discussion":
                print(f"\n———————————— DAY {p['day']} ————————————")
            elif ph == "night":
                print(f"\n············ NIGHT {p['day']} ············")
        elif t == EventType.SPEAKING_ORDER:
            print("Order: " + " → ".join(self.nm(i) for i in p["order"]))
        elif t == EventType.DAWN:
            if p["night_victims"]:
                print(f"☀ Dawn: {', '.join(self.nm(v) for v in p['night_victims'])} died in the night.")
            elif p["saved"]:
                print("☀ Dawn: the night was quiet — the doctor saved the target.")
            else:
                print("☀ Dawn: nobody died in the night.")
            print(f"  Eliminated so far → mafia: {p['mafia_out']}, citizens: {p['citizen_out']} (who is who: hidden)")
        elif t == EventType.SPEECH:
            print(f"  {self.nm(p['speaker'])} ({p['mode']}): {p['text']}")
        elif t == EventType.DEFENSE:
            print(f"  🛡 {self.nm(p['speaker'])} (defense): {p['text']}")
        elif t == EventType.CHALLENGE_GRANTED:
            print(f"  ⚔ challenge: {self.nm(p['challenger'])} → {self.nm(p['speaker'])}")
        elif t == EventType.ACCUSATION_RESULT:
            who = ", ".join(self.nm(i) for i in p["to_defense"]) or "nobody"
            print(f"  ▶ Accusation vote (need {p['threshold']}): to defense → {who}")
        elif t == EventType.FINAL_RESULT:
            who = ", ".join(self.nm(i) for i in p["eliminated"]) or "nobody"
            print(f"  ▶ Final vote (need {p['threshold']}): eliminated → {who}")
        elif t == EventType.MAFIA_CHAT:
            tgt = f" (proposes {self.nm(p['proposed_target'])})" if p.get("proposed_target") else ""
            print(f"  🔪(mafia) {self.nm(p['speaker'])}: {p['text']}{tgt}")
        elif t == EventType.MAFIA_KILL_CHOICE:
            print(f"  🔪 mafia choose to kill {self.nm(p['target'])} [{p['decided_by']}]")
        elif t == EventType.HEAD_MAFIA_CHANGED:
            print(f"  👑 head mafia is now {self.nm(p['new_head'])}")
        elif t == EventType.DETECTIVE_RESULT:
            print(f"  🔎 detective learns: {self.nm(p['target'])} = "
                  f"{'MAFIA-aligned' if p['is_mafia_aligned'] else 'clean'}")
        elif t == EventType.DOCTOR_SAVE:
            print(f"  ⛑ doctor protects {self.nm(p['target'])}")
        elif t == EventType.ROLE_CLAIM_VIOLATION:
            tag = "KICKED" if p["kicked"] else f"strike {p['strike']}"
            print(f"  ⚠ {self.nm(p['player'])} claimed a role ({p['claimed_role']}) — {tag}")
        elif t == EventType.PLAYER_KICKED:
            print(f"  ⛔ {self.nm(p['player'])} kicked ({p['reason']})")
        elif t == EventType.BELIEF_UPDATED and self.show_beliefs:
            b = p["belief"]
            if b.get("plan"):
                print(f"      · {self.nm(p['player'])} plan: {b['plan']}")
        elif t == EventType.GAME_OVER:
            print(f"\n🏆 WINNER: {p['winner'].upper()}")
            print("Reveal: " + ", ".join(
                f"{p['names'][i]}={p['final_roles'][i]}" for i in sorted(p["final_roles"])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--players", type=int, choices=[7, 10], default=10)
    ap.add_argument("--model", default=os.environ.get("MODEL", "gemini-2.5-flash-lite"))
    ap.add_argument("--seed", type=int, default=10)
    ap.add_argument("--mock", action="store_true", help="offline: no network")
    ap.add_argument("--beliefs", action="store_true", help="print each agent's live plan")
    ap.add_argument("--reactions", choices=["off", "sampled", "all"], default="all")
    ap.add_argument("--jsonl", default="game_log.jsonl")
    args = ap.parse_args()

    roles = ROSTER_10 if args.players == 10 else ROSTER_7
    cfg = GameConfig(roles=roles, seed=args.seed, model=args.model,
                     reaction_policy=args.reactions, max_concurrency=4)
    rng = GameRandom(cfg.seed)
    players = deal_players(cfg, rng, controllers=["llm"] * roles.total)
    client = make_client(args)
    agents = {p.id: LLMAgent(p.id, client, cfg, n_players=roles.total) for p in players}

    eng = GameEngine(cfg, players, agents, rng=rng)
    eng.log.subscribe(Renderer(show_beliefs=args.beliefs))

    winner = asyncio.run(eng.run())
    Path(args.jsonl).write_text(eng.log.to_jsonl(), encoding="utf-8")
    print(f"\nDone. Winner: {winner.value if winner else 'none'}. Full log → {args.jsonl}")


if __name__ == "__main__":
    main()

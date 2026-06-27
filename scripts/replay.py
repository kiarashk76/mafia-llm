#!/usr/bin/env python3
"""Replay a saved event log (JSONL) as a readable God-view transcript.

    python scripts/replay.py game_log.jsonl
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description="Replay a saved Mafia event log (JSONL).")
    ap.add_argument("path")
    ap.add_argument("--beliefs", action="store_true", help="show each agent's thoughts (plan)")
    ap.add_argument("--reactions", action="store_true", help="show 👍/👎 reactions")
    args = ap.parse_args()
    path = Path(args.path)
    names = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        ev = json.loads(raw)
        p, t = ev.get("payload", {}), ev.get("type")
        nm = lambda i: names.get(i, i)  # noqa: E731
        if t == "game_started":
            for r in p["roster"]:
                names[r["id"]] = r["name"]
            print(f"\n=== {p.get('n_players')} players — {p.get('roles_in_play')} ===")
        elif t == "phase_changed" and p["phase"] == "day_discussion":
            print(f"\n———— DAY {p['day']} ————")
        elif t == "phase_changed" and p["phase"] == "night":
            print(f"\n···· NIGHT {p['day']} ····")
        elif t == "dawn":
            v = ", ".join(nm(x) for x in p["night_victims"]) or ("(saved)" if p["saved"] else "nobody")
            print(f"☀ Dawn: {v} | out → mafia {p['mafia_out']}, citizens {p['citizen_out']}")
        elif t == "speech":
            print(f"  {nm(p['speaker'])} ({p['mode']}): {p['text']}")
        elif t == "defense":
            print(f"  🛡 {nm(p['speaker'])}: {p['text']}")
        elif t == "challenge_granted":
            print(f"  ⚔ {nm(p['challenger'])} → {nm(p['speaker'])}")
        elif t == "accusation_result":
            print(f"  ▶ to defense: {', '.join(nm(x) for x in p['to_defense']) or 'nobody'}")
        elif t == "final_result":
            print(f"  ▶ eliminated: {', '.join(nm(x) for x in p['eliminated']) or 'nobody'}")
        elif t == "mafia_kill_choice":
            print(f"  🔪 kill {nm(p['target'])} [{p['decided_by']}]")
        elif t == "detective_result":
            print(f"  🔎 {nm(p['target'])} = {'MAFIA' if p['is_mafia_aligned'] else 'clean'}")
        elif t == "doctor_save":
            print(f"  ⛑ protect {nm(p['target'])}")
        elif t == "reaction" and args.reactions:
            print(f"     {'👍' if p['value'] > 0 else '👎'} {nm(p['by'])} → {nm(p['speaker'])}")
        elif t == "belief_updated" and args.beliefs:
            b = p.get("belief", {})
            if b.get("plan"):
                print(f"     · {nm(p['player'])} thinks: {b['plan']}")
        elif t == "role_claim_violation":
            print(f"  ⚠ {nm(p['player'])} role-claim ({p['claimed_role']}) {'KICKED' if p['kicked'] else 'strike ' + str(p['strike'])}")
        elif t == "game_over":
            print(f"\n🏆 WINNER: {p['winner'].upper()}")
            print("Reveal: " + ", ".join(f"{p['names'][i]}={p['final_roles'][i]}" for i in sorted(p['final_roles'])))


if __name__ == "__main__":
    main()

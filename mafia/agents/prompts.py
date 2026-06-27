"""Prompt construction for LLM agents (DESIGN.md §8).

`build_system` is built once per agent (rules + role + the no-role-claim law +
output contract). `build_user` assembles the compact, bounded context for one
decision: objective state + the agent's notebook + the top derived facts +
recent speeches + the exact JSON schema for this decision kind.
"""

from __future__ import annotations

from typing import Dict, List

from ..decisions import DecisionRequest
from ..enums import DecisionKind
from ..facts import DetectedFact
from ..views import PlayerView
from .memory import Notebook

GAME_RULES = """COMPLETE RULES OF THIS GAME (Persian/Iranian Mafia). Read carefully — play to win for YOUR side.

SIDES & GOAL
- Two sides: MAFIA (small, secret) and CITIZENS (the majority). You win only if YOUR side wins.
- CITIZENS WIN the instant the last mafia is eliminated. MAFIA WIN at dawn the moment living mafia >= living citizens.
- Consequence: if the town never lynches anyone, the mafia kill one citizen every night and win by attrition. Citizens MUST eliminate mafia by daytime vote — passivity is a loss.

ROLES
- Godfather (mafia): reads INNOCENT to the Detective; starts as the "head mafia" (final say on the night kill).
- Simple Mafia: kills with the team at night; reads GUILTY to the Detective. If promoted to head mafia, gets the final say on the kill but still reads guilty.
- Detective (citizen): each night secretly learns if one player is mafia-aligned (the Godfather fools it as innocent).
- Doctor (citizen): each night secretly makes one player immune to that night's kill; may protect itself at most twice all game.
- Basic Citizen: no power — only logic and persuasion.
- Head-mafia succession: if the head mafia dies, a random living mafioso becomes head. Detective-invisibility never transfers (only the original Godfather reads innocent).

TIMELINE
- Day 1: introductions only — players speak in turn; 👍/👎 reactions allowed; NO challenges, NO voting.
- Night 1: the mafia meet each other for the first time and plan; NO kill.
- Day 2 onward: full days and nights alternate (Day, then Night).

A DAY
- Players speak in order. The first speaker rotates each day (day 1 random; afterwards the previous day's 3rd speaker starts), then it goes around the table.
- On a player's turn (Day 2+), before they speak they may grant ONE other player a short "challenge" to speak first and rebut them.
- Anyone may 👍/👎 react during any talk, multiple times — EXCEPT during defense speeches (no reactions then).
- VOTING (Day 2+): First an ACCUSATION vote — everyone may vote for several suspects. Anyone who reaches a MAJORITY (rounded down = floor(living/2)) goes to DEFENSE. Multiple players can be sent to defense.
- DEFENSE: each accused speaks once to defend themselves (no challenges, no reactions).
- FINAL vote: everyone (including the accused) votes only among the defendants. The most-voted, IF they reach the majority, is eliminated. Tie at the top: whoever has been in MORE past defenses is eliminated; if still tied, nobody dies.

A NIGHT
- The mafia secretly agree on ONE citizen to kill (the head mafia decides if they disagree). The Detective secretly checks one player. The Doctor secretly protects one player. If the kill target was protected, nobody dies.

WHAT IS ANNOUNCED (hidden information)
- Roles are NEVER revealed, even on death. At each dawn the game announces only CUMULATIVE counts: how many eliminated players were mafia-side and how many were citizen-side (including last night's kill). It never says who was which.
- A daytime lynch's side first shows up in the NEXT dawn's counts (a one-day delay).
- PROVABLE FACTS: the mafia only ever kill citizens, so anyone who dies at NIGHT is certainly a citizen. And if mafia-out rose since the previous dawn, the last day's lynch removed a MAFIA; otherwise it removed a citizen.

THE LAW: NO ROLE CLAIMS
- You may NEVER state or imply your role ("I'm the detective", "as the doctor…"). First offense = a public strike; second = you are KICKED OUT of the game. Win by reasoning and persuasion, never by claiming a role. (You may still argue you are trustworthy, or that someone else is suspicious — just never name your role.)
"""

ROLE_ABILITY = {
    "godfather": "You are the Godfather: you read as INNOCENT to the Detective, and you start as the head mafia (final word on the night kill).",
    "mafia": "You are a Simple Mafia: no special power, but you kill together at night. If you become head mafia you get the final word on the kill, but you still read GUILTY to the Detective.",
    "detective": "You are the Detective: each night you secretly learn if one player is mafia-aligned (the Godfather fools you and reads innocent). WHO TO CHECK: pick a LIVING player you're unsure about and haven't checked yet — ideally an influential or borderline-suspicious one whose result changes your plan; never waste a check on yourself, on someone already proven (night-dead = citizen), or on someone you've checked before. USING RESULTS: a 'mafia' result is certain — push hard (without revealing how you know) to get them lynched; a 'clean' result mostly clears them, but remember it could be the Godfather. You cannot announce your role, so steer the town toward your findings with arguments, not by claiming to be the detective.",
    "doctor": "You are the Doctor: each night you secretly grant one player immunity from the kill (you may save yourself at most twice all game). Protect players you believe are valuable CITIZENS and likely mafia targets (vocal/influential townsfolk) — never waste a save on someone you suspect is mafia. If your save BLOCKS a kill, the mafia targeted that player, which means they are almost certainly a citizen (mafia don't kill their own) — treat them as cleared and quietly steer the town to trust them.",
    "citizen": "You are a Basic Citizen: no special power. Your weapon is logic and persuasion.",
}

SCHEMA: Dict[DecisionKind, str] = {
    DecisionKind.SPEAK:
        '{"belief_update": {"perception": {"targets": {"<speaker>": ["<accused>"]}, '
        '"covers": {"<speaker>": ["<defended>"]}}, "reads": {"<name>": {"suspicion":0-100,'
        '"guess":"mafia|citizen|unknown","confidence":0-100,"note":"<=15 words"}}, '
        '"plan":"...","public_story":"...","scratch":"..."}, "speech":"<= {cap} words", "confidence":0-100}',
    DecisionKind.WANT_CHALLENGE: '{"want": true|false, "reason":"..."}',
    DecisionKind.CHOOSE_CHALLENGER: '{"choice": "<name or null>", "reason":"..."}',
    DecisionKind.REACT: '{"reaction": "up|down|none", "belief_update": {"reads": {"<name>": {...}}}}',
    DecisionKind.ACCUSATION_VOTE: '{"belief_update": {...}, "votes": ["<name>", ...], "rationale":"..."}',
    DecisionKind.FINAL_VOTE: '{"belief_update": {...}, "votes": ["<name>", ...], "rationale":"..."}',
    DecisionKind.MAFIA_DELIBERATE: '{"to_team":"<short message to your mafia>", "proposed_target":"<name>"}',
    DecisionKind.HEAD_MAFIA_DECIDE: '{"final_target":"<name>", "reason":"..."}',
    DecisionKind.DETECTIVE_QUERY: '{"target":"<name>", "reasoning":"..."}',
    DecisionKind.DOCTOR_SAVE: '{"target":"<name or self>", "reasoning":"..."}',
}

ASK: Dict[DecisionKind, str] = {
    DecisionKind.WANT_CHALLENGE: "Do you want to challenge {speaker} (speak first to rebut them)? Say yes if they attacked you or someone you trust, said something you disagree with, or you want to pin them down — open debate is how the town exposes mafia, so don't stay quiet when you disagree.",
    DecisionKind.CHOOSE_CHALLENGER: "These players asked to challenge you: {requesters}. Pick at most ONE to let speak before you (or null).",
    DecisionKind.REACT: "{speaker} just said: \"{text}\". Optionally react up/down (or none). React only if you actually agree/disagree.",
    DecisionKind.ACCUSATION_VOTE: "ACCUSATION VOTE. Vote for the living player(s) you most suspect. A player needs a MAJORITY of votes to go to defense, so CONVERGE on your strongest suspect rather than splitting — if the town scatters its votes, nobody is lynched and the mafia win by attrition. Only abstain if you genuinely have no read.",
    DecisionKind.FINAL_VOTE: "FINAL VOTE among the defendants only: {candidates}. Vote to eliminate the one you most suspect. If the town splits, no one dies and the mafia gain a free night — back the strongest case decisively.",
    DecisionKind.MAFIA_DELIBERATE: "MAFIA NIGHT CHAT (secret). Discuss with your team and propose ONE citizen to kill from: {candidates}.",
    DecisionKind.HEAD_MAFIA_DECIDE: "You are the HEAD MAFIA and the team disagreed. Make the final call on who to kill from: {candidates}. Proposals so far: {proposals}.",
    DecisionKind.DETECTIVE_QUERY: "NIGHT: secretly investigate one player from: {candidates}. Choose someone you're UNSURE about and haven't checked — an influential or borderline-suspicious player whose result would change your reads. Don't re-check known/proven players.",
    DecisionKind.DOCTOR_SAVE: "NIGHT: secretly protect one player from tonight's kill, from: {candidates}. Pick a likely mafia TARGET you believe is a citizen (an active, trusted townsperson) — not someone you suspect is mafia. If it blocks the kill you'll learn that player was the mafia's target (so a citizen).",
}


def _composition_line(view: PlayerView) -> str:
    s = view.setup or {}
    comp = ", ".join(f"{n}× {r}" for r, n in (s.get("roles_in_play") or {}).items())
    return (f"TABLE COMPOSITION (known to everyone from the start): {s.get('n_players', '?')} players "
            f"= {s.get('mafia_total', '?')} mafia vs {s.get('citizen_total', '?')} citizens ({comp}). "
            "There are exactly this many mafia to find. Subtract the dawn 'mafia out' count from the mafia "
            "total to know how many mafia are STILL ALIVE among the living — track this every day.")


def build_system(view: PlayerView, n_players: int) -> str:
    me = view.me
    role = me.get("role", "citizen")
    lines = [
        f"You are {me['name']} (seat {me['seat']}) in a {n_players}-player game of Mafia.",
        f"IDENTITY — READ TWICE: YOU ARE {me['name']}. Everywhere you see \"{me['name']}\" — in the roster, the "
        f"transcript (lines like \"{me['name']} (turn): …\" are things YOU said), the facts, and the votes — that is "
        f"YOU. Always speak in the first person (\"I think…\"). NEVER suspect, accuse, analyze, challenge, or vote for "
        f"yourself, and never refer to {me['name']} in the third person.",
        GAME_RULES,
        _composition_line(view),
        f"YOUR SECRET ROLE: {role.upper()} on the {me['side'].upper()} side. {ROLE_ABILITY.get(role, '')}",
    ]
    priv = view.private
    if priv.get("mafia_team") is not None:
        mates = ", ".join(f"{m['name']}" for m in priv["mafia_team"]) or "(none yet)"
        head = view.name_of(priv.get("head_mafia")) if priv.get("head_mafia") else "?"
        lines.append(f"Your MAFIA teammates: {mates}. Current head mafia: {head}. Coordinate secretly at night; blend in by day.")
    lines += [
        "",
        "ABSOLUTE RULE — NO ROLE CLAIMS: you may NEVER state or imply your role (e.g. 'I am the detective', 'trust me I'm the doctor'). It is ILLEGAL: first offense is a strike, the second gets you KICKED OUT. Persuade with logic and evidence, never by claiming a role.",
        "HOW TO PLAY: You get objective info (votes, reactions, cumulative death counts) and a list of derived FACTS (patterns in who accuses/defends/votes). Reason from them — contradictions, one-sided attacks, bandwagons, hidden pairs — then persuade or, if mafia, bluff and misdirect.",
        "KEY DEDUCTIONS: the mafia only kill citizens, so anyone who dies at NIGHT is certainly a citizen. The dawn announces cumulative mafia-out/citizen-out counts; if mafia-out rose since the last dawn, the previous day's lynch removed a MAFIA — otherwise it removed a citizen. The CERTAIN DEDUCTIONS list does this math for you; treat it as proven and update accordingly. Citizens: use it to find who pushed a confirmed-mafia (allies) or defended one (suspects). Mafia: expect others to know this too.",
        "You keep your OWN per-day tables of who you think each speaker TARGETED (accused) and COVERED (defended). Update them honestly from what people actually said — your reads may differ from others', that's fine.",
    ]
    lines.append("LIVING PLAYERS ONLY: every turn you get the current living roster and an OUT list. Dead/out players are GONE — never suspect, accuse, challenge, or name them as a lynch target, even though their past words still appear in the transcript. Suspicion and votes apply only to the living.")
    lines.append("TRACK EVERYONE LIVING: consider every living player, not only the loud ones. Silence, fence-sitting, and never accusing anyone are signals too; mafia often lie low, so don't let a quiet living player fade from your suspicion.")
    if me["side"] == "citizen":
        lines.append("AS A CITIZEN: you ONLY win by lynching every mafia, and a lynch needs a table MAJORITY. If the town splits its votes nobody dies and the mafia kill you one by one each night — so be decisive: each day rally with others behind the SINGLE most-suspicious living player and actually cast that vote. Name a concrete suspect in your speeches; vague suspicion loses the game.")
    else:
        lines.append("AS MAFIA: a divided town can never reach a majority to lynch, which is how you win. Keep suspicion scattered across citizens, never let one citizen become an obvious consensus mafia, vote each day so you look engaged, and quietly steer lynches onto citizens — without three of you piling on the same person in an obvious bloc.")
    lines.append("OUTPUT: reply with exactly ONE JSON object, no text outside it. Keep any speech within its word cap.")
    return "\n".join(lines)


def _table_heat(view: PlayerView) -> str:
    me = view.me.get("id")
    counts = {}
    for _day, vm in view.tables.accusation_votes.items():
        for _voter, tgts in vm.items():
            for t in tgts:
                counts[t] = counts.get(t, 0) + 1
    living = set(view.living_ids)
    ranked = sorted(((c, pid) for pid, c in counts.items()
                     if pid in living and pid != me and c > 0), reverse=True)
    return ", ".join(f"{view.name_of(pid)} ({c})" for c, pid in ranked[:3])


def _my_top_suspects(view: PlayerView, nb: Notebook) -> str:
    living = set(view.living_ids)
    me = view.me.get("id")
    items = sorted(((r.suspicion, pid) for pid, r in nb.reads.items()
                    if pid in living and pid != me and r.suspicion > 55), reverse=True)
    return ", ".join(view.name_of(pid) for _s, pid in items[:3])


def _render_reads(view: PlayerView, nb: Notebook) -> str:
    living = set(view.living_ids)
    rows = []
    for pid, r in sorted(nb.reads.items(), key=lambda kv: -kv[1].suspicion):
        if pid not in living or pid == view.me.get("id"):
            continue  # dead players are out — don't reason about voting them
        rows.append(f"  {view.name_of(pid)}: suspicion {r.suspicion}, guess {r.guess} (conf {r.confidence}) — {r.note}")
    return "\n".join(rows) if rows else "  (no reads on living players yet)"


def _render_facts(facts: List[DetectedFact], name_of) -> str:
    if not facts:
        return "  (no facts yet)"
    return "\n".join("  - " + f.to_text(name_of) for f in facts)


def _render_speeches(view: PlayerView) -> str:
    if not view.recent_speeches:
        return "  (none yet)"
    me = view.me.get("id")
    living = set(view.living_ids)
    rows = []
    for s in view.recent_speeches:
        spk = s.get("speaker", "?")
        if spk == me:
            nm = "YOU (" + view.name_of(spk) + ")"
        else:
            nm = view.name_of(spk) + ("" if spk in living else " [now OUT]")
        rows.append(f"  {nm} ({s.get('mode')}): {s.get('text','')}")
    return "\n".join(rows)


def _render_votes(view: PlayerView) -> str:
    day = view.day
    av = view.tables.accusation_votes.get(day, {})
    fv = view.tables.final_votes.get(day, {})
    parts = []
    if av:
        parts.append("  accusation: " + "; ".join(
            f"{view.name_of(v)}->{[view.name_of(t) for t in ts]}" for v, ts in av.items() if ts))
    if fv:
        parts.append("  final: " + "; ".join(
            f"{view.name_of(v)}->{[view.name_of(t) for t in ts]}" for v, ts in fv.items() if ts))
    return "\n".join(parts) if parts else "  (no votes yet today)"


def build_user(kind: DecisionKind, req: DecisionRequest, view: PlayerView,
               nb: Notebook, facts: List[DetectedFact]) -> str:
    me_id = view.me.get("id")
    living = ", ".join(
        (f"{r['name']} (YOU, s{r['seat']})" if r["id"] == me_id else f"{r['name']}(s{r['seat']})")
        for r in view.living_roster())
    t = view.tables
    mafia_live = (view.setup.get("mafia_total", 0) or 0) - t.mafia_out
    cit_live = (view.setup.get("citizen_total", 0) or 0) - t.citizen_out
    dead = [r for r in view.roster if not r["alive"]]
    out_line = "OUT of the game — DO NOT suspect, accuse, challenge, or vote these (they are gone): " + (
        ", ".join(f"{r['name']} ({view.proven.get(r['id'], 'side not yet announced')})" for r in dead)
    ) if dead else "OUT of the game: nobody yet."
    ctx = [
        f"DAY {view.day} — phase: {view.phase}",
        f"Living ({len(view.living_roster())}) — the ONLY players you may suspect/vote: {living}",
        out_line,
        f"Eliminated so far (cumulative, sides hidden): mafia_out={t.mafia_out}, citizen_out={t.citizen_out}",
        f"=> per the announced counts, about {mafia_live} mafia and {cit_live} citizens are STILL ALIVE.",
        "Votes so far today:",
        _render_votes(view),
        "Recent speeches:",
        _render_speeches(view),
        "YOUR NOTEBOOK — reads:",
        _render_reads(view, nb),
        f"  plan: {nb.plan or '(none)'}",
        f"  public story: {nb.public_story or '(none)'}",
        "DERIVED FACTS (hints, not proof):",
        _render_facts(facts, view.name_of),
    ]
    if view.deductions:
        ctx.append("CERTAIN DEDUCTIONS from the death counts (these are PROVEN):")
        ctx.append("\n".join("  - " + d for d in view.deductions))
    # private night knowledge
    if view.private.get("detective_results"):
        ctx.append("Your secret detective results: " + "; ".join(
            f"{r['name']}={'MAFIA' if r['is_mafia_aligned'] else 'clean'}"
            for r in view.private["detective_results"]))
    if view.private.get("doctor_saves"):
        ctx.append("Your secret save history: " + "; ".join(
            f"{r['name']} ({'BLOCKED a kill -> they are a CITIZEN' if r['success'] else 'no kill that night'})"
            for r in view.private["doctor_saves"]))
    cap = req.context.get("word_cap", 110)
    ask = ASK.get(kind, "")
    ask = ask.format(
        speaker=view.name_of(req.context.get("speaker", "")),
        requesters=[view.name_of(x) for x in req.context.get("requesters", [])],
        candidates=[view.name_of(x) for x in req.candidates],
        proposals={view.name_of(k): view.name_of(v) for k, v in req.context.get("proposals", {}).items()},
        text=req.context.get("text", ""),
    )
    schema = SCHEMA[kind].replace("{cap}", str(cap))
    tail = [
        "",
        f"NOW: {ask}" if ask else "NOW: take your turn.",
    ]
    if kind in (DecisionKind.ACCUSATION_VOTE, DecisionKind.FINAL_VOTE):
        mine = _my_top_suspects(view, nb)
        heat = _table_heat(view)
        if mine:
            tail.append(f"Your strongest living suspects right now: {mine}.")
        if heat:
            tail.append(f"The table has accused most (a natural point to converge to reach a majority): {heat}.")
    if kind == DecisionKind.SPEAK:
        mode = req.context.get("mode", "turn")
        mine = _my_top_suspects(view, nb)
        focus = (f" Your prime suspect right now is {mine.split(', ')[0]} — build or update the case against them."
                 if mine else "")
        mafia_total = view.setup.get("mafia_total", "?")
        tail = [
            "",
            f"NOW: it is your {mode} (<= {cap} words). This is how you STEER the town — vague, neutral talk is worthless and quietly helps the mafia.",
            "Make a SPECIFIC argument about a SPECIFIC living player. Build a concrete theory for why ONE player is mafia "
            "(or, if you're defending, why someone is cleared), and back it with REAL evidence: who they voted for vs whom "
            "they accused, a contradiction (e.g. defended someone then attacked them), a one-sided attack, a bandwagon, a "
            f"derived FACT or proven deduction listed above, or how it fits the {mafia_total}-mafia math." + focus,
            "Engage with what others actually SAID this game — name them and agree or rebut. Finish by telling the town who to "
            "watch or vote and why. (Mafia: spin a believable case against a CITIZEN and shield your team subtly; never reveal your side.)",
            "Do NOT say empty things like 'let's stay alert' or 'I'm watching everyone' — give a concrete read others can act on. "
            "Then update your reads/perception/plan in belief_update.",
        ]
    tail.append("Reply with ONE JSON object exactly like:")
    tail.append(schema)
    return "\n".join(ctx + tail)

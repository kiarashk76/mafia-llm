# Mafia (مافیا) — LLM & Human Game Engine: Design Document

**Status:** Draft for review. Nothing here is built yet — once you approve (or amend) this design, I implement it.

**Goal:** A complete Mafia game system in the Persian/Iranian format (challenge / چالش, defense / دفاع, accusation & final votes). Every seat at the table can be a **human** or an **LLM agent**, in any mix — including all-LLM games you can watch live. A web UI shows the round table, who is speaking, reactions, votes, and — for LLM players — their live **beliefs** and **plans**.

This document is the contract for the build. It has three jobs:
1. Pin down every rule precisely (including the edge cases the spec left open — see [§12 Open Assumptions](#12-open-assumptions-please-confirm)).
2. Specify the architecture, data models, agent design, protocol, and UI in enough detail that the implementation is mechanical.
3. Surface the cost/quality knobs that matter for all-LLM games.

---

## Table of contents

1. [Design principles](#1-design-principles)
2. [Rules, formalized](#2-rules-formalized)
3. [Module layout](#3-module-layout)
4. [Core data models](#4-core-data-models)
5. [The engine: state machine](#5-the-engine-state-machine)
6. [Agents: the decision interface](#6-agents-the-decision-interface)
7. [LLM agent design (the heart)](#7-llm-agent-design-the-heart)
8. [Prompts & structured output contracts](#8-prompts--structured-output-contracts)
9. [Server & WebSocket protocol](#9-server--websocket-protocol)
10. [Web UI: the round table](#10-web-ui-the-round-table)
11. [Cost & performance knobs](#11-cost--performance-knobs)
12. [Open assumptions (please confirm)](#12-open-assumptions-please-confirm)
13. [Build plan](#13-build-plan)

---

## 1. Design principles

These four ideas drive everything below.

**A. The engine is decision-agnostic.** The engine runs the state machine (days, nights, phases, voting, win checks) and is the *only* component that knows the true game state. Whenever a choice must be made — what to say, who to challenge, how to vote, who to kill — the engine emits a typed **decision request** to the responsible agent(s) and awaits a typed **decision response**. The engine never cares whether a human typed the answer or an LLM generated it. This is what lets humans and LLMs mix freely in one game.

**B. Event-sourced truth.** The game is an append-only **event log**. Every observable thing (a speech, a reaction, a vote, a death, a phase change) is an `Event`. Game state, the public "memory tables," and every UI view are *projections* of that log. This gives us: trivial live streaming to the UI, perfect replay/debugging, deterministic tests, and a clean way to enforce who-can-see-what.

**C. Bounded agent context, with subjective perception.** Your instinct is exactly right: never stuff full transcripts into every agent's context. But we draw a sharp line between **objective facts** and **subjective interpretation**:

- **Objective, shared** (engine-recorded, identical for everyone): the raw speech log (windowed), reactions (who 👍/👎 whom), votes, public role-claims, deaths + dawn side-counts. No interpretation — just what was observably said/done.
- **Subjective, per-agent** (each LLM's own evolving **notebook**): its *own* perceived "who is targeting/covering whom" tables, suspicion reads, plan, public story, and private role secrets. Whether a given speech *attacks* or *defends* someone is a judgment call that is "not 100% all the time," so each agent forms and carries its **own** impression — two agents can legitimately disagree, which is what makes them play differently. The God view can show these divergent perception graphs side by side.

An agent compresses old speeches into its own notebook notes, so its context stays ~O(players), not O(history). Details in [§7](#7-llm-agent-design-the-heart).

**D. Visibility is enforced server-side.** Hidden information (roles, mafia identities, detective results, doctor saves) is filtered per viewer. A human player sees only what their seat should see; an all-LLM spectator game can be watched in an **omniscient "God view"** that reveals everything. The engine tags every event with a visibility scope; the server projects per connection.

---

## 2. Rules, formalized

### 2.1 Sides & roles

| Role | Side | Night ability |
|---|---|---|
| Basic Citizen | Citizen | none |
| Detective (کاراگاه) | Citizen | Each night, name one player; learns "mafia-aligned?" — **yes** for any mafia **except the Godfather**, who reads **no**. |
| Doctor (دکتر) | Citizen | Each night, name one player; that player is immune to the mafia kill **that night only**. |
| Godfather (پدرخوانده) | Mafia | Reads as **not** mafia to the Detective (this is unique to the Godfather *role* and **never transfers**). Starts as the **head mafia**. |
| Simple Mafia | Mafia | No individual ability; participates in the single collective kill. |

The mafia kill **one** target per night, together — not one kill per mafioso.

**Head mafia & succession.** Exactly one living mafioso is the **head mafia**, who has the **final word** on the night kill when the mafia disagree. The Godfather begins as head mafia. **When the head mafia dies, a random living mafioso is promoted** to head mafia (chosen with the seeded RNG); if that one later dies, another is promoted, and so on. Crucially, succession transfers **only** the kill-tiebreaker authority — it does **not** transfer detective-invisibility. A promoted Simple Mafia still reads **positive** (mafia) to the Detective; only the original Godfather ever reads innocent. (So once the Godfather is dead, every remaining mafioso is detectable.) The mafia always know who their current head is; citizens and the Detective do not.

### 2.2 Roster (default, fully configurable)

10 players: **Godfather ×1, Simple Mafia ×2** (mafia = 3) and **Detective ×1, Doctor ×1, Basic Citizen ×5** (citizens = 7). Roles are dealt at random and kept secret. The config validates that `mafia_count < citizen_count` and that requested special roles fit the citizen budget.

### 2.3 Timeline

Order is **Day 1 → Night 1 → Day 2 → Night 2 → …** with two special first-round rules:

- **Day 1:** introductions (معارفه) — turns and **reactions** happen, but **no challenges and no voting**.
- **Night 1:** the mafia open their eyes **together for the first time** and meet; they **conspire but do not kill**. By default no other role acts on Night 1 (see [§12](#12-open-assumptions-please-confirm), item 4).
- **Day 2 onward:** the full game — discussion, both votes, night kills, role actions.

### 2.4 The day: discussion phase

**Who starts rotates each day (your rule).** Day 1's first speaker is chosen **at random** (seeded); on each later day the starter is the player who spoke **3rd the previous day** (skipping forward to the next living player if that seat has died) — so the same person isn't always first. From the starter, play proceeds in **seat order, wrapping around**, among the living. (Configurable `start_rotation` = `offset`/`fixed`/`random`, `start_rotation_offset` default 2 = the 3rd speaker.) The end-of-day votes also begin with the day's first speaker.

For each speaker, in this exact sequence:

1. The speaker "stands" and asks **"does anyone want a challenge (چالش)?"**
2. Any other living player may **raise a hand** (request the challenge).
3. The speaker grants the challenge to **at most one** requester (or to no one).
4. If granted, the **challenger speaks first** for a 25-second budget.
5. Then the **speaker speaks** for their 45-second budget.

Move to the next speaker until everyone living has had their turn.

Challenges occur on Day 2 onward only (none on Day 1).

**Reactions (👍/👎):** any living player may react at any time *during another player's talk* (a speech or a challenge), **multiple times**, as a live agree/disagree signal. Reactions *are* allowed on Day 1. The **one exception**: no reactions during the **defense** phase. (See [§11](#11-cost--performance-knobs) for how reactions are collected in turn-based mode.)

### 2.5 The day: accusation vote → defense → final vote

Only on **Day 2+**. Let `A` = number of living players and define the **majority threshold** `M = floor(A / 2)` (configurable; see [§12](#12-open-assumptions-please-confirm) item 2).

**Accusation vote.** Going candidate-by-candidate in seat order, the question is "who believes *X* is mafia-aligned?" Every living player may vote, and may vote for **multiple** candidates. Any candidate with **votes ≥ M** goes to **defense**. Multiple players can be sent to defense.

**Defense.** Each defendant speaks for a 45-second budget to defend themselves. **No challenges, no reactions** during defense.

**Final vote.** Now only the **defendants** are candidates. Every living player (including the defendants themselves) votes, and may vote for **multiple** defendants. Tally the votes:
- The player with the **most** votes, provided it is **≥ M**, is **eliminated** (dies).
- If no candidate reaches `M`, **no one is eliminated** and the day ends.
- **Tie at the top that both clear `M`** (your rule): break it by **defense history** — whoever has been in **more defenses** across the game so far dies. If the tied candidates have *also* been in defense the **same** number of times, **no one dies**. (Configurable `final_tie_rule`; alternatives `all` / `none`.)

Then it's night.

### 2.6 The night

1. Everyone "closes their eyes."
2. Roles wake in a fixed order (default: **Mafia → Detective → Doctor**; configurable):
   - **Mafia** wake **together**, see each other (from Night 1 on) and who their **head mafia** is, confer in a private channel, and choose **one** kill target. If they cannot agree, the **head mafia** decides. (On Night 1: meet only, no kill.)
   - **Detective** names one player and is told **yes/no** — **yes** for any living mafia **except the Godfather role** (a promoted head mafia still reads yes).
   - **Doctor** names one player to make immune to tonight's kill. The doctor may save **itself at most twice per game** (`doctor_self_save_limit`, default 2); after that, self is not an allowed target.
3. **Resolve:** the mafia target dies **unless** it equals the doctor's save. The victim is marked dead internally now, but the public **dawn announcement** is made at the *start of the next day* (see [§2.8](#28-death-announcements-no-role-reveal)).

### 2.7 Win conditions

Your rule, with explicit timing:
- **Citizens win** when **all mafia are out** (no living mafia). Checked **immediately** after any elimination — so lynching the last mafia ends the game on the spot.
- **Mafia win** when, **at dawn (the start of a day, when everyone wakes), the number of living mafia-side players equals the number of living citizen-side players** (`living_mafia ≥ living_citizens`; equality is the boundary, `≥` guards the case where a night kill overshoots). Evaluated at dawn, *after* the night's death is applied and announced — not mid-day right after a lynch.

### 2.8 Death announcements (no role reveal) — your rule

Roles are **never** revealed on death. Instead, the engine announces only **aggregate side counts of the eliminated**, and with a one-phase delay for daytime lynches:

- At the **start of every day** (Day 2+), the engine announces the **cumulative** number of eliminated players on each side — `mafia_out` and `citizen_out` — counting *everyone removed so far*, including the previous night's kill **and** the previous day's lynch. It never says which specific player was on which side.
- The **identity** of a death is still public (a lynched player was just voted out; a night victim is visibly absent at dawn). Only the **side** is hidden and aggregated.
- Because a day's lynch is first reflected in the **next** dawn's totals — folded together with that night's kill — the table usually **cannot tell whether the person they voted out was mafia or citizen** until later, and even then only as part of a combined count.

**Worked example.** Dawn of Day 2 announces `(mafia_out=0, citizen_out=0)` (Night 1 has no kill). Suppose on Day 2 the table lynches player X, and on Night 2 the mafia kill player Y (no save). Neither side is revealed at the moment of death. At **dawn of Day 3** the engine announces the new cumulative totals — e.g. `(mafia_out=1, citizen_out=1)` — so the table learns *one of {X, Y} was mafia and the other citizen*, but **not which**.

> Edge case (acknowledged): if a phase produces only **one** new death since the last dawn (e.g. the doctor saved the night target, so only the day's lynch died), the dawn delta is that single death's side — the table *can* deduce it then. That's the intended one-day delay, not a leak to fix. The engine always knows true state; this rule only governs what is *announced*.

**Deterministic deductions (what every player can prove).** Because the mafia only ever kill citizens, **a night victim is always a citizen**. And the cumulative counts reveal the side of the previous day's removal: if `mafia_out` rose since the last dawn, the lynch/kick removed a **mafioso**; otherwise a **citizen**. `mafia/views.py` computes these proven sides and feeds them to agents as *certain* deductions, and each LLM agent **overwrites** its suspicion read for any proven player (citizen → 0, mafia → 100) so it can't keep an absurd "95% mafia" on someone the counts already proved innocent. Dead players are dropped from the agent's active reads (you can't vote them anyway).

### 2.9 No role claims — two-strike rule (your rule)

**Players may not claim a role.** Saying "I'm the detective", "as the doctor I…", "من کاراگاهم", etc. is **illegal**. The whole game is won by reasoning from behavior — votes, contradictions, who defends whom, the [facts](#45-the-deductive-facts-engine-mafianote-port) — and then persuading or bluffing, *not* by asserting a role for instant credibility.

Enforcement is a **two-strike** system:
- The engine scans every speech (and defense) for a role claim ([`mafia/violations.py`](#3-module-layout), an EN+FA heuristic that ignores denials like "I'm *not* the doctor" and claims *about other people* like "I think Bob is the cop", which are legal).
- **First** detected claim → **strike one** (a public `ROLE_CLAIM_VIOLATION` warning; the player stays in).
- **Second** claim → the player is **kicked** (eliminated; `PLAYER_KICKED`). A kicked player's side folds into the next dawn's cumulative count like any other death, and kicking the last mafia still wins it for the citizens.
- Configurable via `forbid_role_claim`, `role_claim_max_strikes` (default 1), `role_claim_keywords`.

LLM agents are additionally instructed never to claim — the detector is a safety net for accidents, and a hard rule humans must respect too.

---

## 3. Module layout

```
Mafia/
  llm/                      # YOUR existing client — reused as-is
    client.py               #   LLMClient (OpenAI-style, Gemini-compatible)
    session.py              #   ChatSession (multi-turn; used for JSON repair retries)
  mafia/
    __init__.py
    config.py               # GameConfig + RoleSpec + defaults + validation
    enums.py                # Side, Role, Phase, ActionType, EventType, Visibility
    models.py               # Player, GameState (the live projection)
    events.py               # Event dataclasses + EventLog (append-only)
    tables.py               # public projections: targeting / covering / reactions / votes / deaths
    rng.py                  # seeded RNG (reproducible games)
    decisions.py            # DecisionRequest / DecisionResponse typed payloads
    engine.py               # GameEngine — async state machine (the core loop)
    agents/
      base.py               # Agent ABC (the decision interface)
      scripted.py           # ScriptedAgent — deterministic, for tests (no LLM)
      human.py              # HumanAgent — awaits UI input via a Future
      llm_agent.py          # LLMAgent — memory + context build + structured output
      memory.py             # Notebook: beliefs, plan, private role secrets
      prompts.py            # system + per-action prompt templates, JSON schemas
      parsing.py            # robust JSON extraction + schema validation + repair
    server/
      app.py                # FastAPI app: REST (create/configure/start) + WebSocket
      protocol.py           # event <-> JSON serialization
      views.py              # per-viewer visibility projection (player vs God view)
      hub.py                # connection manager; routes human decision requests
    web/
      index.html
      style.css
      app.js                # WebSocket client + state store + controls
      table.js              # SVG round-table renderer
      panels.js             # belief/plan panels, chat log, vote viz
  scripts/
    run_all_llm.py          # headless all-LLM game -> console + JSONL log
    run_server.py           # launch the web app
    replay.py               # replay a saved event log
  tests/
    test_setup.py           # role dealing, roster validation, seeded determinism
    test_day_flow.py        # discussion order, challenges, reactions
    test_voting.py          # accusation/defense/final vote math + edge cases
    test_night.py           # mafia kill, doctor save, detective + godfather
    test_winconditions.py
    test_llm_parsing.py     # JSON repair against malformed model output
  README.md
  DESIGN.md                 # this file
  requirements.txt          # fastapi, uvicorn, websockets, openai, numpy, pydantic, pytest
  .env.example              # OPENAI_API_KEY, OPENAI_BASE_URL, MODEL
```

The split mirrors [§1](#1-design-principles): `mafia/engine.py` + `mafia/events.py` are pure game logic; `mafia/agents/*` make decisions; `mafia/server/*` and `web/*` are I/O. The engine has **no** import of the server or of any agent implementation — only the `Agent` ABC.

---

## 4. Core data models

All dataclasses live in `models.py`, `events.py`, `decisions.py`. Enums in `enums.py`.

### 4.1 Enums

```python
class Side(Enum):    MAFIA; CITIZEN
class Role(Enum):    GODFATHER; MAFIA; DETECTIVE; DOCTOR; CITIZEN
                     # .side property maps each role to its Side
class Phase(Enum):   SETUP; DAY_DISCUSSION; DAY_ACCUSATION_VOTE;
                     DAY_DEFENSE; DAY_FINAL_VOTE; NIGHT; GAME_OVER
class Visibility(Enum):
                     PUBLIC          # everyone sees it (speeches, votes, deaths)
                     MAFIA           # only mafia (night mafia chat)
                     PRIVATE         # only one player (detective result, your role)
                     SPECTATOR       # only the God view (beliefs/plans, true roles)
```

### 4.2 Player & GameState

```python
@dataclass
class Player:
    id: str                 # stable "p3"
    name: str               # display name
    seat: int               # 0..N-1, fixed seat order
    role: Role
    side: Side
    alive: bool = True
    controller: str         # "human" | "llm"
    # death bookkeeping
    died_on: Optional[tuple[Phase, int]] = None   # (phase, day)

@dataclass
class GameState:
    players: list[Player]
    day: int                # 1-based
    phase: Phase
    config: GameConfig
    speaking_order: list[str]          # player ids, by seat, living first
    # transient phase data (current speaker, defendants, pending challenge, ...)
    # all derivable from the event log, cached here for convenience
```

`GameState` is a *cache* over the event log for the engine's convenience; the log is authoritative.

### 4.3 Events (append-only)

Every `Event` has: `seq` (monotonic int), `t` (timestamp), `type` (`EventType`), `visibility` (`Visibility`), `actor` (player id or "engine"), `payload` (dict), and for `PRIVATE`/`MAFIA` events an `audience` (set of player ids). Examples:

```
GAME_STARTED        {roster, seats}                         PUBLIC
ROLE_ASSIGNED       {role}                       PRIVATE (audience={p})  + SPECTATOR
PHASE_CHANGED       {phase, day}                            PUBLIC
TURN_STARTED        {speaker, mode:"turn", budget_s:45}     PUBLIC
CHALLENGE_REQUESTED {by, against}                           PUBLIC
CHALLENGE_GRANTED   {speaker, challenger}                   PUBLIC
SPEECH              {speaker, mode, text,
                     role_claim, confidence}                PUBLIC   # raw text only; no canonical targets/covers
REACTION            {by, toward_speech_seq, value:+1/-1}    PUBLIC
ACCUSATION_VOTE     {voter, votes:[ids]}                    PUBLIC
ACCUSATION_RESULT   {to_defense:[ids], tally:{id:n}}        PUBLIC
DEFENSE             {defendant, text}                       PUBLIC
FINAL_VOTE          {voter, votes:[ids]}                    PUBLIC
FINAL_RESULT        {eliminated:[ids], tally:{id:n}}        PUBLIC
NIGHT_FELL          {day}                                   PUBLIC
MAFIA_CHAT          {speaker, text, proposed_target}        MAFIA
MAFIA_KILL_CHOICE   {target, decided_by}                    SPECTATOR
HEAD_MAFIA_CHANGED  {new_head}                              MAFIA + SPECTATOR  # succession
DETECTIVE_QUERY     {target}                  PRIVATE(detective) + SPECTATOR
DETECTIVE_RESULT    {target, is_mafia_aligned} PRIVATE(detective) + SPECTATOR
DOCTOR_SAVE         {target}                   PRIVATE(doctor)    + SPECTATOR
DAWN                {night_victims:[ids], saved:bool,
                     mafia_out:int, citizen_out:int}        PUBLIC   # cumulative side counts (§2.8)
BELIEF_UPDATED      {player, beliefs, plan}                 SPECTATOR
ROLE_CLAIM_VIOLATION {player, claimed_role, strike, kicked} PUBLIC   # §2.9
PLAYER_KICKED       {player, reason}                        PUBLIC   # repeated role claim
GAME_OVER           {winner:Side, summary}                  PUBLIC
```

This event vocabulary is exactly what the UI consumes (after visibility filtering) and what the public tables are built from.

### 4.4 Objective shared tables (projections)

Built by folding the event log (`tables.py`). These are **facts**, identical for every observer — they are *not* interpretations:

- **Reaction table** `R[reactor][speaker] = (ups, downs)` — from `REACTION` events. Who 👍/👎 whom (raw signal; *meaning* is up to each agent).
- **Accusation votes** `AV[day][voter] = {targets}` and per-target tallies.
- **Final votes** `FV[day][voter] = {targets}` and tallies.
- **Death log** — ordered `(player, cause: lynch|kill, day)`; identities only, **no side**.
- **Dawn side-counts** — cumulative `(mafia_out, citizen_out)` from the latest `DAWN` ([§2.8](#28-death-announcements-no-role-reveal)).
- **Role-claim log** — public claims from `SPEECH.role_claim` (e.g., "I'm the detective").
- **Speech log** — raw `(speaker, mode, text)`, windowed to the last `context_recent_speeches`.

There is deliberately **no shared targeting/covering table** — that is subjective and lives per-agent ([§7.1](#71-the-notebook-persistent-compact-per-agent)). Each table renders to a few compact lines for prompts (see [§8](#8-prompts--structured-output-contracts)). The role-claim log is replaced by a **violations** map (player → strike count) folded from `ROLE_CLAIM_VIOLATION`/`PLAYER_KICKED` events ([§2.9](#29-no-role-claims--two-strike-rule-your-rule)).

### 4.5 The deductive facts engine (MafiaNote port)

A faithful Python port of `MafiaNote/Facts.swift` lives in [`mafia/facts.py`](#3-module-layout). It models the game as a **signed temporal directed graph** — *accuse* = negative edge, *cover* = positive edge — and derives ~40 categorized **facts** across four layers:

| Layer | Scope | Examples |
|---|---|---|
| 1 · Basic | one player | *voted own target*, *covered own target* (contradiction), *changed vote after defense*, *consistent target*, *lone vote* |
| 2 · Relationship | a pair | *mutual target/cover*, *frequently vote together*, *one-sided attack*, *revenge target*, *covered someone who accuses them* |
| 3 · Group | the table | *most targeted*, *most voted*, *bandwagon*, *most covered* |
| 4 · Graph motifs | shapes | *accusation triangle* (A→B→C→A), *hidden pair* (never clash yet always vote alike), *mirror players*, *chain link*, *opposite reads* |

Each `DetectedFact` carries a **tone** (objective / pattern / interpretive-hint) and a **priority** (low→critical, escalated by evidence strength) plus a human-readable body. Crucially the engine runs **per agent**, on that agent's own `Notebook.record` (subjective targets/covers + objective votes), so each agent derives its *own* facts. `compute_facts(...)` returns the list; `top_facts(...)` ranks them. LLM agents feed the top facts into every decision prompt ([§7](#7-llm-agent-design-the-heart)); the UI can surface them in the God view. Facts are **hints, never proof** — a mafia bluff can manufacture an innocent-looking pattern, and that tension is the game.

---

## 5. The engine: state machine

`GameEngine` is **async** so it can `await` agent decisions — an LLM call or a human's UI input — without blocking. Every decision goes through one method:

```python
async def ask(self, player_id, request: DecisionRequest) -> DecisionResponse:
    agent = self.agents[player_id]
    resp = await agent.decide(request, view=self.view_for(player_id))
    # validate against request.kind; on invalid -> default + log
    return resp
```

`request.kind` is one of: `SPEAK`, `WANT_CHALLENGE`, `CHOOSE_CHALLENGER`, `REACT`, `ACCUSATION_VOTE`, `FINAL_VOTE`, `MAFIA_DELIBERATE`, `GODFATHER_DECIDE`, `DETECTIVE_QUERY`, `DOCTOR_SAVE`. Each carries a per-kind context (budget, candidate list, the speaker, etc.) and a `deadline_s` (the timer for humans; an output cap for LLMs). On timeout/invalid output the engine applies a **safe default** (pass / abstain / no reaction / random-but-legal where a choice is mandatory) and logs it.

### 5.1 Top-level loop

```python
async def run(self):
    self.setup()                       # deal roles, seat order, emit ROLE_ASSIGNED
    self.day = 1
    while True:
        await self.run_day(self.day)            # Day 1: discussion only
        if self.check_win(): break
        await self.run_night(self.day)          # Night 1: mafia meet, no kill
        if self.check_win(): break
        self.day += 1
```

### 5.2 `run_day(day)`

```
emit PHASE_CHANGED(DAY_DISCUSSION, day)
if day >= 2:                                       # dawn report (§2.8): cumulative side counts
    emit DAWN(night_victims=self.pending_dawn.victims,
              saved=self.pending_dawn.saved,
              mafia_out=count_dead(MAFIA), citizen_out=count_dead(CITIZEN))
for speaker in living_by_seat():
    requesters = []
    for other in living_except(speaker):        # WANT_CHALLENGE (cheap/gated, §11)
        if await ask(other, WantChallenge(against=speaker)).want:
            requesters.append(other); emit CHALLENGE_REQUESTED(other, speaker)
    if requesters:
        choice = await ask(speaker, ChooseChallenger(requesters)).choice   # 0 or 1
        if choice:
            emit CHALLENGE_GRANTED(speaker, choice)
            await do_speech(choice, mode="challenge", budget=cfg.challenge_s)
    await do_speech(speaker, mode="turn", budget=cfg.turn_s)

if day >= 2:
    await run_accusation_vote(day)     # -> defendants
    if defendants:
        await run_defense(defendants)
        eliminated = await run_final_vote(day, defendants)
        for pid in eliminated: kill(pid, cause="lynch")
```

`do_speech` emits `TURN_STARTED`, awaits `SPEAK`, emits the `SPEECH` event (writing `targets`/`covers`/`role_claim` into the public tables), then — unless it's a defense — collects reactions ([§11](#11-cost--performance-knobs)).

### 5.3 Voting helpers

```
run_accusation_vote(day):
    M = majority(living_count())                       # floor(A/2) default
    for voter in living_by_seat():                     # one decision per voter
        votes = await ask(voter, AccusationVote(candidates=living)).votes
        emit ACCUSATION_VOTE(voter, votes)
    tally = count(...); defendants = [c for c in living if tally[c] >= M]
    emit ACCUSATION_RESULT(defendants, tally); return defendants

run_final_vote(day, defendants):
    M = majority(living_count())
    for voter in living_by_seat():
        votes = await ask(voter, FinalVote(candidates=defendants)).votes
        emit FINAL_VOTE(voter, votes)
    tally = count(...); top = max(tally.values(), default=0)
    eliminated = [c for c in defendants if tally[c] == top and tally[c] >= M]
    emit FINAL_RESULT(eliminated, tally); return eliminated
```

> Note: although the ritual is candidate-by-candidate with hands raised, mechanically each voter contributes their **whole vote set in one decision**. The UI re-animates this candidate-by-candidate so it still *looks* like the table ritual. This turns an O(N²) poll into O(N) LLM calls.

### 5.4 `run_night(day)`

```
emit PHASE_CHANGED(NIGHT, day); emit NIGHT_FELL(day)
# --- Mafia ---
mafia = living_mafia()
if day == 1:
    introduce mafia to each other (MAFIA-visibility roster); no kill
else:
    target = await mafia_deliberate(mafia)     # see below
# --- Detective ---  (skipped night 1 by default, §12.4)
if living detective and day >= cfg.first_action_night:
    q = await ask(detective, DetectiveQuery(candidates=living_except(detective)))
    result = (state.role(q.target).side == MAFIA) and (state.role(q.target) != GODFATHER)
    emit DETECTIVE_QUERY/RESULT(...)
# --- Doctor ---
if living doctor and day >= cfg.first_action_night:
    save = await ask(doctor, DoctorSave(candidates=allowed_targets)).target
    emit DOCTOR_SAVE(save)
# --- Resolve (internal now; announced at NEXT dawn, §2.8) ---
if day >= 2:
    dead = [target] if target and target != save else []
    for pid in dead: kill(pid, cause="kill")     # marked dead now (engine knows truth)
    self.pending_dawn = Dawn(victims=dead, saved=bool(target and target == save))
    # no public DAWN here — emitted at the start of the next run_day so the
    # night kill's side is folded into tomorrow's cumulative count.
```

**`mafia_deliberate`** (Night 2+): run up to `cfg.mafia_rounds` (default 2) of proposals — each living mafioso emits a `MAFIA_CHAT` with a `proposed_target` and a short argument (all `MAFIA`-visibility). If a single target has a strict majority of mafia support, it's chosen; otherwise the **current head mafia** makes the final call via `HEAD_MAFIA_DECIDE`. (The head always exists while any mafia live; on the head's death a random living mafioso is promoted and a `HEAD_MAFIA_CHANGED` event fires — see [§2.1](#21-sides--roles).) This sub-protocol is what makes all-LLM mafia coordination fun to watch in the God view.

### 5.5 Determinism & replay

`rng.py` wraps a seeded `random.Random`. Role dealing, tie-breaks, and any sampling use it. With a fixed seed and **scripted agents**, a whole game is reproducible — the basis for the test suite. The event log can be serialized to JSONL and re-fed to `replay.py` to reconstruct any game (and re-drive the UI).

---

## 6. Agents: the decision interface

One tiny ABC; three implementations.

```python
class Agent(ABC):
    @abstractmethod
    async def decide(self, req: DecisionRequest, view: PlayerView) -> DecisionResponse: ...
    # optional lifecycle hooks (no-ops by default):
    async def on_event(self, ev: Event, view: PlayerView): ...   # for reactive memory
    async def on_game_start(self, view): ...
```

- **`ScriptedAgent`** — returns canned/heuristic responses; used by tests and as the LLM fallback. Zero network. Lets the entire engine be tested deterministically.
- **`HumanAgent`** — `decide` parks on an `asyncio.Future`; the server resolves it when the human submits an action in the UI (or the deadline fires → default). `on_event` pushes nothing (the human just watches the live UI).
- **`LLMAgent`** — builds a compact prompt from its notebook + the public tables in `view`, calls `LLMClient`, parses structured JSON, updates its notebook, returns the response. Detailed next.

`PlayerView` is the **visibility-filtered** snapshot the engine hands an agent: the public tables, this player's private knowledge (own role; if mafia, teammates; detective results; doctor history), the living roster + seat order, the current phase/day, and the recent speeches verbatim within the context window.

---

## 7. LLM agent design (the heart)

The whole point: agents that **hypothesize, plan, deceive, and try to win**, while keeping context small. Three pillars.

### 7.1 The Notebook (persistent, compact, per agent)

Each `LLMAgent` owns a `Notebook` that *persists across the whole game* and is updated incrementally — this is the agent's memory, and it is what keeps context bounded. It is **never** rebuilt from raw transcripts.

```python
@dataclass
class DayRecord:                # one per day — mirrors MafiaNote's DayRecord
    day: int
    targets: dict[str, list[str]]      # speaker -> who THIS agent thinks they accused   (SUBJECTIVE)
    covers:  dict[str, list[str]]      # speaker -> who THIS agent thinks they defended   (SUBJECTIVE)
    first_votes:  dict[str, list[str]] # voter   -> accusation-round votes                 (OBJECTIVE, observed)
    second_votes: dict[str, list[str]] # voter   -> final-round votes                      (OBJECTIVE, observed)

@dataclass
class Notebook:
    role_secret: dict          # own role; mafia teammates; detective results so far;
                               #   doctor save history — seeded by the engine, read-only facts
    record: list[DayRecord]    # the agent's OWN per-day target/cover/vote1/vote2 tables;
                               #   the facts engine (mafia/facts.py) runs on top of this
    reads: dict[str, Read]     # per OTHER living player:
                               #   Read(suspicion: 0-100, guess: "mafia|citizen|unknown",
                               #        confidence: 0-100, note: str  <= ~15 words)
    public_story: str          # the narrative THIS agent is telling the table (esp. mafia bluffs)
    plan: str                  # 1-3 sentences: who to push to defense, who to protect, what next
    scratch: str               # short freeform memory ("Bob over-defended Carol on D2")
```

The four per-day tables are exactly the MafiaNote model. **`targets`/`covers` are subjective** — the agent's own read of who attacked/defended whom, formed from the raw speech log; two agents legitimately diverge here, and that's the point. **`first_votes`/`second_votes` are objective** — copied from the observed vote events, identical for everyone. On top of this record the agent runs the **deductive facts engine** ([§4.5](#45-the-deductive-facts-engine-mafianote-port)) to get prioritized signals it feeds into every decision. The whole notebook is small by construction and is shown live in the God view — including each agent's private target/cover graph and the facts it derived.

### 7.2 Context assembly (what each call actually sees)

For any decision, `LLMAgent` assembles:

1. **System prompt** (static per game): the rules summary, *this agent's role and its secret knowledge*, side-specific strategy guidance, and the strict output contract ([§8](#8-prompts--structured-output-contracts)).
2. **Compact objective state** (from `PlayerView`): living roster + seats; day/phase; the **shared facts** rendered as a few lines each (reactions, vote tallies, deaths, dawn side-counts, role-claims). No targeting/covering here — that's subjective.
3. **The agent's own Notebook** from last time (its reads *and its private per-day target/cover/vote tables*), so memory and interpretation carry forward instead of being re-derived.
4. **The top deductive facts** — `top_facts(compute_facts(notebook.record))` ([§4.5](#45-the-deductive-facts-engine-mafianote-port)), rendered as a few prioritized lines, so the agent reasons from concrete signals (contradictions, bandwagons, hidden pairs) rather than vibes.
5. **Recent speeches verbatim** — only the current phase's speeches, or the last `K` (config, default 8), whichever is shorter. The agent reads these and updates its *own* perception; older material is already compressed into its tables + facts.
5. **The specific ask** — e.g. "It's your turn to speak (≤110 words). Update your reads, then speak."

This is ~O(players) tokens regardless of how long the game runs.

### 7.3 When does an agent think? (cost vs reactivity)

Belief updates are **folded into the actions the agent already takes** — an agent updates its notebook *as part of* producing a speech / vote / night action, in the **same** LLM call (the output schema always includes a `belief_update`). So the baseline cost per day is roughly:

```
speeches (N) + accusation votes (N) + final votes (D) + defenses (D)
+ night: mafia rounds (≈2·|mafia|) + detective (1) + doctor (1)
+ challenge gating + reactions      (both configurable — see §11)
```

No separate "update step." This both bounds cost and matches your intuition that an agent reasons right before it acts.

**Reactions are optional and agent-driven** (your rule — agents *may* react, but don't have to). After each non-defense speech, every living LLM agent is offered a quick, low-token reaction call returning `up` / `down` / **`none`** plus an optional one-line belief note; choosing `none` is free and common. These calls are tiny and run **concurrently** ([§11](#11-cost--performance-knobs)), so the table feels alive without a heavyweight "update pass." Substantive belief/plan revisions still ride on the action calls (speak/vote/night), so there is no separate mandatory think-step. The reaction layer can be sampled or disabled via `reaction_policy` for very large or cost-sensitive games.

### 7.4 Strategy guidance (in the system prompt)

- **No role claims, ever** ([§2.9](#29-no-role-claims--two-strike-rule-your-rule)): every agent is told claiming a role is illegal and costs a strike (then a kick). Persuasion must come from logic and the facts, not "trust me, I'm the detective."
- **Citizens**: you don't know who's mafia; reason from the facts — contradictions (covered-then-targeted), one-sided attacks, bandwagons, hidden pairs — plus vote patterns and reaction signals; coordinate to build consensus. The Detective/Doctor act on private night knowledge but must steer the table *without* revealing their role.
- **Mafia**: you know your team; blend in, keep a consistent public_story, deflect suspicion onto citizens, protect teammates without being obvious, and use the night chat to coordinate the kill. The Godfather reads clean to the Detective — exploit it. Remember a clever bluff can manufacture an innocent-looking fact pattern.
- General: track who agrees with whom (reactions are signal), watch who a newly-dead player had been pushing, weigh the dawn side-counts, and update confidence as evidence accumulates. Bluffing and misdirection are legitimate and encouraged for mafia.

### 7.5 Robustness

LLMs emit malformed JSON sometimes. `parsing.py`: extract the JSON object (strip fences/prose), validate against the per-kind schema (pydantic), and on failure use a `ChatSession` to send the model the validation error and ask for a corrected object (up to `cfg.json_retries`, default 2). If still bad, fall back to the `ScriptedAgent` heuristic for that one decision and log it — the game never stalls on a bad parse. Names are validated against the living roster; illegal targets are dropped or replaced by a legal default.

---

## 8. Prompts & structured output contracts

Every LLM decision returns **one JSON object**. Below are the shapes (validated by pydantic). `belief_update` carries the new `reads`/`plan`/`public_story`/`scratch` and *replaces* the stored notebook fields.

```jsonc
// SPEAK  (turn / challenge / defense)   — "speech" capped to budget→word count
{
  "belief_update": {
    "reads": { "Bob":  {"suspicion": 70, "guess": "mafia",   "confidence": 55, "note": "dodged Carol's question"},
               "Carol":{"suspicion": 20, "guess": "citizen", "confidence": 40, "note": "consistent"} },
    "perceived_targeting": { "Bob": {"Carol": 2}, "Eve": {"Bob": 1} },   // MY read of who attacks whom
    "perceived_covering":  { "Dan": {"Bob": 1} },                        // MY read of who shields whom
    "plan": "Push Bob toward defense; keep my detective role hidden one more day.",
    "public_story": "I'm a worried citizen who trusts Carol.",
    "scratch": "Dan reacted 👎 to me twice — watch him."
  },
  "speech": "Bob, you keep changing your story about night two...",   // <= word cap (raw text only)
  // NOTE: there is NO role_claim field — claiming a role is illegal (§2.9). The agent
  // is told this in its system prompt; the engine also detects + penalizes accidents.
  "confidence": 60
}

// WANT_CHALLENGE
{ "want": true, "reason": "Bob just accused me — I want to respond." }

// CHOOSE_CHALLENGER
{ "choice": "Dan", "reason": "Dan's the loudest accuser; I'll rebut him." }   // or null

// REACT  (reactive mode only)
{ "reaction": "down", "belief_update": { ...reads/plan deltas... } }          // up|down|none

// ACCUSATION_VOTE / FINAL_VOTE
{ "belief_update": {...}, "votes": ["Bob","Eve"], "rationale": "both stories broke down" }

// MAFIA_DELIBERATE  (mafia-only night chat)
{ "to_team": "Let's hit the loud one, p7.", "proposed_target": "p7", "belief_update": {...} }

// HEAD_MAFIA_DECIDE   (the current head mafia's final word on the kill)
{ "final_target": "p7", "reason": "Detective risk; silence the pusher." }

// DETECTIVE_QUERY  /  DOCTOR_SAVE
{ "target": "Eve", "reasoning": "Eve led the mislynch; testing her." }
{ "target": "self", "reasoning": "I'm the likely kill after claiming." }
```

**System prompt skeleton** (filled per agent at game start):

```
You are {name}, seat {seat} of {N}, playing Mafia (Persian rules).
YOUR ROLE: {role} ({side}). {role_ability_text}
{if mafia}: Your teammates are {teammates}. The Godfather reads as innocent to the Detective.
{if detective}: Each night you may test one player; you learn if they are mafia-aligned (the Godfather reads innocent).
{if doctor}: Each night you may grant one player immunity from the kill.
GOAL: Make your side win. Deception, bluffing and misdirection are allowed{ and expected for mafia}.
HOW TO READ THE TABLE: targeting=who pressures whom, covering=who defends whom,
reactions=who agrees/disagrees, votes=revealed alignment pressure. Reactions are signal.
ALWAYS reply with ONE JSON object matching the requested schema. No prose outside JSON.
Keep speeches under {word_cap} words. Keep notebook notes terse.
```

**Per-call user prompt** = compact tables + your notebook + recent speeches + the specific ask + the exact schema for this `kind`. Word caps map from time budgets: **45 s ≈ 110 words**, **25 s ≈ 60 words** (configurable `words_per_second ≈ 2.5`).

---

## 9. Server & WebSocket protocol

**FastAPI** app (`server/app.py`), **Uvicorn** ASGI. The engine runs as an asyncio task; the server bridges it to browsers.

### REST
- `POST /api/game` — create a game from a config (roster, seats: which are human vs llm, model, seed, knobs). Returns `game_id` and, for human seats, join tokens.
- `POST /api/game/{id}/start` — begin the engine loop.
- `GET  /api/game/{id}/log` — full JSONL event log (God view) for replay/debugging.
- Every finished game is auto-saved to `logs/{id}.jsonl`; `GET /api/logs` lists them and `GET /api/logs/{name}` fetches one. The UI has a built-in **replay** mode (re-watch the whole game — speeches, votes, night actions, and each agent's live beliefs/plans/facts) and `scripts/replay.py --beliefs` does the same in the terminal.
- `GET  /` and `/static/*` — serve the web UI.

### WebSocket  `/ws/{game_id}?viewer={seat|god}`
- **Server → client:** a stream of **visibility-filtered events** (the `EventType`s from [§4.3](#43-events-append-only)). `viewer=god` receives everything including `SPECTATOR`/`MAFIA`/`PRIVATE`; `viewer={seat}` receives `PUBLIC` + that seat's own `PRIVATE`/`MAFIA`. `views.py` does the filtering; a human can never receive another player's secrets.
- **Server → client:** `ACTION_REQUEST {request_id, kind, context, deadline_s}` when a **human** seat must act — drives the input widgets + countdown timer.
- **Client → server:** `ACTION_RESPONSE {request_id, payload}` (resolves the `HumanAgent` Future); plus spectator controls `CONTROL {pause|resume|step|speed}` (all-LLM pacing).

The `deadline_s` is the human's real countdown (45 s / 25 s / configurable for votes). On expiry the server submits the safe default and tells the client.

Because the UI is a pure projection of the event stream, the **God view** and **player views** are the same renderer with different event feeds — no special-casing in the client.

---

## 10. Web UI: the round table

Single page (`web/index.html` + `app.js` + `table.js` + `panels.js`), vanilla JS + **SVG**, no build step. Connects one WebSocket, keeps a small client-side state store folded from events, re-renders on change.

**Layout**

```
┌──────────────────────────────────────────────────────────────┐
│  Day 2  ·  Discussion        ☀/🌙     [Pause][Step][Speed ▸]   │  top bar
├───────────────────────────────┬──────────────────────────────┤
│                               │  SELECTED PLAYER (click a seat)│
│            ( round            │   Role*: Detective             │
│              table )          │   Suspicion reads:             │
│      p2        p3             │     Bob   ▓▓▓▓▓░ 70  mafia      │
│   p1    ☀ p4 speaking    p5   │     Carol ▓▓░░░░ 20  citizen   │
│      p0        p6             │   Plan: push Bob to defense…   │
│         p9   p8   p7          │   Story: worried citizen…      │
│                               │  (* role shown only in God view│
│   👍2 👎1 floating near seats │   or for your own seat)        │
├───────────────────────────────┴──────────────────────────────┤
│  CHAT / TRANSCRIPT  (speeches, challenges, votes, deaths)      │  scroll log
│   p4 (turn): "Bob, your night-two story changed…"  👍3 👎1     │
│   ▸ challenge: p6 → p4   |   ☠ Dawn: p2 died in the night      │
└──────────────────────────────────────────────────────────────┘
```

- **Round table** (`table.js`): seats evenly on a circle; current speaker highlighted with a ring + live timer arc; dead seats dimmed with a ☠; mafia tinted red **in God view only**. Challenge requests draw a dashed arrow from requester→speaker; a granted challenge solid.
- **Reactions**: 👍/👎 float up near the reacting seat and tally on the active speech in the log.
- **Belief/plan panels** (`panels.js`): click any seat to open its notebook. In **God view** every LLM's `reads`/`plan`/`public_story` update **live** from `BELIEF_UPDATED` events — this is the "watch them think" feature. A compact "all-players beliefs" grid view is also available for all-LLM games.
- **Voting**: accusation/final votes animate candidate-by-candidate (hands raise around the circle), then show the tally and who crossed the `M` line; defendants glow.
- **Night**: table darkens; the awake role's seat is spotlit; in God view the mafia chat, detective query+result, and doctor save are shown; in a player view you see only your own night action UI.
- **Human controls**: when it's your turn, a text box + send (with countdown), a "request challenge ✋" button on others' turns, 👍/👎 buttons, and vote checkboxes when voting. Spectator gets pause/step/speed for all-LLM games.

---

## 11. Cost & performance knobs

All-LLM games are the expensive case. The defaults below keep a 10-player game to a few hundred calls/game while staying lively; every knob is in `GameConfig`.

| Knob | Default | Effect |
|---|---|---|
| `model` | `gemini-2.5-flash-lite` | Cheapest+fastest; set `gemini-2.5-flash`/`-pro` for stronger play. Per-seat override allowed. |
| `reaction_policy` | `all` | After each non-defense speech, who is offered an optional 👍/👎/none reaction: `off` / `sampled` (k random listeners) / `all` (every listener; tiny concurrent calls, ~N²/day). |
| `challenge_policy` | `gated` | `off` (no challenges) / `gated` (only agents the speaker recently targeted, or who targeted the speaker, are polled) / `all` (poll everyone — O(N²)). |
| `mafia_rounds` | `2` | Night deliberation rounds before the Godfather decides. |
| `context_recent_speeches` | `8` | Verbatim speech window; older folds into tables + notes. |
| `temperature` | `0.7` speeches / `0.2` votes & night | Creative talk, disciplined decisions. |
| `json_retries` | `2` | Repair attempts before scripted fallback. |
| `max_concurrency` | `4` | Parallel LLM calls for same-phase independent decisions (e.g. all accusation votes at once) to cut wall-clock. |

Independent same-phase decisions (every voter's vote, every listener's reaction) are gathered with `asyncio.gather` under a semaphore — big wall-clock win for all-LLM games without changing results.

---

## 12. Open assumptions (please confirm)

Items 2, 4, 8, 10 are now **decided** from your answers. The rest still use a sensible default — tell me which (if any) to change.

1. ✅ **Win conditions** — Citizens win the moment all mafia are out (checked after each elimination); mafia win at **dawn** when `living_mafia ≥ living_citizens` ([§2.7](#27-win-conditions)). **Decided (your rule).**
2. ✅ **Majority threshold** — `M = floor(living/2)`; qualifies on `votes ≥ M`. **Decided.**
3. ✅ **Final-vote tie at the top** — break by defense history (more past defenses dies; if equal, no one dies); see [§2.5](#25-the-day-accusation-vote--defense--final-vote). **Decided (your rule).**
4. ✅ **Night 1 actions** — **only mafia wake** (meet, no kill); Detective & Doctor first act Night 2. **Decided.**
5. **Night wake order** — Mafia → Detective → Doctor. (Order only matters for flavor/logging; resolution is simultaneous.) *Open, low stakes.*
6. ✅ **Doctor self-save** — allowed at most **twice per game** (`doctor_self_save_limit=2`). **Decided (your rule).**
7. **Detective vs Godfather** — Godfather reads **innocent** (per your spec). Confirmed.
8. ✅ **Death announcements** — no role reveal; at each dawn (Day 2+) announce **cumulative side counts** of the eliminated, folding the prior day's lynch together with the night kill so the table can't immediately tell who was what ([§2.8](#28-death-announcements-no-role-reveal)). **Decided (your rule).**
9. ✅ **Day 1** — reactions happen; **no challenges, no voting** on Day 1. **Decided (your rule).**
10. ✅ **Reactions** — optional and agent-chosen (`up`/`down`/`none`), offered after every non-defense speech, run concurrently. **Decided.**
11. **Mafia tie with dead Godfather** — most-support then seeded RNG decides the kill. *OK?*
12. **Speech length mapping** — 45 s ≈ 110 words, 25 s ≈ 60 words (≈2.5 wps). Adjustable.
13. ✅ **No role claims** — illegal; two-strike rule (warn, then kick), heuristic detector EN+FA ([§2.9](#29-no-role-claims--two-strike-rule-your-rule)). **Decided (your rule).**
14. ✅ **Deductive facts** — MafiaNote `Facts.swift` ported to `mafia/facts.py`; run per-agent on its own target/cover/vote record; fed into LLM decisions ([§4.5](#45-the-deductive-facts-engine-mafianote-port)). **Decided (your addition).**

---

## 13. Build plan

Once you greenlight [§12](#12-open-assumptions-please-confirm):

1. **Core engine, headless, scripted agents** — enums, models, events, tables, config, RNG, the full state machine, win checks. Test suite green ([§3](#3-module-layout) `tests/`). No LLM, no server yet — proves the rules.
2. **LLM agent** — notebook, context assembly, prompts, schemas, parsing/repair, scripted fallback. `scripts/run_all_llm.py` plays a full all-LLM game to the console + JSONL log.
3. **Server** — FastAPI + WebSocket, visibility projection, human-input bridge, controls.
4. **Web UI** — round table, panels, chat log, reactions, votes, night view, God/player toggle, human controls + timers.
5. **Polish** — replay script, README with run instructions, `.env.example`, config presets (7- and 10-player).

I'll deliver it in those slices so you can run each as it lands — the headless all-LLM game (slices 1–2) is playable before the UI exists.


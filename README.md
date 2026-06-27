# مافیا · Mafia — an LLM & Human game engine

A complete Mafia game in the Persian/Iranian format (challenge / چالش, defense / دفاع,
accusation + final votes). Every seat can be a **human** or an **LLM agent**, in any mix —
including all-LLM games you watch live on a round table with each agent's beliefs and plans
streaming in real time.

The full design (rules, architecture, agent memory, prompts, protocol) is in **`DESIGN.md`**.

## What's inside

- **Decision-agnostic engine** (`mafia/engine.py`) — an async state machine that runs the
  days/nights, voting, and night actions, and asks whoever holds each seat to decide. It is
  the only component that knows the true state. Everything is an append-only **event log**.
- **LLM agents** (`mafia/agents/`) — each keeps a small **notebook** (its own per-day
  target/cover/vote tables + suspicion reads + plan), runs the **facts engine** on top, and
  reasons from concrete signals. Agents never see full transcripts, so context stays small.
- **Facts engine** (`mafia/facts.py`) — a faithful Python port of your `MafiaNote/Facts.swift`:
  ~40 deductive facts (contradictions, bandwagons, accusation triangles, hidden pairs, …)
  computed **per agent** from its own perception.
- **Web app** (`mafia/server/`, `web/`) — FastAPI + WebSocket backend and a single-page SVG
  round table. A **God view** reveals all roles and live notebooks; a **seat view** shows only
  what that player should see, with timers and input widgets for humans.

## Key rules (all configurable — see `mafia/config.py`)

- Roles: Godfather, Simple Mafia / Detective, Doctor, Basic Citizen. Default roster: 10 players (3 mafia).
- **Head mafia** has the final word on the kill; the Godfather starts as head and reads
  innocent to the Detective. If the head dies, a random mafioso is promoted — but
  detective-invisibility never transfers.
- **Day 1**: intros — reactions only, no challenges, no voting. **Night 1**: mafia meet, no kill.
- **No role claims** — illegal; first time is a strike, second gets you kicked.
- **Death announcements** reveal only cumulative side counts at dawn, lagging a day, so the
  table can't immediately tell whether a lynch hit mafia or citizen.
- **Win**: citizens when all mafia are out (checked immediately); mafia at dawn when
  `living_mafia ≥ living_citizens`.
- Doctor may self-save at most twice; majority threshold = `floor(living/2)`; the starting
  speaker rotates each day (the previous day's 3rd speaker starts).

## Install

```bash
python3 -m pip install -r requirements.txt
```

## Run the web app (recommended)

```bash
# for real LLM seats, set your key first (Gemini's OpenAI-compatible endpoint):
export OPENAI_API_KEY=...           # see .env.example
export OPENAI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
python3 scripts/run_server.py        # open http://127.0.0.1:8000
```

In the browser: choose players/model, optionally tick seats to **play yourself**, then
**Create & connect**. Use the **God view** to watch an all-LLM game (pause / step / speed),
click any seat to see its live notebook, or switch the *view* dropdown to a human seat to play.

> Without an API key the app still runs — LLM seats fall back to safe default moves.

## Watch an all-LLM game in the terminal

```bash
python3 scripts/run_all_llm.py --players 10 --model gemini-2.5-flash-lite --seed 1 --beliefs
python3 scripts/run_all_llm.py --players 7 --mock          # offline, no network
python3 scripts/replay.py game_log.jsonl                   # replay a saved log
```

## Tests

```bash
python3 -m pytest -q          # engine rules, voting, night, win conditions, facts, server, LLM pipeline
```

## Layout

```
mafia/            engine, models, events, config, facts, violations, views
mafia/agents/     base · scripted · human · llm_agent · memory · prompts · parsing
mafia/server/     FastAPI app · hub (sessions, bridge, pacing) · protocol
web/              index.html · style.css · table.js · panels.js · app.js
scripts/          run_server.py · run_all_llm.py · replay.py
tests/            pytest suite
DESIGN.md         the full design document
```

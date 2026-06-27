"""LLM agent pipeline tests using a fake client (no network)."""

import json

import mafia.decisions as D
from conftest import run
from mafia import GameConfig, GameEngine, GameRandom, Role, RoleSpec, Side, deal_players
from mafia.agents import LLMAgent
from mafia.agents.parsing import extract_json, is_valid
from mafia.enums import DecisionKind, EventType
from mafia.views import build_player_view


class FakeClient:
    """Mimics llm.LLMClient: ChatSession calls _send(messages, ...)."""
    def __init__(self):
        self.calls = 0

    def _send(self, messages, temperature=0.0, max_tokens=None):
        self.calls += 1
        # A superset object: contains every required key for every decision kind,
        # plus a belief_update that exercises perception/reads.
        return "```json\n" + json.dumps({
            "speech": "Some players are too quiet; I want to hear more from them.",
            "want": False, "choice": None, "reaction": "none",
            "votes": [], "proposed_target": None, "final_target": None, "target": None,
            "confidence": 55,
            "belief_update": {
                "perception": {"targets": {"P0": ["P1"]}, "covers": {}},
                "reads": {"P1": {"suspicion": 65, "guess": "mafia", "confidence": 40, "note": "quiet"}},
                "plan": "watch P1", "public_story": "a concerned citizen", "scratch": "",
            },
        }) + "\n```"


def test_extract_json_variants():
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('noise ```json\n{"x": 2}\n``` trailing') == {"x": 2}
    assert extract_json('prefix {"y": [1,2], "z": {"q": 3}} suffix')["z"] == {"q": 3}
    assert extract_json("not json at all") is None
    assert is_valid(DecisionKind.SPEAK, {"speech": "hi"})
    assert not is_valid(DecisionKind.ACCUSATION_VOTE, {"speech": "hi"})


def make_llm_engine():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=1, detective=1, doctor=1, citizen=3),
                     reaction_policy="off", challenge_policy="off", start_rotation="fixed", seed=5)
    rng = GameRandom(cfg.seed)
    roles = [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.DOCTOR,
             Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]
    players = deal_players(cfg, rng, role_assignment=roles)
    client = FakeClient()
    agents = {p.id: LLMAgent(p.id, client, cfg, n_players=len(players)) for p in players}
    return GameEngine(cfg, players, agents, rng=rng), client


def test_full_llm_game_runs_and_emits_beliefs():
    eng, client = make_llm_engine()
    winner = run(eng.run())
    assert winner in (Side.MAFIA, Side.CITIZEN)
    assert client.calls > 0
    beliefs = [e for e in eng.log if e.type == EventType.BELIEF_UPDATED]
    assert beliefs, "expected God-view belief snapshots"
    # the belief snapshot carries the agent's plan and reads
    assert any(e.payload["belief"].get("plan") == "watch P1" for e in beliefs)


class ProseClient:
    """Returns plain prose, never JSON — simulates a weak model ignoring format."""
    def _send(self, messages, temperature=0.0, max_tokens=None):
        return "I think P3 is mafia: they dodged every question and only voted for quiet players."


def test_speech_is_salvaged_when_model_ignores_json():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=1, detective=1, doctor=1, citizen=3),
                     reaction_policy="off", challenge_policy="off", json_retries=0,
                     start_rotation="fixed", seed=1)
    rng = GameRandom(1)
    roles = [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.DOCTOR,
             Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]
    players = deal_players(cfg, rng, role_assignment=roles)
    eng = GameEngine(cfg, players, {}, rng=rng)
    eng.setup()
    agent = LLMAgent("p2", ProseClient(), cfg, n_players=7)
    view = build_player_view(eng.state, eng.log.events, "p2")
    resp = run(agent.decide(D.speak_request("turn", 110, 45), view))
    assert resp.data["speech"].strip()        # NOT silent
    assert "P3" in resp.data["speech"]          # salvaged the model's actual words


def test_llm_agent_notebook_builds_perception_and_facts():
    eng, _ = make_llm_engine()
    # run a single discussion day so agents speak and update notebooks
    eng.setup()
    run(eng._notify_game_start())
    run(eng.run_day(1))
    agent = eng.agents["p2"]
    # perception got recorded for day 1
    assert 1 in agent.nb.perception
    snap = agent.nb.snapshot({p.id: p.name for p in eng.state.players})
    assert "reads" in snap and "perception" in snap

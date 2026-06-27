from conftest import make_engine, run
from mafia import GameConfig, Role, RoleSpec
from mafia.enums import DecisionKind, EventType


def small_cfg(**kw):
    base = dict(roles=RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3),
                reaction_policy="off", challenge_policy="off")
    base.update(kw)
    return GameConfig(**base)


ROLES4 = [Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.GODFATHER]


def test_day1_has_no_voting_and_no_dawn():
    eng = make_engine(small_cfg(), ROLES4)
    eng.setup()
    run(eng.run_day(1))
    types = [e.type for e in eng.log]
    assert EventType.DAWN not in types
    assert EventType.ACCUSATION_VOTE not in types
    # everyone got a turn
    speeches = [e for e in eng.log if e.type == EventType.SPEECH]
    assert len(speeches) == 4


def test_no_challenges_on_day1():
    handlers = {1: {DecisionKind.WANT_CHALLENGE: lambda req, view: {"want": True}}}
    eng = make_engine(small_cfg(challenge_policy="all"), ROLES4, handlers)
    eng.setup()
    run(eng.run_day(1))
    # Day 1 allows reactions but NO challenges (DESIGN §2.3)
    assert not [e for e in eng.log if e.type == EventType.CHALLENGE_REQUESTED]
    assert not [e for e in eng.log if e.type == EventType.CHALLENGE_GRANTED]


def test_challenge_grant_inserts_challenger_before_speaker():
    # Day 2+: speaker p0 grants a challenge to p1; p1 wants it. challenge_policy=all skips gating.
    handlers = {
        1: {DecisionKind.WANT_CHALLENGE: lambda req, view: {"want": True}},
        0: {DecisionKind.CHOOSE_CHALLENGER: lambda req, view: {"choice": "p1"}},
    }
    eng = make_engine(small_cfg(challenge_policy="all"), ROLES4, handlers)
    eng.setup()
    run(eng.run_day(2))
    granted = [e for e in eng.log if e.type == EventType.CHALLENGE_GRANTED]
    assert granted and granted[0].payload["challenger"] == "p1"
    # the granted challenge speech (mode=challenge) precedes p0's own turn speech
    modes = [(e.payload["speaker"], e.payload["mode"]) for e in eng.log if e.type == EventType.SPEECH]
    assert ("p1", "challenge") in modes
    i_ch = modes.index(("p1", "challenge"))
    i_turn = modes.index(("p0", "turn"))
    assert i_ch < i_turn


def test_reactions_recorded_when_enabled():
    handlers = {2: {DecisionKind.REACT: lambda req, view: {"reaction": "down"}}}
    eng = make_engine(small_cfg(reaction_policy="all"), ROLES4, handlers)
    eng.setup()
    run(eng.run_day(1))
    reacts = [e for e in eng.log if e.type == EventType.REACTION]
    assert reacts
    assert all(e.payload["by"] == "p2" and e.payload["value"] == -1 for e in reacts)

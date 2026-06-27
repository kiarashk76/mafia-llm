from conftest import make_engine, run, vote_for
from mafia import GameConfig, Role, RoleSpec, Visibility
from mafia.enums import DecisionKind, EventType


def cfg4(**kw):
    base = dict(roles=RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3),
                reaction_policy="off", challenge_policy="off")
    base.update(kw)
    return GameConfig(**base)


# seat3 is the lone mafia so daytime lynches of citizens don't end the game
ROLES4 = [Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.GODFATHER]


def all_vote(pids, seats=(0, 1, 2, 3)):
    return {s: {DecisionKind.ACCUSATION_VOTE: vote_for(*pids),
                DecisionKind.FINAL_VOTE: vote_for(*pids)} for s in seats}


def test_unanimous_accusation_then_lynch():
    eng = make_engine(cfg4(), ROLES4, all_vote(["p1"]))
    eng.setup()
    run(eng.run_day(2))
    acc = [e for e in eng.log if e.type == EventType.ACCUSATION_RESULT][0]
    assert acc.payload["to_defense"] == ["p1"]  # 4 votes >= M(2)
    fin = [e for e in eng.log if e.type == EventType.FINAL_RESULT][0]
    assert fin.payload["eliminated"] == ["p1"]
    assert eng.state.by_id("p1").alive is False


def test_no_majority_means_no_defense():
    # only p0 accuses p1 -> 1 vote < M(2)
    handlers = {0: {DecisionKind.ACCUSATION_VOTE: vote_for("p1")}}
    eng = make_engine(cfg4(), ROLES4, handlers)
    eng.setup()
    run(eng.run_day(2))
    acc = [e for e in eng.log if e.type == EventType.ACCUSATION_RESULT][0]
    assert acc.payload["to_defense"] == []
    assert all(p.alive for p in eng.state.players)


def test_final_tie_broken_by_defense_history():
    # p1 and p2 tie at the top; pre-seed p1 with an extra past defense -> p1 dies.
    eng = make_engine(cfg4(), ROLES4, all_vote(["p1", "p2"]))
    eng.setup()
    eng.log.emit(EventType.DEFENSE, Visibility.PUBLIC, "p1",
                 {"speaker": "p1", "mode": "defense", "text": "earlier defense"})
    eliminated = run(eng._run_final_vote(2, ["p1", "p2"]))
    assert eliminated == ["p1"]
    fin = [e for e in eng.log if e.type == EventType.FINAL_RESULT][-1]
    assert fin.payload["tie_break"]["rule"] == "defense_history"


def test_votes_are_simultaneous_no_peeking():
    # At the moment any agent casts its accusation vote, it must see ZERO votes
    # from the current round (votes are collected concurrently, revealed after).
    seen_during_vote = []

    def recording_vote(req, view):
        same_round = sum(len(v) for v in view.tables.accusation_votes.get(view.day, {}).values())
        seen_during_vote.append(same_round)
        return {"votes": ["p1"]}

    handlers = {s: {DecisionKind.ACCUSATION_VOTE: recording_vote} for s in range(4)}
    eng = make_engine(cfg4(), ROLES4, handlers)
    eng.setup()
    run(eng.run_day(2))

    assert len(seen_during_vote) == 4               # all four voted
    assert all(n == 0 for n in seen_during_vote)     # nobody saw another's current-round vote
    # yet the votes WERE tallied afterward
    acc = [e for e in eng.log if e.type == EventType.ACCUSATION_RESULT][0]
    assert acc.payload["to_defense"] == ["p1"]


def test_final_tie_equal_history_no_elimination():
    eng = make_engine(cfg4(), ROLES4, all_vote(["p1", "p2"]))
    eng.setup()
    # both have equal (zero) prior defenses -> nobody dies
    eliminated = run(eng._run_final_vote(2, ["p1", "p2"]))
    assert eliminated == []

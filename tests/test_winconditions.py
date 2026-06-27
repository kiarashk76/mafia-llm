from conftest import make_engine, run, vote_for
from mafia import GameConfig, Role, RoleSpec, Side
from mafia.enums import DecisionKind


def cfg(roles, **kw):
    base = dict(roles=roles, reaction_policy="off", challenge_policy="off")
    base.update(kw)
    return GameConfig(**base)


def all_seats_vote(pid, n):
    return {s: {DecisionKind.ACCUSATION_VOTE: vote_for(pid),
                DecisionKind.FINAL_VOTE: vote_for(pid)} for s in range(n)}


def test_citizens_win_when_last_mafia_lynched():
    roles = [Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.GODFATHER]  # lone mafia = p3
    eng = make_engine(cfg(RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3)),
                      roles, all_seats_vote("p3", 4))
    eng.setup()
    run(eng.run_day(2))
    assert eng.state.by_id("p3").alive is False
    assert eng.state.winner is Side.CITIZEN


def test_mafia_win_declared_at_dawn_on_parity():
    roles = [Role.GODFATHER, Role.MAFIA, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]
    eng = make_engine(cfg(RoleSpec(godfather=1, mafia=1, detective=0, doctor=0, citizen=3)), roles)
    eng.setup()
    assert eng._check_win_dawn() is False          # 2 mafia vs 3 citizens
    eng._kill("p2", cause="kill")                  # a citizen dies in the night
    assert eng._check_win_dawn() is True           # 2 vs 2 -> mafia
    assert eng.state.winner is Side.MAFIA


def test_mafia_win_not_declared_midday_after_lynch():
    # lynch brings parity (2 mafia vs 2 citizens) but mafia-win is dawn-only
    roles = [Role.GODFATHER, Role.MAFIA, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]
    eng = make_engine(cfg(RoleSpec(godfather=1, mafia=1, detective=0, doctor=0, citizen=3)),
                      roles, all_seats_vote("p2", 5))
    eng.setup()
    run(eng.run_day(2))
    assert eng.state.by_id("p2").alive is False
    assert eng.state.living_mafia_count() == 2 and eng.state.living_citizen_count() == 2
    assert eng.state.winner is None                # deferred to next dawn

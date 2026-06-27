"""End-to-end: a full all-scripted game runs to a clean finish."""

from conftest import make_engine, run
from mafia import GameConfig, Role, RoleSpec, Side
from mafia.enums import EventType

# p0 = Godfather at seat 0 so it's never the mafia's (citizen) kill target and the
# default doctor (saves the lowest living seat = p0) never blocks the kill -> the
# game advances to a deterministic mafia win.
ROLES10 = [Role.GODFATHER, Role.MAFIA, Role.MAFIA, Role.DETECTIVE, Role.DOCTOR,
           Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]


def test_full_all_scripted_game_finishes():
    cfg = GameConfig(roles=RoleSpec(), reaction_policy="off", challenge_policy="off",
                     start_rotation="fixed", seed=7)
    eng = make_engine(cfg, ROLES10)
    winner = run(eng.run())
    assert winner is Side.MAFIA
    assert eng.state.winner is Side.MAFIA
    # the game emitted a GAME_OVER with a full role reveal
    over = [e for e in eng.log if e.type == EventType.GAME_OVER]
    assert over and over[-1].payload["winner"] == "mafia"
    assert len(over[-1].payload["final_roles"]) == 10
    # dawn reports never reveal individual sides, only cumulative counts
    for e in eng.log:
        if e.type == EventType.DAWN:
            assert set(e.payload.keys()) >= {"mafia_out", "citizen_out", "night_victims"}


def test_event_log_serializes_to_jsonl():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=1, detective=1, doctor=1, citizen=3),
                     reaction_policy="off", challenge_policy="off", start_rotation="fixed", seed=3)
    eng = make_engine(cfg, [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.DOCTOR,
                            Role.CITIZEN, Role.CITIZEN, Role.CITIZEN])
    run(eng.run())
    jsonl = eng.log.to_jsonl()
    assert jsonl.count("\n") >= 10  # a real game produced many events

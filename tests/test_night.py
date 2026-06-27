from conftest import make_engine, run
from mafia import GameConfig, Role, RoleSpec
from mafia.enums import DecisionKind


def night_cfg(roles, **kw):
    base = dict(roles=roles, reaction_policy="off", challenge_policy="off")
    base.update(kw)
    return GameConfig(**base)


def propose(pid):
    return {DecisionKind.MAFIA_DELIBERATE: lambda req, view: {"proposed_target": pid, "to_team": ""},
            DecisionKind.HEAD_MAFIA_DECIDE: lambda req, view: {"final_target": pid}}


def test_mafia_kill_resolves():
    roles = [Role.GODFATHER, Role.MAFIA, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]
    cfg = night_cfg(RoleSpec(godfather=1, mafia=1, detective=0, doctor=0, citizen=3))
    eng = make_engine(cfg, roles, {0: propose("p2"), 1: propose("p2")})
    eng.setup()
    run(eng.run_night(2))
    assert eng.state.by_id("p2").alive is False
    assert eng.state.pending_dawn.victims == ["p2"]


def test_doctor_save_prevents_kill():
    roles = [Role.GODFATHER, Role.MAFIA, Role.DOCTOR, Role.CITIZEN, Role.CITIZEN]
    cfg = night_cfg(RoleSpec(godfather=1, mafia=1, detective=0, doctor=1, citizen=2))
    handlers = {0: propose("p3"), 1: propose("p3"),
                2: {DecisionKind.DOCTOR_SAVE: lambda req, view: {"target": "p3"}}}
    eng = make_engine(cfg, roles, handlers)
    eng.setup()
    run(eng.run_night(2))
    assert eng.state.by_id("p3").alive is True
    assert eng.state.pending_dawn.victims == []
    assert eng.state.pending_dawn.saved is True


def test_detective_godfather_reads_innocent_simple_mafia_reads_guilty():
    roles = [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.CITIZEN, Role.CITIZEN]
    cfg = night_cfg(RoleSpec(godfather=1, mafia=1, detective=1, doctor=0, citizen=2))
    # detective (p2) investigates the godfather (p0)
    eng = make_engine(cfg, roles,
                      {2: {DecisionKind.DETECTIVE_QUERY: lambda req, view: {"target": "p0"}}})
    eng.setup()
    run(eng._detective_phase(2))
    assert eng.state.detective_results[2] == ("p0", False)  # godfather reads innocent

    # a fresh game: investigate the simple mafia (p1) -> guilty
    eng2 = make_engine(cfg, roles,
                       {2: {DecisionKind.DETECTIVE_QUERY: lambda req, view: {"target": "p1"}}})
    eng2.setup()
    run(eng2._detective_phase(2))
    assert eng2.state.detective_results[2] == ("p1", True)


def test_head_mafia_succession_and_promoted_reads_guilty():
    roles = [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.CITIZEN, Role.CITIZEN]
    cfg = night_cfg(RoleSpec(godfather=1, mafia=1, detective=1, doctor=0, citizen=2))
    eng = make_engine(cfg, roles,
                      {2: {DecisionKind.DETECTIVE_QUERY: lambda req, view: {"target": "p1"}}})
    eng.setup()
    assert eng.state.head_mafia_id == "p0"
    eng._kill("p0", cause="lynch")          # godfather dies
    assert eng.state.head_mafia_id == "p1"  # simple mafia promoted to head
    # the promoted head still reads guilty to the detective (invisibility didn't transfer)
    run(eng._detective_phase(2))
    assert eng.state.detective_results[2] == ("p1", True)

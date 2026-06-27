"""Deterministic side-count deductions fed to agents (DESIGN §2.8)."""

from conftest import make_engine
from mafia import GameConfig, Role, RoleSpec, Visibility
from mafia.enums import EventType
from mafia.views import deduce_sides

CFG = GameConfig(roles=RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3))
ROLES = [Role.GODFATHER, Role.CITIZEN, Role.CITIZEN, Role.CITIZEN]  # p0 = the mafia


def emit_scenario(eng, lynch_id, mafia_out, citizen_out, night_victim):
    L = eng.log
    L.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine", {"phase": "day_discussion", "day": 2})
    L.emit(EventType.FINAL_RESULT, Visibility.PUBLIC, "engine", {"eliminated": [lynch_id], "tally": {}, "threshold": 2})
    L.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine", {"phase": "night", "day": 2})
    L.emit(EventType.PHASE_CHANGED, Visibility.PUBLIC, "engine", {"phase": "day_discussion", "day": 3})
    L.emit(EventType.DAWN, Visibility.PUBLIC, "engine",
           {"day": 3, "night_victims": [night_victim], "saved": False,
            "mafia_out": mafia_out, "citizen_out": citizen_out})


def test_lynched_mafia_is_deduced():
    eng = make_engine(CFG, ROLES)
    eng.setup()
    emit_scenario(eng, lynch_id="p0", mafia_out=1, citizen_out=1, night_victim="p1")
    ded = deduce_sides(eng.log.events, eng.state)
    assert any("P0" in d and "MAFIA" in d for d in ded)         # lynch removed a mafia
    assert any("P1" in d and "CITIZEN" in d for d in ded)        # night victim is a citizen


def test_lynched_citizen_is_deduced():
    eng = make_engine(CFG, ROLES)
    eng.setup()
    emit_scenario(eng, lynch_id="p1", mafia_out=0, citizen_out=2, night_victim="p2")
    ded = deduce_sides(eng.log.events, eng.state)
    assert any("P1" in d and "CITIZEN" in d for d in ded)        # mafia_out didn't rise -> citizen
    assert any("P2" in d and "CITIZEN" in d for d in ded)

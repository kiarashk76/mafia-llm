import pytest

from conftest import make_engine
from mafia import GameConfig, GameRandom, Role, RoleSpec, deal_players


def test_roster_validation_rejects_mafia_majority():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=3, detective=0, doctor=0, citizen=2))
    with pytest.raises(ValueError):
        cfg.validate()


def test_default_roster_counts():
    cfg = GameConfig()
    assert cfg.roles.total == 10
    assert cfg.roles.mafia_count == 3
    assert cfg.roles.citizen_count == 7


def test_deal_is_seeded_and_reproducible():
    cfg = GameConfig(seed=42)
    a = deal_players(cfg, GameRandom(42))
    b = deal_players(cfg, GameRandom(42))
    assert [p.role for p in a] == [p.role for p in b]
    # full roster dealt
    roles = sorted(p.role.value for p in a)
    assert roles.count("godfather") == 1
    assert roles.count("mafia") == 2


def test_majority_floor_half():
    cfg = GameConfig()
    assert cfg.majority(10) == 5
    assert cfg.majority(9) == 4
    assert cfg.majority(7) == 3


def test_majority_floor_half_plus_one_variant():
    cfg = GameConfig(majority_rule="floor_half_plus_one")
    assert cfg.majority(10) == 6
    assert cfg.majority(9) == 5


def test_head_mafia_is_godfather_at_setup():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=1, detective=1, doctor=0, citizen=2))
    eng = make_engine(cfg, [Role.GODFATHER, Role.MAFIA, Role.DETECTIVE, Role.CITIZEN, Role.CITIZEN])
    eng.setup()
    assert eng.state.head_mafia_id == "p0"  # the godfather seat

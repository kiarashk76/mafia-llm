from conftest import make_engine
from mafia import GameConfig, Role, RoleSpec
from mafia.enums import EventType
from mafia.violations import detect_role_claim


def test_detector_catches_direct_claims():
    assert detect_role_claim("Honestly, I am the detective.") == "detective"
    assert detect_role_claim("As the doctor, I saved someone.") == "doctor"
    assert detect_role_claim("I'm a citizen, nothing special") == "citizen"


def test_detector_ignores_denials_and_third_person():
    assert detect_role_claim("I'm not the doctor, I swear") is None
    assert detect_role_claim("I think Bob is the cop") is None
    assert detect_role_claim("You are clearly the godfather") is None
    assert detect_role_claim("Let's vote out the mafia") is None


def test_detector_persian_claim():
    assert detect_role_claim("من کاراگاهم و دیشب تست گرفتم") == "کاراگاه"


def test_two_strike_kick():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3))
    eng = make_engine(cfg, [Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.GODFATHER])
    eng.setup()
    p0 = eng.state.by_id("p0")

    assert eng._enforce_role_claim(p0, "Trust me, I am the doctor.") is False  # strike 1
    assert p0.strikes == 1 and p0.alive is True

    assert eng._enforce_role_claim(p0, "Look, I'm the detective for real.") is True  # kicked
    assert p0.strikes == 2 and p0.alive is False

    kicks = [e for e in eng.log if e.type == EventType.PLAYER_KICKED]
    assert kicks and kicks[0].payload["player"] == "p0"


def test_benign_speech_no_strike():
    cfg = GameConfig(roles=RoleSpec(godfather=1, mafia=0, detective=0, doctor=0, citizen=3))
    eng = make_engine(cfg, [Role.CITIZEN, Role.CITIZEN, Role.CITIZEN, Role.GODFATHER])
    eng.setup()
    p0 = eng.state.by_id("p0")
    assert eng._enforce_role_claim(p0, "Bob keeps dodging questions, I suspect him.") is False
    assert p0.strikes == 0

"""Fidelity tests for the ported MafiaNote facts engine."""

from mafia.facts import (DayRecord, FactCategory, FactTone, compute_facts,
                         priority_of, tone_of, top_facts)

NAMES = {"A": "Alice", "B": "Bob", "C": "Carol", "D": "Dan"}
PIDS = ["A", "B", "C", "D"]


def cats(facts):
    return {f.category for f in facts}


def test_basic_and_group_facts():
    day = DayRecord(
        day=1,
        targets={"A": ["B"], "B": ["A"], "C": ["B"], "D": ["B"]},
        covers={"A": ["B"]},                      # A covers AND targets B -> contradiction
        first_votes={"A": ["B"], "C": ["B"]},
        second_votes={},
    )
    facts = compute_facts(PIDS, [day], NAMES)
    c = cats(facts)
    assert FactCategory.MOST_TARGETED in c          # B accused by A,C,D
    assert FactCategory.MUTUAL_TARGET in c          # A<->B
    assert FactCategory.VOTED_OWN_TARGET in c       # A targeted B and voted B
    assert FactCategory.COVERED_OWN_TARGET in c     # A covered+targeted B


def test_temporal_covered_then_targeted():
    d1 = DayRecord(day=1, covers={"A": ["B"]})
    d2 = DayRecord(day=2, targets={"A": ["B"]})
    facts = compute_facts(PIDS, [d1, d2], NAMES)
    assert FactCategory.COVERED_THEN_TARGETED in cats(facts)


def test_accusation_triangle_motif():
    day = DayRecord(day=1, targets={"A": ["B"], "B": ["C"], "C": ["A"]})
    facts = compute_facts(PIDS, [day], NAMES)
    assert FactCategory.ACCUSATION_TRIANGLE in cats(facts)


def test_hidden_pair_across_days():
    # A and B never clash and vote identically on 2 days
    d1 = DayRecord(day=1, first_votes={"A": ["C"], "B": ["C"]})
    d2 = DayRecord(day=2, first_votes={"A": ["D"], "B": ["D"]})
    facts = compute_facts(PIDS, [d1, d2], NAMES)
    assert FactCategory.HIDDEN_PAIR in cats(facts)


def test_tone_priority_and_topfacts():
    assert tone_of(FactCategory.CONSISTENT_TARGET) is FactTone.PATTERN
    assert tone_of(FactCategory.ACCUSATION_TRIANGLE) is FactTone.INTERPRETIVE
    # frequently-together escalates with strength
    assert priority_of(FactCategory.FREQUENTLY_VOTE_TOGETHER, strength=5) > \
        priority_of(FactCategory.FREQUENTLY_VOTE_TOGETHER, strength=1)
    day = DayRecord(day=1, targets={"A": ["B"], "C": ["B"], "D": ["B"]},
                    first_votes={"A": ["B"], "C": ["B"], "D": ["B"]})
    facts = compute_facts(PIDS, [day], NAMES)
    ranked = top_facts(facts, limit=5)
    assert len(ranked) <= 5
    assert ranked == sorted(ranked, key=lambda f: (-int(f.priority), f.day))

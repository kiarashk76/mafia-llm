"""Deductive 'facts' engine — a faithful Python port of MafiaNote/Facts.swift.

Treats the game as a SIGNED TEMPORAL DIRECTED GRAPH:
    accuse (target) = negative edge   ·   cover (defend) = positive edge
and derives ~40 categorized facts across four layers:
    Layer 1  basic        — per-player events
    Layer 2  relationship — between two players
    Layer 3  group        — table-wide trends
    Layer 4  graph         — recurring shapes in the accuse/cover graph

Tone: objective / pattern / interpretive (a *hint*, never proof of guilt).

In this codebase the engine is run PER AGENT: the targets/covers come from that
agent's OWN subjective per-day perception (its notebook), while first/second
votes are the OBJECTIVE record. Different agents therefore see different facts.
LLM agents feed the high-priority facts into their reasoning (DESIGN §7).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Callable, Dict, List, Optional, Set, Tuple


class FactTone(Enum):
    OBJECTIVE = "objective"
    PATTERN = "pattern"
    INTERPRETIVE = "interpretive"


class FactPriority(IntEnum):
    LOW = 0
    MEDIUM = 1
    HIGH = 2
    CRITICAL = 3


class FactLayer(Enum):
    BASIC = "basic"
    RELATIONSHIP = "relationship"
    GROUP = "group"
    GRAPH = "graph"


class FactCategory(Enum):
    # Layer 1 — basic (accusation / vote)
    VOTED_OWN_TARGET = "votedOwnTarget"
    DID_NOT_VOTE_TARGET = "didNotVoteTarget"
    VOTED_WITHOUT_ACCUSING = "votedWithoutAccusing"
    CHANGED_VOTE = "changedVote"
    LONE_VOTE = "loneVote"
    JOINED_MAJORITY = "joinedMajority"
    CONSISTENT_TARGET = "consistentTarget"
    RETURNED_TO_TARGET = "returnedToTarget"
    CHANGED_TARGET_FREQUENTLY = "changedTargetFrequently"
    # Layer 1 — basic (cover)
    COVERED_OWN_TARGET = "coveredOwnTarget"
    COVERED_THEN_VOTED = "coveredThenVoted"
    CONSISTENT_COVER = "consistentCover"
    COVERED_THEN_TARGETED = "coveredThenTargeted"
    TARGETED_THEN_COVERED = "targetedThenCovered"
    # Layer 2 — relationship (accusation / vote)
    MUTUAL_TARGET = "mutualTarget"
    MUTUAL_VOTE = "mutualVote"
    SAME_VOTE = "sameVote"
    FREQUENTLY_VOTE_TOGETHER = "frequentlyVoteTogether"
    FREQUENTLY_TARGET_TOGETHER = "frequentlyTargetTogether"
    ONE_SIDED = "oneSided"
    REVENGE_TARGET = "revengeTarget"
    ACCUSED_NEVER_VOTED = "accusedNeverVoted"
    # Layer 2 — relationship (cover)
    MUTUAL_COVER = "mutualCover"
    ONE_WAY_COVER = "oneWayCover"
    COVERED_SOMEONE_WHO_TARGETS_YOU = "coveredSomeoneWhoTargetsYou"
    TARGETED_SOMEONE_WHO_COVERS_YOU = "targetedSomeoneWhoCoversYou"
    FREQUENTLY_COVER_TOGETHER = "frequentlyCoverTogether"
    # Layer 3 — group
    MOST_TARGETED = "mostTargeted"
    MOST_VOTED = "mostVoted"
    BANDWAGON = "bandwagon"
    MOST_COVERED = "mostCovered"
    COVERED_HEAVILY_ACCUSED = "coveredHeavilyAccused"
    TARGETED_HEAVILY_COVERED = "targetedHeavilyCovered"
    # Layer 4 — graph motifs
    CHAIN_LINK = "chainLink"
    ACCUSATION_TRIANGLE = "accusationTriangle"
    TARGETS_FELLOW_ACCUSER = "targetsFellowAccuser"
    ATTACKING_THE_LEADER = "attackingTheLeader"
    HIDDEN_PAIR = "hiddenPair"
    MIRROR_PLAYERS = "mirrorPlayers"
    COVER_CHAIN = "coverChain"
    COVER_TRIANGLE = "coverTriangle"
    OPPOSITE_READS = "oppositeReads"


C = FactCategory
P = FactPriority

_LAYER = {
    **{c: FactLayer.BASIC for c in [
        C.VOTED_OWN_TARGET, C.DID_NOT_VOTE_TARGET, C.VOTED_WITHOUT_ACCUSING, C.CHANGED_VOTE,
        C.LONE_VOTE, C.JOINED_MAJORITY, C.CONSISTENT_TARGET, C.RETURNED_TO_TARGET,
        C.CHANGED_TARGET_FREQUENTLY, C.COVERED_OWN_TARGET, C.COVERED_THEN_VOTED,
        C.CONSISTENT_COVER, C.COVERED_THEN_TARGETED, C.TARGETED_THEN_COVERED]},
    **{c: FactLayer.RELATIONSHIP for c in [
        C.MUTUAL_TARGET, C.MUTUAL_VOTE, C.SAME_VOTE, C.FREQUENTLY_VOTE_TOGETHER,
        C.FREQUENTLY_TARGET_TOGETHER, C.ONE_SIDED, C.REVENGE_TARGET, C.ACCUSED_NEVER_VOTED,
        C.MUTUAL_COVER, C.ONE_WAY_COVER, C.COVERED_SOMEONE_WHO_TARGETS_YOU,
        C.TARGETED_SOMEONE_WHO_COVERS_YOU, C.FREQUENTLY_COVER_TOGETHER]},
    **{c: FactLayer.GROUP for c in [
        C.MOST_TARGETED, C.MOST_VOTED, C.BANDWAGON, C.MOST_COVERED,
        C.COVERED_HEAVILY_ACCUSED, C.TARGETED_HEAVILY_COVERED]},
    **{c: FactLayer.GRAPH for c in [
        C.CHAIN_LINK, C.ACCUSATION_TRIANGLE, C.TARGETS_FELLOW_ACCUSER, C.ATTACKING_THE_LEADER,
        C.HIDDEN_PAIR, C.MIRROR_PLAYERS, C.COVER_CHAIN, C.COVER_TRIANGLE, C.OPPOSITE_READS]},
}

_PATTERN = {C.CONSISTENT_TARGET, C.RETURNED_TO_TARGET, C.CHANGED_TARGET_FREQUENTLY,
            C.FREQUENTLY_VOTE_TOGETHER, C.FREQUENTLY_TARGET_TOGETHER,
            C.CONSISTENT_COVER, C.FREQUENTLY_COVER_TOGETHER}
_INTERPRETIVE = {C.ONE_SIDED, C.REVENGE_TARGET, C.ACCUSED_NEVER_VOTED, C.CHAIN_LINK,
                 C.ACCUSATION_TRIANGLE, C.TARGETS_FELLOW_ACCUSER, C.ATTACKING_THE_LEADER,
                 C.HIDDEN_PAIR, C.MIRROR_PLAYERS, C.COVERED_THEN_TARGETED, C.TARGETED_THEN_COVERED,
                 C.ONE_WAY_COVER, C.COVERED_SOMEONE_WHO_TARGETS_YOU, C.TARGETED_SOMEONE_WHO_COVERS_YOU,
                 C.COVERED_HEAVILY_ACCUSED, C.TARGETED_HEAVILY_COVERED, C.COVER_CHAIN,
                 C.COVER_TRIANGLE, C.OPPOSITE_READS}

_BASE_PRIORITY = {
    **{c: P.CRITICAL for c in [C.DID_NOT_VOTE_TARGET, C.VOTED_WITHOUT_ACCUSING,
                               C.COVERED_OWN_TARGET, C.COVERED_THEN_VOTED, C.MOST_VOTED]},
    **{c: P.HIGH for c in [C.CHANGED_VOTE, C.CONSISTENT_TARGET, C.CONSISTENT_COVER,
                           C.FREQUENTLY_VOTE_TOGETHER, C.FREQUENTLY_TARGET_TOGETHER,
                           C.FREQUENTLY_COVER_TOGETHER, C.ONE_SIDED, C.ACCUSED_NEVER_VOTED,
                           C.MUTUAL_COVER, C.MOST_TARGETED, C.BANDWAGON, C.MOST_COVERED,
                           C.HIDDEN_PAIR]},
    **{c: P.MEDIUM for c in [C.VOTED_OWN_TARGET, C.LONE_VOTE, C.RETURNED_TO_TARGET,
                             C.CHANGED_TARGET_FREQUENTLY, C.COVERED_THEN_TARGETED,
                             C.TARGETED_THEN_COVERED, C.MUTUAL_TARGET, C.MUTUAL_VOTE,
                             C.ONE_WAY_COVER, C.COVERED_SOMEONE_WHO_TARGETS_YOU,
                             C.TARGETED_SOMEONE_WHO_COVERS_YOU, C.COVERED_HEAVILY_ACCUSED,
                             C.TARGETED_HEAVILY_COVERED, C.ATTACKING_THE_LEADER,
                             C.MIRROR_PLAYERS, C.OPPOSITE_READS]},
    **{c: P.LOW for c in [C.JOINED_MAJORITY, C.SAME_VOTE, C.REVENGE_TARGET, C.CHAIN_LINK,
                          C.ACCUSATION_TRIANGLE, C.TARGETS_FELLOW_ACCUSER, C.COVER_CHAIN,
                          C.COVER_TRIANGLE]},
}

_TITLE = {
    C.VOTED_OWN_TARGET: "Voted own target", C.DID_NOT_VOTE_TARGET: "Didn't vote own target",
    C.VOTED_WITHOUT_ACCUSING: "Voted without accusing", C.CHANGED_VOTE: "Changed vote after defense",
    C.LONE_VOTE: "Lone vote", C.JOINED_MAJORITY: "Joined majority vote",
    C.CONSISTENT_TARGET: "Consistently same target", C.RETURNED_TO_TARGET: "Returned to previous target",
    C.CHANGED_TARGET_FREQUENTLY: "Changed target frequently", C.COVERED_OWN_TARGET: "Covered own target",
    C.COVERED_THEN_VOTED: "Covered then voted", C.CONSISTENT_COVER: "Consistently covers same player",
    C.COVERED_THEN_TARGETED: "Covered then targeted", C.TARGETED_THEN_COVERED: "Targeted then covered",
    C.MUTUAL_TARGET: "Mutual target", C.MUTUAL_VOTE: "Mutual vote", C.SAME_VOTE: "Same vote",
    C.FREQUENTLY_VOTE_TOGETHER: "Frequently vote together",
    C.FREQUENTLY_TARGET_TOGETHER: "Frequently target together", C.ONE_SIDED: "One-sided attack",
    C.REVENGE_TARGET: "Revenge target", C.ACCUSED_NEVER_VOTED: "Accused but never voted",
    C.MUTUAL_COVER: "Mutual cover", C.ONE_WAY_COVER: "One-way cover",
    C.COVERED_SOMEONE_WHO_TARGETS_YOU: "Covered someone who accuses them",
    C.TARGETED_SOMEONE_WHO_COVERS_YOU: "Accused someone who defends them",
    C.FREQUENTLY_COVER_TOGETHER: "Frequently cover together", C.MOST_TARGETED: "Most targeted player",
    C.MOST_VOTED: "Most voted player", C.BANDWAGON: "Bandwagon", C.MOST_COVERED: "Most covered player",
    C.COVERED_HEAVILY_ACCUSED: "Defended the most-accused",
    C.TARGETED_HEAVILY_COVERED: "Attacked the table's favourite",
    C.CHAIN_LINK: "Targets someone's target", C.ACCUSATION_TRIANGLE: "Accusation triangle",
    C.TARGETS_FELLOW_ACCUSER: "Targets a fellow accuser", C.ATTACKING_THE_LEADER: "Attacking the leader",
    C.HIDDEN_PAIR: "Hidden pair", C.MIRROR_PLAYERS: "Mirror players",
    C.COVER_CHAIN: "Covers someone's cover", C.COVER_TRIANGLE: "Defense triangle",
    C.OPPOSITE_READS: "Opposite reads",
}


def tone_of(c: FactCategory) -> FactTone:
    if c in _PATTERN:
        return FactTone.PATTERN
    if c in _INTERPRETIVE:
        return FactTone.INTERPRETIVE
    return FactTone.OBJECTIVE


def priority_of(c: FactCategory, strength: int = 0) -> FactPriority:
    if c in (C.FREQUENTLY_VOTE_TOGETHER, C.FREQUENTLY_TARGET_TOGETHER, C.FREQUENTLY_COVER_TOGETHER):
        return P.CRITICAL if strength >= 5 else (P.HIGH if strength >= 3 else P.MEDIUM)
    if c in (C.CONSISTENT_TARGET, C.CONSISTENT_COVER):
        return P.CRITICAL if strength >= 6 else (P.HIGH if strength >= 3 else P.MEDIUM)
    if c == C.BANDWAGON:
        return P.CRITICAL if strength >= 7 else (P.HIGH if strength >= 4 else P.MEDIUM)
    if c in (C.ONE_SIDED, C.ONE_WAY_COVER, C.ACCUSED_NEVER_VOTED, C.MOST_TARGETED, C.MOST_COVERED):
        return P.CRITICAL if strength >= 5 else _BASE_PRIORITY[c]
    return _BASE_PRIORITY[c]


@dataclass
class DayRecord:
    day: int
    targets: Dict[str, List[str]] = field(default_factory=dict)       # speaker -> accused
    covers: Dict[str, List[str]] = field(default_factory=dict)        # speaker -> defended
    first_votes: Dict[str, List[str]] = field(default_factory=dict)   # voter -> accusation-round
    second_votes: Dict[str, List[str]] = field(default_factory=dict)  # voter -> final-round
    has_second_round: bool = False
    eliminated: Optional[str] = None


@dataclass
class DetectedFact:
    category: FactCategory
    day: int
    subject: str
    players: List[str]
    body: str
    strength: int = 0

    @property
    def tone(self) -> FactTone:
        return tone_of(self.category)

    @property
    def priority(self) -> FactPriority:
        return priority_of(self.category, self.strength)

    @property
    def title(self) -> str:
        return _TITLE[self.category]

    def to_text(self, name_of: Callable[[str], str]) -> str:
        who = name_of(self.subject)
        return f"[{self.priority.name}/{self.tone.value}] {self.title}: {who} {self.body}"


def tally(votes: Dict[str, List[str]]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for lst in votes.values():
        for tgt in lst:
            counts[tgt] = counts.get(tgt, 0) + 1
    return counts


def _ordinal(n: int) -> str:
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, f"{n}th")


def compute_facts(player_ids: List[str], days: List[DayRecord],
                  names: Optional[Dict[str, str]] = None,
                  enabled: Optional[Set[FactCategory]] = None) -> List[DetectedFact]:
    """Run the full deductive engine. `player_ids` in any stable order; `days`
    chronological. `names` maps id->display name (defaults to id). `enabled`
    restricts categories (None = all)."""
    if not player_ids or not days:
        return []
    names = names or {}
    enabled = set(FactCategory) if enabled is None else enabled
    days = sorted(days, key=lambda d: d.day)
    last_day = days[-1].day

    def nm(i: str) -> str:
        return names.get(i, i)

    def nms(ids) -> str:
        return ", ".join(nm(i) for i in ids)

    def tgt(d: DayRecord, p: str) -> List[str]:
        return [x for x in d.targets.get(p, []) if x != p]

    def cov(d: DayRecord, p: str) -> List[str]:
        return [x for x in d.covers.get(p, []) if x != p]

    def v1(d: DayRecord, p: str) -> List[str]:
        return [x for x in d.first_votes.get(p, []) if x != p]

    def v2(d: DayRecord, p: str) -> List[str]:
        return [x for x in d.second_votes.get(p, []) if x != p]

    def allv(d: DayRecord, p: str) -> Set[str]:
        return set(v1(d, p)) | set(v2(d, p))

    def on(c: FactCategory) -> bool:
        return c in enabled

    def pair_key(a: str, b: str) -> str:
        return f"{a}|{b}" if a < b else f"{b}|{a}"

    facts: List[DetectedFact] = []

    def add(c, day, subject, players, body, strength=0):
        if on(c):
            facts.append(DetectedFact(c, day, subject, list(players), body, strength))

    target_days: Dict[str, Dict[str, List[int]]] = {}
    cover_days: Dict[str, Dict[str, List[int]]] = {}
    vote_together: Dict[str, int] = {}
    target_together: Dict[str, int] = {}
    cover_together: Dict[str, int] = {}
    first_targeted_day: Dict[str, int] = {}

    for d in days:
        dn = d.day
        accused_count: Dict[str, int] = {}
        covered_count: Dict[str, int] = {}
        for p in player_ids:
            for c in tgt(d, p):
                accused_count[c] = accused_count.get(c, 0) + 1
            for c in cov(d, p):
                covered_count[c] = covered_count.get(c, 0) + 1
        leader_max = max(accused_count.values(), default=0)
        leaders = {k for k, v in accused_count.items() if v == leader_max and leader_max >= 2}
        cover_max = max(covered_count.values(), default=0)
        cover_leaders = {k for k, v in covered_count.items() if v == cover_max and cover_max >= 2}

        # ---- per-player ----
        for p in player_ids:
            t, cv = tgt(d, p), cov(d, p)
            a1, a2 = v1(d, p), v2(d, p)
            votes = allv(d, p)

            if t and votes:
                overlap = set(t) & votes
                if not overlap:
                    add(C.DID_NOT_VOTE_TARGET, dn, p, [p],
                        f"didn't vote their own suspect — accused {nms(t)}, voted {nms(votes)}")
                else:
                    add(C.VOTED_OWN_TARGET, dn, p, [p], f"voted their own suspect {nms(overlap)}")
                    extra = votes - set(t)
                    if extra:
                        add(C.VOTED_WITHOUT_ACCUSING, dn, p, [p],
                            f"also voted {nms(extra)} without accusing them")
            elif not t and votes:
                add(C.VOTED_WITHOUT_ACCUSING, dn, p, [p],
                    f"voted {nms(votes)} without naming a suspect")

            cov_set = set(cv)
            both = cov_set & set(t)
            if both:
                add(C.COVERED_OWN_TARGET, dn, p, [p],
                    f"defended AND accused {nms(both)} the same day")
            cvv = cov_set & votes
            if cvv:
                add(C.COVERED_THEN_VOTED, dn, p, [p],
                    f"defended {nms(cvv)} in their speech, then voted them")

            if a1 and a2 and set(a1) != set(a2):
                add(C.CHANGED_VOTE, dn, p, [p], f"changed vote from {nms(a1)} to {nms(a2)}")

            if on(C.LONE_VOTE):
                seen: Set[str] = set()
                for votes_arr, all_dict in [(a1, d.first_votes), (a2, d.second_votes)]:
                    voters = sum(1 for x in all_dict.values() if x)
                    if voters < 2:
                        continue
                    counts = tally(all_dict)
                    for x in votes_arr:
                        if counts.get(x) == 1 and x not in seen:
                            seen.add(x)
                            add(C.LONE_VOTE, dn, p, [p], f"cast the only vote against {nm(x)}")

            for x in t:
                prior_cov = [y for y in cover_days.get(p, {}).get(x, []) if y < dn]
                prior_tgt = [y for y in target_days.get(p, {}).get(x, []) if y < dn]
                if prior_cov and not prior_tgt:
                    add(C.COVERED_THEN_TARGETED, dn, p, [p],
                        f"now accuses {nm(x)}, after defending them on Day {max(prior_cov)}")
            for x in cv:
                prior_tgt = [y for y in target_days.get(p, {}).get(x, []) if y < dn]
                prior_cov = [y for y in cover_days.get(p, {}).get(x, []) if y < dn]
                if prior_tgt and not prior_cov:
                    add(C.TARGETED_THEN_COVERED, dn, p, [p],
                        f"now defends {nm(x)}, after accusing them on Day {max(prior_tgt)}")

            for c in t:
                target_days.setdefault(p, {}).setdefault(c, []).append(dn)
            for c in cv:
                cover_days.setdefault(p, {}).setdefault(c, []).append(dn)

            for c in t:
                ds = target_days.get(p, {}).get(c, [])
                if len(ds) >= 2:
                    add(C.CONSISTENT_TARGET, dn, p, [p],
                        f"has now accused {nm(c)} on {len(ds)} days (Days {', '.join(map(str, ds))})",
                        strength=len(ds))
                    if len(ds) >= 2:
                        prev = ds[-2]
                        if prev < dn - 1:
                            add(C.RETURNED_TO_TARGET, dn, p, [p],
                                f"returned to suspecting {nm(c)} (last accused Day {prev})")
            for c in cv:
                ds = cover_days.get(p, {}).get(c, [])
                if len(ds) >= 2:
                    add(C.CONSISTENT_COVER, dn, p, [p],
                        f"has now defended {nm(c)} on {len(ds)} days (Days {', '.join(map(str, ds))})",
                        strength=len(ds))

            for q in t:
                earlier = first_targeted_day.get(f"{q}>{p}")
                if earlier is not None and earlier < dn:
                    p_hit_q = [y for y in target_days.get(p, {}).get(q, []) if y < dn]
                    if not p_hit_q:
                        add(C.REVENGE_TARGET, dn, p, [p, q],
                            f"hit {nm(q)} back, after {nm(q)} accused them on Day {earlier}")
            for c in t:
                first_targeted_day.setdefault(f"{p}>{c}", dn)

            for leader in t:
                if leader in leaders:
                    add(C.ATTACKING_THE_LEADER, dn, p, [p, leader],
                        f"went after {nm(leader)}, the day's most-accused player")

            for b in cv:
                if p in tgt(d, b):
                    add(C.COVERED_SOMEONE_WHO_TARGETS_YOU, dn, p, [p, b],
                        f"defended {nm(b)}, who was accusing them")
            for b in t:
                if p in cov(d, b):
                    add(C.TARGETED_SOMEONE_WHO_COVERS_YOU, dn, p, [p, b],
                        f"accused {nm(b)}, who was defending them")

            for x in cv:
                if x in leaders:
                    add(C.COVERED_HEAVILY_ACCUSED, dn, p, [p, x],
                        f"stood up for {nm(x)}, the day's most-accused player")
            for x in t:
                if x in cover_leaders:
                    add(C.TARGETED_HEAVILY_COVERED, dn, p, [p, x],
                        f"went after {nm(x)}, whom the table was defending")

        # joined majority
        if on(C.JOINED_MAJORITY):
            final_votes = d.second_votes if d.has_second_round else d.first_votes
            counts = tally(final_votes)
            mx = max(counts.values(), default=0)
            if mx >= 2:
                top = {k for k, v in counts.items() if v == mx}
                for p in player_ids:
                    joined = {x for x in final_votes.get(p, []) if x != p} & top
                    if joined:
                        add(C.JOINED_MAJORITY, dn, p, [p], f"voted with the majority ({nms(joined)})")

        # ---- pairwise per-day ----
        for i in range(len(player_ids)):
            for j in range(i + 1, len(player_ids)):
                A, B = player_ids[i], player_ids[j]
                k = pair_key(A, B)
                tA, tB = set(tgt(d, A)), set(tgt(d, B))
                vA, vB = allv(d, A), allv(d, B)
                cvA, cvB = set(cov(d, A)), set(cov(d, B))

                if B in tA and A in tB:
                    add(C.MUTUAL_TARGET, dn, A, [A, B], f"{nm(A)} & {nm(B)} accused each other")
                m1 = B in set(v1(d, A)) and A in set(v1(d, B))
                m2 = B in set(v2(d, A)) and A in set(v2(d, B))
                if m1 or m2:
                    add(C.MUTUAL_VOTE, dn, A, [A, B], f"{nm(A)} & {nm(B)} voted for each other")
                if B in cvA and A in cvB:
                    add(C.MUTUAL_COVER, dn, A, [A, B], f"{nm(A)} & {nm(B)} defended each other")

                shared_vote = vA & vB
                if shared_vote:
                    add(C.SAME_VOTE, dn, A, [A, B], f"{nm(A)} & {nm(B)} both voted {nms(shared_vote)}")
                    vote_together[k] = vote_together.get(k, 0) + 1
                    if vote_together[k] >= 2:
                        add(C.FREQUENTLY_VOTE_TOGETHER, dn, A, [A, B],
                            f"{nm(A)} & {nm(B)} voted together again ({_ordinal(vote_together[k])} time)",
                            strength=vote_together[k])
                if tA & tB:
                    target_together[k] = target_together.get(k, 0) + 1
                    if target_together[k] >= 2:
                        add(C.FREQUENTLY_TARGET_TOGETHER, dn, A, [A, B],
                            f"{nm(A)} & {nm(B)} accused the same people again "
                            f"({_ordinal(target_together[k])} time)", strength=target_together[k])
                if cvA & cvB:
                    cover_together[k] = cover_together.get(k, 0) + 1
                    if cover_together[k] >= 2:
                        add(C.FREQUENTLY_COVER_TOGETHER, dn, A, [A, B],
                            f"{nm(A)} & {nm(B)} defended the same player again "
                            f"({_ordinal(cover_together[k])} time)", strength=cover_together[k])
                if (tA & cvB) and (cvA & tB):
                    add(C.OPPOSITE_READS, dn, A, [A, B],
                        f"{nm(A)} & {nm(B)} read the table oppositely "
                        f"(each accuses who the other defends)")

        # ---- table-wide ----
        if leader_max >= 2:
            for acc, cnt in accused_count.items():
                if cnt == leader_max:
                    add(C.MOST_TARGETED, dn, acc, [acc],
                        f"drew the most accusations on Day {dn} ({cnt})", strength=cnt)
        if cover_max >= 2:
            for cand, cnt in covered_count.items():
                if cnt == cover_max:
                    add(C.MOST_COVERED, dn, cand, [cand],
                        f"was the most-defended on Day {dn} ({cnt})", strength=cnt)
        final_votes = d.second_votes if d.has_second_round else d.first_votes
        counts = tally(final_votes)
        mx = max(counts.values(), default=0)
        if mx >= 2:
            for cand, cnt in counts.items():
                if cnt == mx:
                    add(C.MOST_VOTED, dn, cand, [cand],
                        f"was the most-voted on Day {dn} ({cnt} votes)", strength=cnt)
        if on(C.BANDWAGON):
            counts1 = tally(d.first_votes)
            voters = sum(1 for x in d.first_votes.values() if x)
            threshold = max(3, math.ceil(0.4 * max(voters, 1)))
            for cand, cnt in counts1.items():
                if cnt >= threshold:
                    add(C.BANDWAGON, dn, cand, [cand],
                        f"caught a bandwagon — {cnt} players piled on (Day {dn})", strength=cnt)

        # ---- graph motifs (per day) ----
        if on(C.CHAIN_LINK):
            for p in player_ids:
                for b in tgt(d, p):
                    bt = [x for x in tgt(d, b) if x != p]
                    if bt:
                        add(C.CHAIN_LINK, dn, p, [p, b],
                            f"{nm(p)} accused {nm(b)}, who was busy accusing {nms(bt)}")
        if on(C.COVER_CHAIN):
            for p in player_ids:
                for b in cov(d, p):
                    bc = [x for x in cov(d, b) if x != p]
                    if bc:
                        add(C.COVER_CHAIN, dn, p, [p, b],
                            f"{nm(p)} defended {nm(b)}, who was vouching for {nms(bc)}")
        if on(C.ACCUSATION_TRIANGLE):
            seen = set()
            for A in player_ids:
                for B in tgt(d, A):
                    for Cc in tgt(d, B):
                        if Cc != A and A in tgt(d, Cc):
                            key = "|".join(sorted([A, B, Cc]))
                            if key not in seen:
                                seen.add(key)
                                add(C.ACCUSATION_TRIANGLE, dn, A, [A, B, Cc],
                                    f"Accusation triangle: {nm(A)} -> {nm(B)} -> {nm(Cc)} -> {nm(A)}")
        if on(C.COVER_TRIANGLE):
            seen = set()
            for A in player_ids:
                for B in cov(d, A):
                    for Cc in cov(d, B):
                        if Cc != A and A in cov(d, Cc):
                            key = "|".join(sorted([A, B, Cc]))
                            if key not in seen:
                                seen.add(key)
                                add(C.COVER_TRIANGLE, dn, A, [A, B, Cc],
                                    f"Defense triangle: {nm(A)} -> {nm(B)} -> {nm(Cc)} -> {nm(A)}")
        if on(C.TARGETS_FELLOW_ACCUSER):
            for A in player_ids:
                for B in tgt(d, A):
                    shared = (set(tgt(d, A)) & set(tgt(d, B))) - {A, B}
                    if shared:
                        add(C.TARGETS_FELLOW_ACCUSER, dn, A, [A, B],
                            f"{nm(A)} accused {nm(B)} — yet both suspect {nms(shared)}")

    # ---- whole-game pairwise aggregates ----
    if on(C.ONE_SIDED) or on(C.ACCUSED_NEVER_VOTED) or on(C.ONE_WAY_COVER):
        for A in player_ids:
            for B in player_ids:
                if A == B:
                    continue
                a_at_b = b_at_a = a_targ_b = a_vote_b = a_cov_b = b_cov_a = 0
                for d in days:
                    tA = tgt(d, A)
                    v_all_a = set(v1(d, A)) | set(v2(d, A))
                    tB = tgt(d, B)
                    v_all_b = set(v1(d, B)) | set(v2(d, B))
                    if B in tA:
                        a_targ_b += 1
                    if B in v_all_a:
                        a_vote_b += 1
                    if B in tA or B in v_all_a:
                        a_at_b += 1
                    if A in tB or A in v_all_b:
                        b_at_a += 1
                    if B in cov(d, A):
                        a_cov_b += 1
                    if A in cov(d, B):
                        b_cov_a += 1
                if a_at_b >= 2 and b_at_a == 0:
                    add(C.ONE_SIDED, last_day, A, [A, B],
                        f"{nm(A)} kept going after {nm(B)} ({a_at_b} days), who never came back",
                        strength=a_at_b)
                if a_targ_b >= 2 and a_vote_b == 0:
                    add(C.ACCUSED_NEVER_VOTED, last_day, A, [A, B],
                        f"{nm(A)} accused {nm(B)} {a_targ_b} days but never voted them", strength=a_targ_b)
                if a_cov_b >= 2 and b_cov_a == 0:
                    add(C.ONE_WAY_COVER, last_day, A, [A, B],
                        f"{nm(A)} keeps defending {nm(B)} ({a_cov_b} days), who never defends back",
                        strength=a_cov_b)

    if on(C.CHANGED_TARGET_FREQUENTLY):
        for p in player_ids:
            prev: Optional[Set[str]] = None
            changes = days_with_targets = 0
            for d in days:
                t = set(tgt(d, p))
                if not t:
                    continue
                days_with_targets += 1
                if prev is not None and prev != t:
                    changes += 1
                prev = t
            if days_with_targets >= 3 and changes >= 2:
                add(C.CHANGED_TARGET_FREQUENTLY, last_day, p, [p],
                    f"shifted suspects often ({changes} changes over {days_with_targets} days)")

    if on(C.HIDDEN_PAIR) or on(C.MIRROR_PLAYERS):
        for i in range(len(player_ids)):
            for j in range(i + 1, len(player_ids)):
                A, B = player_ids[i], player_ids[j]
                clashed = False
                same_vote_days = both_voted_days = identical_days = active_days = 0
                for d in days:
                    tA, tB = set(tgt(d, A)), set(tgt(d, B))
                    vA, vB = allv(d, A), allv(d, B)
                    if B in tA or A in tB or B in vA or A in vB:
                        clashed = True
                    if vA and vB:
                        both_voted_days += 1
                        if vA == vB:
                            same_vote_days += 1
                    if tA or vA or tB or vB:
                        active_days += 1
                        if tA == tB and vA == vB:
                            identical_days += 1
                if on(C.HIDDEN_PAIR) and not clashed and both_voted_days >= 2 \
                        and same_vote_days == both_voted_days:
                    add(C.HIDDEN_PAIR, last_day, A, [A, B],
                        f"Hidden pair? {nm(A)} & {nm(B)} never clashed but voted identically "
                        f"on {same_vote_days} days")
                if on(C.MIRROR_PLAYERS) and identical_days >= 2 and identical_days == active_days:
                    add(C.MIRROR_PLAYERS, last_day, A, [A, B],
                        f"{nm(A)} & {nm(B)} made identical choices on {identical_days} days")

    return facts


def top_facts(facts: List[DetectedFact], limit: int = 12,
              about: Optional[Set[str]] = None) -> List[DetectedFact]:
    """Highest-priority facts first; optionally only those involving `about` players."""
    if about:
        facts = [f for f in facts if set(f.players) & about]
    return sorted(facts, key=lambda f: (-int(f.priority), f.day))[:limit]

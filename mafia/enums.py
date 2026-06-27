"""Core enums for the Mafia game: sides, roles, phases, visibility, events."""

from __future__ import annotations

from enum import Enum


class Side(Enum):
    MAFIA = "mafia"
    CITIZEN = "citizen"


class Role(Enum):
    GODFATHER = "godfather"
    MAFIA = "mafia"
    DETECTIVE = "detective"
    DOCTOR = "doctor"
    CITIZEN = "citizen"

    @property
    def side(self) -> "Side":
        if self in (Role.GODFATHER, Role.MAFIA):
            return Side.MAFIA
        return Side.CITIZEN

    @property
    def is_mafia(self) -> bool:
        return self.side is Side.MAFIA


class Phase(Enum):
    SETUP = "setup"
    DAY_DISCUSSION = "day_discussion"
    DAY_ACCUSATION_VOTE = "day_accusation_vote"
    DAY_DEFENSE = "day_defense"
    DAY_FINAL_VOTE = "day_final_vote"
    NIGHT = "night"
    GAME_OVER = "game_over"


class Visibility(Enum):
    """Who may observe an event."""
    PUBLIC = "public"        # everyone (speeches, votes, dawn report, deaths)
    MAFIA = "mafia"          # only living mafia (night mafia chat)
    PRIVATE = "private"      # only the players in Event.audience (detective result, own role)
    SPECTATOR = "spectator"  # only the omniscient "God view" (beliefs, true roles, kill choice)


class EventType(Enum):
    GAME_STARTED = "game_started"
    ROLE_ASSIGNED = "role_assigned"
    PHASE_CHANGED = "phase_changed"
    SPEAKING_ORDER = "speaking_order"      # rotating start + day's order (§2.4)
    DAWN = "dawn"                          # cumulative side counts + night victims (§2.8)
    TURN_STARTED = "turn_started"
    CHALLENGE_REQUESTED = "challenge_requested"
    CHALLENGE_GRANTED = "challenge_granted"
    SPEECH = "speech"                      # mode in {turn, challenge}
    DEFENSE = "defense"                    # defense speech (no reactions allowed)
    REACTION = "reaction"
    ACCUSATION_VOTE = "accusation_vote"
    ACCUSATION_RESULT = "accusation_result"
    FINAL_VOTE = "final_vote"
    FINAL_RESULT = "final_result"
    NIGHT_FELL = "night_fell"
    MAFIA_CHAT = "mafia_chat"
    MAFIA_KILL_CHOICE = "mafia_kill_choice"
    HEAD_MAFIA_CHANGED = "head_mafia_changed"  # succession when the head mafia dies
    DETECTIVE_QUERY = "detective_query"
    DETECTIVE_RESULT = "detective_result"
    DOCTOR_SAVE = "doctor_save"
    BELIEF_UPDATED = "belief_updated"
    DECISION_DEFAULTED = "decision_defaulted"  # an agent timed out / returned invalid -> default
    ROLE_CLAIM_VIOLATION = "role_claim_violation"  # illegal role claim detected (strike)
    PLAYER_KICKED = "player_kicked"            # removed for repeated role claims
    GAME_OVER = "game_over"


class DecisionKind(Enum):
    """The kinds of choices the engine asks an agent to make."""
    SPEAK = "speak"                        # produce a speech (turn / challenge / defense)
    WANT_CHALLENGE = "want_challenge"      # do you want to challenge the upcoming speaker?
    CHOOSE_CHALLENGER = "choose_challenger"  # speaker picks <=1 requester
    REACT = "react"                        # optional thumbs up/down to a speech
    ACCUSATION_VOTE = "accusation_vote"    # who do you accuse (multi)
    FINAL_VOTE = "final_vote"              # vote among defendants (multi)
    MAFIA_DELIBERATE = "mafia_deliberate"  # propose a kill target (mafia night chat)
    HEAD_MAFIA_DECIDE = "head_mafia_decide"  # current head mafia's final word on the kill
    DETECTIVE_QUERY = "detective_query"    # who to investigate
    DOCTOR_SAVE = "doctor_save"            # who to protect

"""Append-only event log — the single source of truth (DESIGN.md §1B).

Game state, the objective tables, and every UI view are projections of this log.
Listeners can subscribe to stream events live (used by the server).
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, FrozenSet, Iterable, Iterator, List

from .enums import EventType, Visibility


@dataclass
class Event:
    seq: int
    type: EventType
    visibility: Visibility
    actor: str                       # player id, or "engine"
    payload: Dict[str, Any]
    audience: FrozenSet[str] = field(default_factory=frozenset)  # for PRIVATE / MAFIA scopes
    t: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "seq": self.seq,
            "type": self.type.value,
            "visibility": self.visibility.value,
            "actor": self.actor,
            "payload": self.payload,
            "audience": sorted(self.audience),
            "t": self.t,
        }


class EventLog:
    def __init__(self) -> None:
        self._events: List[Event] = []
        self._seq = 0
        self._listeners: List[Callable[[Event], None]] = []

    def subscribe(self, fn: Callable[[Event], None]) -> None:
        self._listeners.append(fn)

    def emit(
        self,
        type: EventType,
        visibility: Visibility,
        actor: str,
        payload: Dict[str, Any] | None = None,
        audience: Iterable[str] = (),
    ) -> Event:
        ev = Event(
            seq=self._seq,
            type=type,
            visibility=visibility,
            actor=actor,
            payload=payload or {},
            audience=frozenset(audience),
        )
        self._seq += 1
        self._events.append(ev)
        for fn in self._listeners:
            fn(ev)
        return ev

    def __iter__(self) -> Iterator[Event]:
        return iter(self._events)

    def __len__(self) -> int:
        return len(self._events)

    @property
    def events(self) -> List[Event]:
        return list(self._events)

    def by_type(self, *types: EventType) -> List[Event]:
        want = set(types)
        return [e for e in self._events if e.type in want]

    def to_jsonl(self) -> str:
        return "\n".join(json.dumps(e.to_dict(), ensure_ascii=False) for e in self._events)

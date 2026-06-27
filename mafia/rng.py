"""Seeded randomness so whole games are reproducible (role dealing, tie-breaks)."""

from __future__ import annotations

import random
from typing import List, Sequence, TypeVar

T = TypeVar("T")


class GameRandom:
    def __init__(self, seed: int = 0) -> None:
        self.seed = seed
        self._r = random.Random(seed)

    def shuffle(self, seq: List[T]) -> None:
        self._r.shuffle(seq)

    def choice(self, seq: Sequence[T]) -> T:
        return self._r.choice(seq)

    def sample(self, seq: Sequence[T], k: int) -> List[T]:
        k = min(k, len(seq))
        return self._r.sample(list(seq), k)

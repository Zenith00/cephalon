"""Dice expressions with exact probability mass functions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

_TERM = re.compile(r"([+-])?(?:(\d*)d(\d+)|(\d+))")


@dataclass(frozen=True)
class Dice:
    """Sum of dice plus a flat modifier, e.g. 2d6 + 1d4 + 5."""

    terms: tuple[tuple[int, int], ...] = ()  # (count, sides)
    flat: int = 0

    @classmethod
    def parse(cls, text: str) -> Dice:
        s = text.replace(" ", "").replace("−", "-")
        terms: list[tuple[int, int]] = []
        flat = 0
        for m in _TERM.finditer(s):
            sign = -1 if m.group(1) == "-" else 1
            if m.group(3):
                terms.append((int(m.group(2) or 1), int(m.group(3))))
            else:
                flat += sign * int(m.group(4))
        return cls(tuple(terms), flat)

    @classmethod
    def constant(cls, value: int) -> Dice:
        return cls((), value)

    def __add__(self, other: Dice) -> Dice:
        return Dice(self.terms + other.terms, self.flat + other.flat)

    @property
    def dice_mean(self) -> float:
        return sum(n * (s + 1) / 2 for n, s in self.terms)

    @property
    def mean(self) -> float:
        return max(0.0, self.dice_mean + self.flat)

    def crit(self) -> Dice:
        """Critical hit: roll the damage dice twice (2024 rules)."""
        return Dice(tuple((2 * n, s) for n, s in self.terms), self.flat)

    def pmf(self) -> np.ndarray:
        """P(damage == i) for i = 0..max. Negative totals clamp to 0."""
        return _pmf(self)

    def __str__(self) -> str:
        parts = [f"{n}d{s}" for n, s in self.terms]
        if self.flat or not parts:
            parts.append(str(self.flat))
        return " + ".join(parts).replace("+ -", "- ")


@lru_cache(maxsize=None)
def _die(sides: int) -> np.ndarray:
    p = np.full(sides + 1, 1.0 / sides)
    p[0] = 0.0
    return p


@lru_cache(maxsize=None)
def _pmf(d: Dice) -> np.ndarray:
    p = np.array([1.0])
    for n, s in d.terms:
        for _ in range(n):
            p = np.convolve(p, _die(s))
    if d.flat >= 0:
        p = np.concatenate([np.zeros(d.flat), p])
    else:
        cut = -d.flat
        p = np.concatenate([[p[: cut + 1].sum()], p[cut + 1 :]])
    p.flags.writeable = False
    return p

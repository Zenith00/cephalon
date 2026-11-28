"""Attack resolution math: hit chances, exact damage distributions, survival.

Rules modelled (2024 PHB):
  * natural 20 always hits and is a critical hit (damage dice doubled)
  * natural 1 always misses
  * Shield: reaction when hit by an attack roll, +5 AC including against the
    triggering attack, lasting until the start of your next turn. It cannot
    stop a natural 20.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache

import numpy as np

from dndmath.model import AUTO_HIT, Attack

Routine = Sequence[tuple[Attack, int]]
ROLL_MODES = ("normal", "adv", "dis")


@lru_cache(maxsize=None)
def d20(mode: str = "normal") -> np.ndarray:
    """Probabilities of the kept d20 result; index i is roll i+1."""
    r = np.arange(1, 21)
    if mode == "normal":
        p = np.full(20, 0.05)
    elif mode == "adv":
        p = (r**2 - (r - 1) ** 2) / 400
    elif mode == "dis":
        p = ((21 - r) ** 2 - (20 - r) ** 2) / 400
    else:
        raise ValueError(mode)
    p.flags.writeable = False
    return p


def attack_probs(to_hit: int, ac: float, mode: str = "normal") -> tuple[float, float, float]:
    """(P(miss), P(normal hit), P(crit))."""
    if to_hit >= AUTO_HIT:  # no attack roll: always hits, never crits
        return 0.0, 1.0, 0.0
    q = d20(mode)
    rolls = np.arange(1, 21)
    crit = q[19]
    hit = q[(rolls > 1) & (rolls < 20) & (rolls + to_hit >= ac)].sum()
    return 1 - hit - crit, float(hit), float(crit)


def hit_chance(to_hit: int, ac: float, mode: str = "normal") -> float:
    _, h, c = attack_probs(to_hit, ac, mode)
    return h + c


def expected_attack_damage(atk: Attack, ac: float, mode: str = "normal") -> float:
    _, h, c = attack_probs(atk.to_hit, ac, mode)
    return h * atk.damage.mean + c * atk.damage.crit().mean


def expected_routine_damage(routine: Routine, ac: float, mode: str = "normal") -> float:
    return sum(n * expected_attack_damage(a, ac, mode) for a, n in routine)


def routine_hit_chance(routine: Routine, ac: float, mode: str = "normal") -> float:
    """Attack-count-weighted mean hit chance."""
    total = sum(n for _, n in routine)
    return sum(n * hit_chance(a.to_hit, ac, mode) for a, n in routine) / total if total else np.nan


PHYSICAL = frozenset({"bludgeoning", "piercing", "slashing"})
ELEMENTAL = frozenset({"acid", "cold", "fire", "lightning", "thunder"})  # Absorb Elements


def _halve(pmf: np.ndarray) -> np.ndarray:
    """Distribution of floor(X / 2)."""
    return np.bincount(np.arange(len(pmf)) // 2, weights=pmf)


@lru_cache(maxsize=None)
def _hit_pmfs(components: tuple, resist: frozenset) -> tuple[np.ndarray, np.ndarray]:
    """(normal hit pmf, crit pmf) with resistance applied per damage type."""
    out = []
    for crit in (False, True):
        by_type: dict[str, np.ndarray] = {}
        for dice, dtype in components:
            p = (dice.crit() if crit else dice).pmf()
            by_type[dtype] = np.convolve(by_type[dtype], p) if dtype in by_type else p
        total = np.array([1.0])
        for dtype, p in by_type.items():
            total = np.convolve(total, _halve(p) if dtype in resist else p)
        out.append(total)
    return out[0], out[1]


def attack_pmfs(atk: Attack, resist: frozenset = frozenset()) -> tuple[np.ndarray, np.ndarray]:
    if not resist:
        return atk.damage.pmf(), atk.damage.crit().pmf()
    return _hit_pmfs(atk.components, resist)


def _add(acc: np.ndarray | None, p: np.ndarray) -> np.ndarray:
    if acc is None:
        return p.copy()
    if len(p) > len(acc):
        acc, p = p.copy(), acc
    acc[: len(p)] += p
    return acc


def round_pmf(
    routine: Routine,
    ac: int,
    shield: bool = False,
    mode: str = "normal",
    resist: frozenset = frozenset(),
) -> tuple[np.ndarray, float]:
    """Exact distribution of damage taken from one round of `routine`.

    With `shield=True` the defender casts Shield the first time an attack
    would hit but would miss against AC+5 (never on a nat 20). Returns
    (pmf, P(Shield was cast)).

    Note: within a single round this policy is exactly equivalent to +5 AC
    (every earlier attack either missed at AC or beat AC+5). Shield's real
    constraint is the slot budget - see `round_pmf_split`.
    """
    if not shield:
        return round_pmf_split(routine, ac, mode, shield=False, resist=resist)[0], 0.0
    no_cast, cast = round_pmf_split(routine, ac, mode, resist=resist)
    return _add(no_cast.copy(), cast), float(cast.sum())


def round_pmf_split(
    routine: Routine,
    ac: int,
    mode: str = "normal",
    shield: bool = True,
    resist: frozenset = frozenset(),
) -> tuple[np.ndarray, np.ndarray]:
    """Sub-distributions of round damage split by whether Shield got cast.

    Returns (pmf for rounds where Shield was not cast, pmf for rounds where it
    was); together they sum to 1. Attacks are resolved in listed order.
    """
    none, shielded, _ = round_pmf_reaction(routine, ac, mode, resist, allow_shield=shield)
    return none, shielded


def has_elemental(routine: Routine) -> bool:
    return any(t in ELEMENTAL for a, _ in routine for _, t in a.components)


def round_pmf_reaction(
    routine: Routine,
    ac: int,
    mode: str = "normal",
    resist: frozenset = frozenset(),
    allow_shield: bool = True,
    allow_absorb: bool = False,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One round of attacks with ONE reaction, spent greedily as attacks land.

    * Shield first: the first hit that would miss against AC + 5 (never a nat 20)
      triggers Shield; +5 AC lasts the rest of the round.
    * Otherwise Absorb Elements on a hit that lands and carries elemental damage; that
      hit's and every later hit's elemental damage is halved for the rest of the round.
      While Shield is available the reaction is held for it, so Absorb is only used on
      the round's last attack (halving a rider is worth far less than blocking a hit).

    Returns sub-distributions (no reaction used, Shield cast, Absorb cast); they sum to 1.
    """
    q = d20(mode)
    rolls = np.arange(1, 21)
    absorbed = frozenset(resist | ELEMENTAL)
    # state: 0 = reaction free, 1 = Shield up, 2 = Absorb Elements up
    states: dict[int, np.ndarray] = {0: np.array([1.0])}
    total = sum(n for _, n in routine)
    k = 0
    for atk, count in routine:
        hit_pmf, crit_pmf = attack_pmfs(atk, resist)
        elemental = allow_absorb and any(t in ELEMENTAL for _, t in atk.components)
        a_hit, a_crit = attack_pmfs(atk, absorbed) if allow_absorb else (hit_pmf, crit_pmf)
        for _ in range(count):
            k += 1
            elem = elemental and (not allow_shield or k == total)
            new: dict[int, np.ndarray] = {}

            def put(st, arr):
                new[st] = _add(new.get(st), arr)

            for st, pmf in states.items():
                eff = ac + 5 if st == 1 else ac
                if atk.to_hit >= AUTO_HIT:  # no attack roll: hits, never crits, Shield can't trigger
                    p_crit, p_hit, p_block = 0.0, 1.0, 0.0
                else:
                    p_crit = q[19]
                    mid = (rolls > 1) & (rolls < 20)
                    hits = mid & (rolls + atk.to_hit >= eff)
                    blockable = (hits & (rolls + atk.to_hit < ac + 5) if (allow_shield and st == 0)
                                 else hits & False)  # fmt: skip
                    p_hit = q[hits & ~blockable].sum()
                    p_block = q[blockable].sum()
                p_miss = 1 - p_crit - p_hit - p_block
                hp_, cp_ = (a_hit, a_crit) if st == 2 else (hit_pmf, crit_pmf)
                landed = _add(p_hit * np.convolve(pmf, hp_ if st != 0 or not elem else a_hit),
                              p_crit * np.convolve(pmf, cp_ if st != 0 or not elem else a_crit))
                put(st, p_miss * pmf)
                put(2 if (st == 0 and elem) else st, landed)
                if p_block:
                    put(1, p_block * pmf)
            states = new
    z = np.zeros(1)
    return states.get(0, z), states.get(1, z), states.get(2, z)


def pmf_mean(pmf: np.ndarray) -> float:
    return float(np.arange(len(pmf)) @ pmf)


def rounds_to_drop_curve(
    pmf: np.ndarray, h_max: int, max_rounds: int = 200, tol: float = 1e-6
) -> tuple[np.ndarray, np.ndarray]:
    """Expected number of rounds until cumulative damage >= h, for h = 0..h_max.

    E[T](h) = sum_{k>=0} P(S_k < h), with S_k the damage after k rounds.
    Returns (curve, capped) where `capped[h]` is True if the max_rounds cap
    truncated a non-negligible probability mass (the curve is then a lower bound).
    """
    dist = np.zeros(h_max)
    dist[0] = 1.0
    curve = np.ones(h_max + 1)
    curve[0] = 0.0
    cdf = None
    for _ in range(max_rounds):
        dist = np.convolve(dist, pmf)[:h_max]
        cdf = np.concatenate([[0.0], np.cumsum(dist)])
        curve += cdf
        if cdf[-1] < tol:
            break
    capped = cdf > 1e-3 if cdf is not None else np.zeros(h_max + 1, bool)
    return curve, capped


def rounds_to_drop_curve_shield(
    routine: Routine,
    ac: int,
    slots: int,
    h_max: int,
    mode: str = "normal",
    max_rounds: int = 200,
    tol: float = 1e-6,
) -> np.ndarray:
    """Like `rounds_to_drop_curve` but with a budget of `slots` Shield casts for
    the fight, spent greedily whenever Shield would turn a hit into a miss."""
    no_cast, cast = round_pmf_split(routine, ac, mode)
    base, _ = round_pmf(routine, ac, shield=False, mode=mode)
    dists = [np.zeros(h_max) for _ in range(slots + 1)]
    dists[slots][0] = 1.0
    curve = np.ones(h_max + 1)
    curve[0] = 0.0
    for _ in range(max_rounds):
        new = [np.zeros(h_max) for _ in range(slots + 1)]
        for s, d in enumerate(dists):
            if not d.any():
                continue
            if s == 0:
                new[0] += np.convolve(d, base)[:h_max]
            else:
                new[s] += np.convolve(d, no_cast)[:h_max]
                new[s - 1] += np.convolve(d, cast)[:h_max]
        dists = new
        cdf = np.concatenate([[0.0], np.cumsum(sum(dists))])
        curve += cdf
        if cdf[-1] < tol:
            break
    return curve


def survival(
    routine: Routine,
    ac: int,
    hp: int,
    mode: str = "normal",
    resist: frozenset = frozenset(),
    shield_slots: int | None = 0,
    max_rounds: int = 200,
    tol: float = 1e-6,
) -> np.ndarray:
    """P(still standing after k rounds) for k = 0, 1, 2, ... (index 0 is 1.0).

    `shield_slots`: Shield casts for the fight, spent greedily whenever useful;
    None means unlimited (identical to +5 AC). Expected rounds until you drop
    is `survival(...).sum()`.
    """
    if shield_slots is None:
        ac, shield_slots = ac + 5, 0
    base, _ = round_pmf(routine, ac, mode=mode, resist=resist)
    no_cast, cast = (round_pmf_split(routine, ac, mode, resist=resist)
                     if shield_slots else (base, None))  # fmt: skip
    dists = [np.zeros(hp) for _ in range(shield_slots + 1)]
    dists[shield_slots][0] = 1.0
    out = [1.0]
    for _ in range(max_rounds):
        new = [np.zeros(hp) for _ in range(shield_slots + 1)]
        for s, d in enumerate(dists):
            if not d.any():
                continue
            if s == 0:
                new[0] += np.convolve(d, base)[:hp]
            else:
                new[s] += np.convolve(d, no_cast)[:hp]
                new[s - 1] += np.convolve(d, cast)[:hp]
        dists = new
        out.append(float(sum(d.sum() for d in dists)))
        if out[-1] < tol:
            break
    return np.array(out)


def save_fail_prob(dc: int, bonus: int, adv: bool = False) -> float:
    """P(d20 + bonus < dc); saving throws have no auto-success/fail on 20/1."""
    p = min(1.0, max(0.0, (dc - bonus - 1) / 20))
    return p * p if adv else p


def save_round_pmf(save, p_fail: float, resist: frozenset = frozenset()) -> np.ndarray:
    """Damage from one use of a save ability (fail: full, success: half or none)."""
    fail = _hit_pmfs(save.components, frozenset(resist))[0]
    succ = _halve(fail) if save.half_on_success else np.array([1.0])
    return _add(p_fail * fail, (1 - p_fail) * succ)


def survival_fight(
    routine: Routine,
    ac: int,
    hp: int,
    mode: str = "normal",
    resist: frozenset = frozenset(),
    shield_slots: int | None = 0,
    opener=None,
    p_fail: float = 0.5,
    absorb_slots: int = 0,
    max_rounds: int = 200,
    tol: float = 1e-6,
) -> np.ndarray:
    """P(still standing after k rounds), with an optional save-ability opener.

    Round 1 the monster uses `opener` (a SaveAction) if given; later rounds it uses
    it again with its recharge chance (e.g. 1/3 for Recharge 5-6), otherwise its
    attack routine.

    One reaction per round:
    * save-ability rounds: Absorb Elements if the ability is elemental (while slots last);
    * attack rounds: Shield or Absorb Elements, see `round_pmf_reaction`. Absorb is only
      spent on attack riders when the opener is NOT elemental (otherwise it is saved for
      the opener), and not at all with unlimited Shield (the reaction is always Shield).
    `shield_slots=None` means Shield every round (identical to +5 AC).
    """
    unlimited = shield_slots is None
    s_max = 0 if unlimited else shield_slots
    atk_ac = ac + 5 if unlimited else ac
    base, _ = round_pmf(routine, atk_ac, mode=mode, resist=resist)
    absorbable = False
    if opener is not None:
        sv_plain = save_round_pmf(opener, p_fail, resist)
        absorbable = any(t in ELEMENTAL for _, t in opener.components)
        sv_absorb = save_round_pmf(opener, p_fail, resist | ELEMENTAL) if absorbable else sv_plain
        p_again = (7 - opener.recharge) / 6 if opener.recharge else 0.0
    absorb_on_attacks = absorb_slots > 0 and not unlimited and not absorbable and has_elemental(routine)
    variants: dict[tuple[bool, bool], tuple] = {}

    def attack_round(s_ok: bool, a_ok: bool):
        if (s_ok, a_ok) not in variants:
            variants[(s_ok, a_ok)] = round_pmf_reaction(routine, ac, mode, resist, s_ok, a_ok)
        return variants[(s_ok, a_ok)]

    def conv(d, p):
        return np.convolve(d, p)[:hp]

    dists = {(s_max, absorb_slots): np.zeros(hp)}
    dists[(s_max, absorb_slots)][0] = 1.0
    out = [1.0]
    for rnd in range(max_rounds):
        p_save = 0.0 if opener is None else (1.0 if rnd == 0 else p_again)
        new: dict[tuple[int, int], np.ndarray] = {}

        def put(key, arr):
            new[key] = new[key] + arr if key in new else arr

        for (s, a), d in dists.items():
            if not d.any():
                continue
            if p_save:
                if a and absorbable:
                    put((s, a - 1), p_save * conv(d, sv_absorb))
                else:
                    put((s, a), p_save * conv(d, sv_plain))
            if p_save < 1:
                w = 1 - p_save
                s_ok, a_ok = s > 0, a > 0 and absorb_on_attacks
                if s_ok or a_ok:
                    none, shielded, absorbed = attack_round(s_ok, a_ok)
                    put((s, a), w * conv(d, none))
                    if s_ok:
                        put((s - 1, a), w * conv(d, shielded))
                    if a_ok:
                        put((s, a - 1), w * conv(d, absorbed))
                else:
                    put((s, a), w * conv(d, base))
        dists = new
        out.append(float(sum(d.sum() for d in dists.values())))
        if out[-1] < tol:
            break
    return np.array(out)


def hp_equivalent(base_curve: np.ndarray, improved_value: float) -> float:
    """HP needed under the base curve to match `improved_value` expected rounds."""
    if improved_value > base_curve[-1]:
        return np.nan
    hs = np.arange(len(base_curve))
    # make strictly increasing for interpolation
    b = np.maximum.accumulate(base_curve) + hs * 1e-12
    return float(np.interp(improved_value, b, hs))

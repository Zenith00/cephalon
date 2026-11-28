import numpy as np
import pytest

from dndmath import combat
from dndmath.dice import Dice
from dndmath.model import Attack, parse_hit_damage, parse_routine


def atk(name="Claw", to_hit=7, dmg="2d6 + 4"):
    return Attack(name, "action", ("m",), to_hit, Dice.parse(dmg))


def test_dice():
    d = Dice.parse("2d6 + 1d4 + 5")
    assert d.mean == pytest.approx(7 + 2.5 + 5)
    pmf = d.pmf()
    assert pmf.sum() == pytest.approx(1)
    assert combat.pmf_mean(pmf) == pytest.approx(d.mean)
    assert d.crit().mean == pytest.approx(14 + 5 + 5)


def test_hit_chance():
    assert combat.hit_chance(5, 16) == pytest.approx(0.50)  # needs 11+
    assert combat.hit_chance(20, 10) == pytest.approx(0.95)  # nat 1 misses
    assert combat.hit_chance(0, 30) == pytest.approx(0.05)  # nat 20 hits


def test_round_pmf_matches_expectation():
    routine = [(atk(), 2), (atk("Bite", 5, "1d10 + 3"), 1)]
    pmf, _ = combat.round_pmf(routine, 16)
    assert combat.pmf_mean(pmf) == pytest.approx(combat.expected_routine_damage(routine, 16))


@pytest.mark.parametrize("ac", [12, 16, 20])
def test_reactive_shield_equals_plus_five(ac):
    routine = [(atk(), 2), (atk("Bite", 9, "3d8 + 5"), 1)]
    sh, _ = combat.round_pmf(routine, ac, shield=True)
    plus5, _ = combat.round_pmf(routine, ac + 5)
    n = max(len(sh), len(plus5))
    assert np.allclose(np.pad(sh, (0, n - len(sh))), np.pad(plus5, (0, n - len(plus5))))


def test_limited_shield_between_bounds():
    routine = [(atk(), 3)]
    base, _ = combat.rounds_to_drop_curve(combat.round_pmf(routine, 16)[0], 100)
    every, _ = combat.rounds_to_drop_curve(combat.round_pmf(routine, 21)[0], 100)
    two = combat.rounds_to_drop_curve_shield(routine, 16, 2, 100)
    assert np.all(base <= two + 1e-9) and np.all(two <= every + 1e-9)
    assert combat.rounds_to_drop_curve_shield(routine, 16, 0, 100) == pytest.approx(base)


def test_hit_damage_riders():
    d, ex, comps = parse_hit_damage(
        "13 ({@damage 1d10 + 8}) Slashing damage plus 5 ({@damage 2d4}) Fire damage."
    )
    assert str(d) == "1d10 + 2d4 + 8" and not ex
    assert [t for _, t in comps] == ["slashing", "fire"]
    d, ex, _ = parse_hit_damage(
        "5 ({@damage 1d6 + 2}) Slashing damage, plus 2 ({@damage 1d4}) Slashing damage "
        "if the attack roll had {@variantrule Advantage|XPHB}."
    )
    assert str(d) == "1d6 + 2" and len(ex) == 1
    d, ex, _ = parse_hit_damage(
        "9 ({@damage 2d6 + 2}) Necrotic damage, or 7 ({@damage 2d4 + 2}) Necrotic damage "
        "if the swarm is {@status Bloodied|XPHB}."
    )
    assert str(d) == "2d6 + 2" and len(ex) == 1


def test_resistance_halves_only_matching_type():
    a = Attack("Rend", "action", ("m",), 10, Dice.parse("2d6 + 1d6"),
               components=((Dice.parse("2d6"), "slashing"), (Dice.parse("1d6"), "fire")))
    hit, _ = combat.attack_pmfs(a, combat.PHYSICAL)
    # E[floor(2d6/2)] = 3.5 - P(2d6 odd)/2 = 3.25; fire unchanged 3.5
    assert combat.pmf_mean(hit) == pytest.approx(3.25 + 3.5)


def test_survival_consistent_with_curve():
    routine = [(atk(), 2)]
    pmf, _ = combat.round_pmf(routine, 16)
    curve, _ = combat.rounds_to_drop_curve(pmf, 60)
    assert combat.survival(routine, 16, 60).sum() == pytest.approx(curve[60], rel=1e-5)
    every = combat.survival(routine, 16, 60, shield_slots=None).sum()
    assert every == pytest.approx(combat.survival(routine, 21, 60).sum())


def test_survival_fight_without_opener_matches_survival():
    routine = [(atk(), 2)]
    a = combat.survival(routine, 16, 50, shield_slots=2).sum()
    b = combat.survival_fight(routine, 16, 50, shield_slots=2).sum()
    assert a == pytest.approx(b)


def test_save_fail_prob():
    assert combat.save_fail_prob(15, 2) == pytest.approx(0.6)  # need 13+: fail on 1-12
    assert combat.save_fail_prob(15, 2, adv=True) == pytest.approx(0.36)


def test_routine_parsing():
    claw, bite, bow = atk("Claw"), atk("Bite", dmg="2d10 + 4"), atk("Longbow", dmg="1d8 + 3")
    attacks = [claw, bite, bow]
    r, _ = parse_routine("The X makes one Bite attack and two Claw attacks.", attacks)
    assert r == [(bite, 1), (claw, 2)]
    r, note = parse_routine(
        "The X makes three attacks, using Claw or Longbow in any combination.", attacks
    )
    assert r == [(claw, 3)] and "choice" in note
    r, _ = parse_routine(
        "The X makes two Claw attacks. It can replace one attack with a Bite attack.", attacks
    )
    assert r == [(claw, 2)]

"""Damage types: what monsters deal (attacks vs. saving-throw abilities), and what
that means for type-specific defences - Rage (B/P/S only), Absorb Elements
(acid/cold/fire/lightning/thunder) - compared with Shield.

Fight model (per monster, expected values): the monster opens with its biggest
damaging save ability (if it has one), then uses its attack routine for the
remaining rounds. The defender fails saves with probability --save-fail.
"""

from __future__ import annotations

from math import comb

import pandas as pd

from dndmath import combat
from dndmath.analyses import Analysis, register
from dndmath.frames import band_of
from dndmath.report import Report

GROUPS = {
    "physical": {"bludgeoning", "piercing", "slashing"},
    "elemental": {"acid", "cold", "fire", "lightning", "thunder"},  # Absorb Elements
    "other": {"necrotic", "poison", "psychic", "radiant", "force"},
}
GROUP_NAMES = [*GROUPS, "unknown"]


def group_of(dtype: str) -> str:
    return next((g for g, types in GROUPS.items() if dtype in types), "unknown")


def _by_group(pairs) -> dict[str, float]:
    out = dict.fromkeys(GROUP_NAMES, 0.0)
    for dmg, dtype in pairs:
        out[group_of(dtype)] += dmg
    return out


def attack_round_by_group(routine, ac, mode="normal") -> dict[str, float]:
    """Expected damage per round of the routine at `ac`, split by type group."""
    pairs = []
    for atk, n in routine:
        _, h, c = combat.attack_probs(atk.to_hit, ac, mode)
        for dice, dtype in atk.components:
            pairs.append((n * (h * dice.mean + c * dice.crit().mean), dtype))
    return _by_group(pairs)


def raw_routine_by_group(routine) -> dict[str, float]:
    return _by_group([(n * d.mean, t) for a, n in routine for d, t in a.components])


def p_slot_available(rounds_before: int, p_cast: float, slots: int) -> float:
    """P(fewer than `slots` casts in `rounds_before` independent rounds)."""
    return sum(comb(rounds_before, i) * p_cast**i * (1 - p_cast) ** (rounds_before - i)
               for i in range(min(slots, rounds_before + 1)))  # fmt: skip


@register
class DamageTypes(Analysis):
    name = "damage-types"
    help = "damage type mix (attacks vs saves) and value of Rage / Absorb Elements / Shield"

    def add_arguments(self, p):
        p.add_argument("--ac", type=int, default=17, help="defender AC (default 17)")
        p.add_argument("--rounds", type=int, default=3, help="fight length (default 3)")
        p.add_argument("--save-fail", type=float, default=0.6,
                       help="chance the defender fails the monster's save (default 0.6)")
        p.add_argument("--shield-slots", type=int, default=2)  # fmt: skip

    def run(self, monsters, args) -> Report:
        labels = [b[2] for b in args.bands]
        R, ac, pf, k = args.rounds, args.ac, args.save_fail, args.shield_slots
        rows = []
        for m in monsters:
            band = band_of(m.cr, args.bands)
            if band is None:
                continue
            raw_atk = raw_routine_by_group(m.routine)
            atk = attack_round_by_group(m.routine, ac)
            sv = m.best_save
            sv_fail = _by_group([(d.mean, t) for d, t in sv.components]) if sv else {}
            sv_exp = {g: v * (pf + (1 - pf) * (0.5 if sv.half_on_success else 0))
                      for g, v in sv_fail.items()}  # fmt: skip
            n_att = R - 1 if sv else R

            fight = {g: n_att * atk[g] + sv_exp.get(g, 0.0) for g in GROUP_NAMES}
            total = sum(fight.values())

            # Absorb Elements, one slot: on the save if it is elemental, else on the
            # best attack round (resists that type for the rest of the round)
            ae = max(sv_exp.get("elemental", 0.0) / 2, atk["elemental"] / 2 if n_att else 0.0)
            # Shield: greedy, k slots over the attack rounds
            shield = 0.0
            if m.routine and n_att:
                sh_pmf, p_cast = combat.round_pmf(m.routine, ac, shield=True)
                saved = combat.expected_routine_damage(m.routine, ac) - combat.pmf_mean(sh_pmf)
                per_round_given_slot = saved
                shield = sum(p_slot_available(r, p_cast, k) for r in range(n_att)) * per_round_given_slot

            rows.append({
                "band": band, "name": m.name,
                **{f"raw_atk_{g}": raw_atk[g] for g in GROUP_NAMES},
                "has_save": sv is not None,
                "save_fail_dmg": sv.mean_damage if sv else 0.0,
                "save_recharge": bool(sv and sv.recharge),
                "raw_routine": sum(raw_atk.values()),
                **{f"save_{g}": sv_fail.get(g, 0.0) for g in GROUP_NAMES},
                **{f"fight_{g}": fight[g] for g in GROUP_NAMES},
                "fight_total": total,
                "rage": fight["physical"] / 2,
                "absorb": ae,
                "shield": shield,
            })  # fmt: skip
        df = pd.DataFrame(rows)
        g = df.groupby("band")
        rep = Report("Damage types: Rage vs Absorb Elements vs Shield")

        def share(prefix):
            s = g[[f"{prefix}_{x}" for x in GROUP_NAMES]].sum()
            s.columns = GROUP_NAMES
            return (100 * s.div(s.sum(axis=1), axis=0)).reindex(labels)

        rep.add("attack_types", "Attack-roll damage by type (% of attack damage)",
                share("raw_atk"), floatfmt=".0f",
                note="physical = B/P/S (Rage); elemental = acid/cold/fire/lightning/thunder "
                     "(Absorb Elements); other = necrotic/poison/psychic/radiant/force.")  # fmt: skip

        sv = df[df["has_save"]]
        gs = sv.groupby("band")
        save_stats = pd.DataFrame({
            "pct_monsters_with_damaging_save": 100 * g["has_save"].mean(),
            "avg_fail_damage": gs["save_fail_dmg"].mean(),
            "vs_attack_round_raw": gs["save_fail_dmg"].mean() / gs["raw_routine"].mean(),
            "pct_recharge": 100 * gs["save_recharge"].mean(),
        }).reindex(labels)  # fmt: skip
        save_share = gs[[f"save_{x}" for x in GROUP_NAMES]].sum()
        save_share.columns = [f"{x}_%" for x in GROUP_NAMES]
        save_share = 100 * save_share.div(save_share.sum(axis=1), axis=0)
        rep.add("save_abilities", "Biggest damaging save ability per monster (fail damage)",
                save_stats.join(save_share.reindex(labels)), floatfmt=".1f",
                note="vs_attack_round_raw = fail damage / full attack routine damage if all hit.")

        rep.add("fight_types", f"Damage mix over a {R}-round fight (save opener + attacks, "
                f"AC {ac}, {pf:.0%} save fail)", share("fight"), floatfmt=".0f")

        tot = g["fight_total"].sum()
        red = pd.DataFrame({
            "Rage (B/P/S resist)": 100 * g["rage"].sum() / tot,
            "Absorb Elements (1 slot)": 100 * g["absorb"].sum() / tot,
            f"Shield ({k} slots)": 100 * g["shield"].sum() / tot,
            "avg fight damage": g["fight_total"].mean(),
        }).reindex(labels)  # fmt: skip
        el = df[df["save_elemental"] > df["save_fail_dmg"] / 2]  # mostly-elemental save opener
        ge = el.groupby("band")
        etot = ge["fight_total"].sum()
        red["% monsters w/ elemental opener"] = (100 * ge.size() / g.size()).reindex(labels)
        red["vs those: Rage"] = (100 * ge["rage"].sum() / etot).reindex(labels)
        red["vs those: Absorb Elements"] = (100 * ge["absorb"].sum() / etot).reindex(labels)
        red[f"vs those: Shield ({k})"] = (100 * ge["shield"].sum() / etot).reindex(labels)
        rep.add("defence_value", f"% of total {R}-round fight damage prevented", red,
                floatfmt=".1f",
                note="Absorb Elements and Shield both use your reaction; they rarely compete "
                     "because the save opener usually replaces the attack routine.")

        rep.notes += [
            "Damage type comes from the stat block text; 'Fire or Lightning' counts as the first "
            "listed type. Spellcasting (e.g. Fireball from a spell list) is not parsed - only "
            "actions with their own save text.",
            "Rage halves B/P/S damage from both attacks and saves (rounding ignored).",
            "Absorb Elements: halves the elemental part of the triggering damage and that type "
            "for the rest of the round; used once on whichever is bigger - the save opener or "
            "one attack round. Not in the 2024 PHB (Xanathar's).",
            "Shield expected value is exact per round; slots are spent greedily, rounds independent.",
        ]
        return rep

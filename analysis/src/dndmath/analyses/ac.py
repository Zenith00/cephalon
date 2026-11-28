"""How much is AC worth? Monster to-hit by CR, damage reduction per point of AC,
the Shield spell, and how the value of AC scales with your hit points.

Model: the defender faces one monster's Multiattack routine (or its best single
attack) every round. Only attack-roll damage is counted; saving-throw abilities
(breath weapons, spells) are ignored because AC does not affect them.
"""

from __future__ import annotations

import re

import numpy as np
import pandas as pd

from dndmath import combat
from dndmath.analyses import Analysis, register
from dndmath.frames import monsters_frame
from dndmath.report import Report

MEANINGFUL_ROUNDS = 20  # matchups lasting longer than this are blanked in HP tables


def _int_list(s: str) -> list[int]:
    return [int(x) for x in s.split(",") if x.strip()]


@register
class ACValue(Analysis):
    name = "ac"
    help = "monster to-hit by CR, value of +AC and Shield, scaling with HP"

    def add_arguments(self, p):
        p.add_argument("--ac-min", type=int, default=12)
        p.add_argument("--ac-max", type=int, default=22)
        p.add_argument("--hp-ac", type=_int_list, default=[17],
                       help="defender AC(s) for the HP survival tables, comma-separated (default 17)")
        p.add_argument("--hp", type=_int_list, default=[10, 20, 40, 70, 100, 150, 200],
                       help="defender HP values for survival tables")
        p.add_argument("--roll", choices=combat.ROLL_MODES, default="normal",
                       help="monster attack rolls with advantage/disadvantage")
        p.add_argument("--shield-slots", type=int, default=2,
                       help="Shield casts available per fight in the HP tables (default 2)")
        p.add_argument("--hit-dice", type=_int_list, default=[6, 8, 10],
                       help="PC hit dice for the level-appropriate Shield tables (default 6,8,10)")
        p.add_argument("--con", type=int, default=2, help="PC Con modifier (default +2)")
        p.add_argument("--level-offset", type=int, default=0,
                       help="PC level = monster CR + offset for level-appropriate tables")
        p.add_argument("--max-rounds", type=int, default=200)  # fmt: skip

    def run(self, monsters, args) -> Report:
        bands = args.bands
        labels = [b[2] for b in bands]
        df = monsters_frame(monsters, bands)
        df = df[df["band"].notna()]
        attackers = [m for m in monsters if m.routine and df["name"].eq(m.name).any()]
        band_of = dict(zip(df["name"] + "|" + df["source"], df["band"]))
        att_band = pd.Series([band_of[f"{m.name}|{m.source}"] for m in attackers])

        rep = Report("Armor Class value analysis")
        self._tohit_tables(rep, df)
        self._ac_tables(rep, attackers, att_band, labels, args)
        for ac in args.hp_ac:
            self._hp_tables(rep, attackers, att_band, labels, ac, args)
        rep.notes += [
            f"{len(df)} monsters with a CR in the given bands; {len(attackers)} make attack rolls.",
            "Each round the defender faces one monster's full attack routine (Multiattack parsed "
            "from text; 'can replace one attack with...' options ignored; 'using A or B' picks the "
            "higher-damage option). Bonus actions, reactions and legendary actions are not in the "
            "routine.",
            "Only attack-roll damage is modelled. Saving-throw damage (breath weapons, spells, "
            "auras) is unaffected by AC, so real-world AC value is lower by the share of "
            "damage that comes from saves - see `pct_with_save_actions`.",
            "Crits: nat 20 doubles damage dice; nat 1 always misses. Conditional riders "
            "(e.g. 'plus 1d4 if it had Advantage') and alternatives ('or 1d10 two-handed') "
            "are excluded from hit damage.",
            "Shield: cast only when it turns a hit into a miss; lasts the rest of the round "
            "(so it also protects against the routine's remaining attacks). With a limited slot "
            "budget it is spent greedily on the first rounds where it helps.",
            "Band averages weight every monster equally (a random monster from the band).",
        ]
        return rep

    # ---------------------------------------------------------------- to-hit

    def _tohit_tables(self, rep: Report, df: pd.DataFrame) -> None:
        def summarize(g: pd.DataFrame) -> pd.Series:
            a = g[g["attacks_per_round"] > 0]
            th = a["routine_to_hit"]
            return pd.Series({
                "monsters": len(g),
                "pct_attackers": 100 * len(a) / len(g) if len(g) else np.nan,
                "to_hit_mean": th.mean(),
                "to_hit_p10": th.quantile(0.1),
                "to_hit_median": th.median(),
                "to_hit_p90": th.quantile(0.9),
                "to_hit_max": a["max_to_hit"].max(),
                "attacks_per_round": a["attacks_per_round"].mean(),
                "dmg_per_hit": (a["routine_raw_damage"] / a["attacks_per_round"]).mean(),
                "raw_dpr_all_hit": a["routine_raw_damage"].mean(),
                "monster_ac": g["ac"].mean(),
                "monster_hp": g["hp"].mean(),
                "pct_with_save_actions": 100 * (g["n_save_actions"] > 0).mean(),
            })  # fmt: skip

        by_band = df.groupby("band", observed=True)[df.columns].apply(summarize)
        rep.add("tohit_by_band", "Monster to-hit and offense by CR band", by_band,
                note="to_hit = attack-count-weighted bonus of each monster's routine; stats across "
                     "monsters. dmg_per_hit/raw_dpr assume every attack hits (no crits).",
                floatfmt=".1f")  # fmt: skip
        by_cr = df.groupby("cr")[df.columns].apply(summarize)
        by_cr.index = [df.loc[df["cr"] == c, "cr_str"].iloc[0] for c in by_cr.index]
        by_cr.index.name = "CR"
        cols = ["monsters", "to_hit_mean", "to_hit_median", "to_hit_max",
                "attacks_per_round", "raw_dpr_all_hit", "monster_ac", "monster_hp"]  # fmt: skip
        rep.add("tohit_by_cr", "Monster to-hit by individual CR", by_cr[cols], floatfmt=".1f")

    # -------------------------------------------------------- AC x CR grids

    def _ac_tables(self, rep, attackers, att_band, labels, args) -> None:
        mode = args.roll
        acs = list(range(args.ac_min, args.ac_max + 1))
        ext = list(range(args.ac_min, args.ac_max + 8))  # room to interpolate Shield-equivalent AC
        n = len(attackers)
        hit = np.zeros((n, len(acs)))
        dpr = np.zeros((n, len(ext)))
        sh_dpr = np.zeros((n, len(acs)))
        cast = np.zeros((n, len(acs)))
        for i, m in enumerate(attackers):
            for j, ac in enumerate(ext):
                dpr[i, j] = combat.expected_routine_damage(m.routine, ac, mode)
            for j, ac in enumerate(acs):
                hit[i, j] = combat.routine_hit_chance(m.routine, ac, mode)
                pmf, p = combat.round_pmf(m.routine, ac, shield=True, mode=mode)
                sh_dpr[i, j], cast[i, j] = combat.pmf_mean(pmf), p

        def band_mean(arr, cols):
            d = pd.DataFrame(arr, columns=cols).groupby(att_band.values).mean()
            return d.reindex(labels).T

        hit_t = band_mean(hit, acs) * 100
        dpr_ext = band_mean(dpr, ext)
        dpr_t = dpr_ext.loc[acs]
        marg = (1 - dpr_ext.shift(-1) / dpr_ext).loc[acs] * 100
        sh_t = band_mean(sh_dpr, acs)
        sh_red = (1 - sh_t / dpr_t) * 100
        cast_t = band_mean(cast, acs)
        per_cast = (dpr_t - sh_t) / cast_t

        # Shield per cast as % of a level-appropriate PC's HP (level = monster CR + offset)
        crs = np.array([m.cr for m in attackers])
        levels = np.clip(np.round(crs + args.level_offset), 1, 20)
        prevented = dpr[:, : len(acs)] - sh_dpr
        for hd in args.hit_dice:
            pc_hp = hd + args.con + (levels - 1) * (hd // 2 + 1 + args.con)
            num = pd.DataFrame(prevented, columns=acs).groupby(att_band.values).sum()
            den = pd.DataFrame(cast * pc_hp[:, None], columns=acs).groupby(att_band.values).sum()
            pct = (100 * num / den).reindex(labels).T
            pct.index.name = "your AC"
            band_hp = pd.Series(pc_hp).groupby(att_band.values).mean().reindex(labels)
            rep.add(f"shield_pct_level_hp_d{hd}",
                    f"Shield per cast as % of a level-appropriate d{hd} character's max HP",
                    pct,
                    note=f"Level = monster CR {args.level_offset:+d} (clamped 1-20); "
                         f"HP = d{hd} max at level 1 + average after, Con {args.con:+d}. "
                         "Average assumed HP per band: "
                         + ", ".join(f"{k}: {v:.0f}" for k, v in band_hp.items()) + ".",
                    floatfmt=".0f")  # fmt: skip

        one_ac_saves = (dpr_ext - dpr_ext.shift(-1)).loc[acs]
        slot_vs_ac = per_cast / one_ac_saves

        for t in (hit_t, dpr_t, marg, sh_red, cast_t, per_cast, slot_vs_ac):
            t.index.name = "your AC"
        rep.add("hit_chance", "Monster hit chance (%) by your AC", hit_t, floatfmt=".0f")
        rep.add("dpr", "Expected damage per round taken (one monster's attack routine)", dpr_t,
                floatfmt=".1f")
        rep.add("marginal_ac", "Damage reduction (%) from going AC -> AC+1", marg,
                note="Relative reduction = P(hit only on that one roll) / P(hit). Rises as AC rises: "
                     "each point removes a constant 5% of d20 faces from a shrinking pool.",
                floatfmt=".1f")  # fmt: skip
        rep.add("shield_reduction", "Shield (cast every round when useful): damage reduction (%)",
                sh_red,
                note="Casting Shield only when it turns a hit into a miss makes that round exactly "
                     "equivalent to +5 AC, so this is also the value of +5 AC. Shield's real "
                     "limit is slots - see the per-cast tables.",
                floatfmt=".1f")  # fmt: skip
        rep.add("shield_cast_rate", "Shield: probability a round triggers a (useful) cast",
                cast_t, floatfmt=".2f")
        rep.add("shield_per_cast", "Shield: expected damage prevented per cast (per slot spent)",
                per_cast, floatfmt=".1f")
        rep.add("shield_slot_vs_ac", "One Shield cast prevents as much damage as N rounds of +1 AC",
                slot_vs_ac,
                note="If a fight lasts fewer rounds than this, a single Shield slot beats having "
                     "+1 AC all fight.",
                floatfmt=".1f")  # fmt: skip

    # ------------------------------------------------------------ HP tables

    def _hp_tables(self, rep, attackers, att_band, labels, ac, args) -> None:
        mode = args.roll
        hps = args.hp
        h_max = 3 * max(hps)
        slots = args.shield_slots
        shield_key = f"Shield x{slots} slot{'s' if slots != 1 else ''}"
        variants = {"base": ac, "+1 AC": ac + 1, "+2 AC": ac + 2,
                    "+5 AC (= Shield every round)": ac + 5}  # fmt: skip
        curves = {k: {lab: [] for lab in labels} for k in [*variants, shield_key]}
        saved = {lab: [] for lab in labels}  # (damage prevented, P(cast)) per monster
        for m, band in zip(attackers, att_band):
            sh_pmf, p_cast = combat.round_pmf(m.routine, ac, shield=True, mode=mode)
            dpr = combat.expected_routine_damage(m.routine, ac, mode)
            saved[band].append((dpr - combat.pmf_mean(sh_pmf), p_cast))
            for k, a in variants.items():
                pmf, _ = combat.round_pmf(m.routine, a, mode=mode)
                c, _ = combat.rounds_to_drop_curve(pmf, h_max, args.max_rounds)
                curves[k][band].append(c)
            curves[shield_key][band].append(
                combat.rounds_to_drop_curve_shield(m.routine, ac, slots, h_max, mode, args.max_rounds)
            )
        mean_curves = {k: {lab: np.mean(v[lab], axis=0) for lab in labels if v[lab]}
                       for k, v in curves.items()}  # fmt: skip

        rounds = pd.DataFrame(index=hps, columns=labels, dtype=float)
        for lab in labels:
            if lab in mean_curves["base"]:
                for h in hps:
                    rounds.loc[h, lab] = mean_curves["base"][lab][h]
        meaningful = rounds <= MEANINGFUL_ROUNDS
        rounds_disp = rounds.where(meaningful)
        rounds_disp.index.name = "your HP"
        rep.add(f"rounds_to_drop_ac{ac}", f"AC {ac}: expected rounds until you drop, by HP",
                rounds_disp,
                note=f"Blank = more than {MEANINGFUL_ROUNDS} rounds (not a meaningful matchup).",
                floatfmt=".1f")  # fmt: skip

        per_cast = pd.Series({lab: (np.sum([s for s, _ in v]) / np.sum([p for _, p in v]))
                              for lab, v in saved.items() if v})  # fmt: skip
        pct = pd.DataFrame({lab: 100 * per_cast[lab] / pd.Series(hps, index=hps)
                            for lab in per_cast.index}).reindex(columns=labels)  # fmt: skip
        pct.index.name = "your HP"
        rep.add(f"shield_pct_hp_ac{ac}",
                f"AC {ac}: Shield damage prevented per cast, as % of your max HP",
                pct,
                note="Per-cast prevention (" + ", ".join(f"{k}: {v:.0f}" for k, v in
                     per_cast.items()) + " HP) divided by your HP. Not limited by rounds-to-drop.",
                floatfmt=".0f")  # fmt: skip

        for k in ("+1 AC", "+2 AC", shield_key, "+5 AC (= Shield every round)"):
            t = pd.DataFrame(index=hps, columns=labels, dtype=object)
            num = pd.DataFrame(index=hps, columns=labels, dtype=float)
            for lab in labels:
                if lab not in mean_curves["base"]:
                    continue
                base = mean_curves["base"][lab]
                for h in hps:
                    eq = combat.hp_equivalent(base, mean_curves[k][lab][h]) - h
                    num.loc[h, lab] = eq
                    if meaningful.loc[h, lab] and not np.isnan(eq):
                        t.loc[h, lab] = f"+{eq:.0f} ({100 * eq / h:.0f}%)"
            t.index.name = num.index.name = "your HP"
            slug = re.sub(r"[^a-z0-9]+", "", k.split("(")[0].replace("+", "plus").lower())
            rep.add(f"hp_equiv_{slug}_ac{ac}",
                    f"AC {ac}: {k} is worth this much extra max HP (survival time)",
                    t.fillna(""),
                    note="Extra HP that would give the same expected rounds-to-drop.")
            rep.add(f"hp_equiv_{slug}_ac{ac}_numeric", "", num, show=False)

"""Compare character defensive builds (AC vs HP vs resistance vs Shield/Absorb
Elements) against level-appropriate monsters: each monster is fought 1-on-1 by a
PC whose level = its CR.

Fight model (default): round 1 the monster uses its biggest damaging save ability
(breath weapon etc.) if it has one; afterwards it reuses it when it recharges,
otherwise it makes its attack routine. `--attacks-only` drops the save abilities.

Edit BUILDS below to add or tweak characters. Stats that change with level use
`steps({level: value, ...})`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from dndmath import combat
from dndmath.analyses import Analysis, register
from dndmath.frames import band_of
from dndmath.report import Report

ABILITIES = ("str", "dex", "con", "int", "wis", "cha")


def steps(table: dict[int, int]) -> Callable[[int], int]:
    """Step function of level: steps({1: 3, 8: 4}) -> 3 for levels 1-7, 4 from 8."""
    keys = sorted(table)
    return lambda lvl: table[max(k for k in keys if k <= lvl)]


def prof(lvl: int) -> int:
    return 2 + (lvl - 1) // 4


@dataclass
class Build:
    name: str
    hit_die: int
    mods: dict[str, Callable[[int], int]]  # ability modifiers by level
    ac: Callable[[int], int]
    save_profs: frozenset = frozenset()
    save_adv: Callable[[int], frozenset] = lambda lvl: frozenset()
    resist: frozenset = frozenset()
    mode: str = "normal"  # monster attack rolls: normal / adv / dis
    shield: str = "none"  # none / slots / unlimited
    absorb: bool = False  # Absorb Elements on elemental save abilities
    attack_kinds: frozenset | None = None  # only take these attacks: {'m'} melee, {'r'} ranged
    notes: str = ""
    extra: dict = field(default_factory=dict)

    def hp(self, lvl: int) -> int:
        c = self.mods["con"](lvl)
        return self.hit_die + c + (lvl - 1) * (self.hit_die // 2 + 1 + c)

    def save_bonus(self, ability: str, lvl: int) -> int:
        return self.mods[ability](lvl) + (prof(lvl) if ability in self.save_profs else 0)


c = steps  # brevity for constant mods

# Wizard: Str 8 / Dex 14 / Con 15 / Int 17 (18 at 4, 20 at 8) / Wis 12 / Cha 10.
WIZ = {"str": c({1: -1}), "dex": c({1: 2}), "con": c({1: 2}),
       "int": c({1: 3, 4: 4, 8: 5}), "wis": c({1: 1}), "cha": c({1: 0})}  # fmt: skip
WIZ_SAVES = frozenset({"int", "wis"})
MAGE_ARMOR_AC = c({1: 15})
# Armored wizard (1-level Artificer/Cleric dip, or Lightly -> Moderately Armored feats):
# breastplate/scale 14 + Dex 2 + shield 2 = 18; half plate (15) from level 5 = 19.
# HP kept at d6 (a level-1 dip would add ~2 HP); saves unchanged (multiclassing adds none).
ARMORED_AC = c({1: 18, 5: 19})

# Barbarian: Str 17 (18 at 4, 20 at 16) / Dex 14 / Con 16 (18 at 8, 20 at 12,
# +4 Primal Champion at 20) / Int 8 / Wis 12 / Cha 10. Unarmored Defense.
BARB = {"str": c({1: 3, 4: 4, 16: 5}), "dex": c({1: 2}), "con": c({1: 3, 8: 4, 12: 5, 20: 7}),
        "int": c({1: -1}), "wis": c({1: 1}), "cha": c({1: 0})}  # fmt: skip
BARB_SAVES = frozenset({"str", "con"})


def BARB_AC(lvl):
    return 10 + BARB["dex"](lvl) + BARB["con"](lvl)


def DANGER_SENSE(lvl):
    return frozenset({"dex"}) if lvl >= 2 else frozenset()


# Cleric: Str 14 / Dex 10 / Con 14 (16 at 8) / Int 8 / Wis 17 (18 at 4, 20 at 8) / Cha 10.
CLERIC = {"str": c({1: 2}), "dex": c({1: 0}), "con": c({1: 2, 8: 3}),
          "int": c({1: -1}), "wis": c({1: 3, 4: 4, 8: 5}), "cha": c({1: 0})}  # fmt: skip


def DODGE_SAVES(lvl):
    return frozenset({"dex"})  # Dodge: Advantage on Dex saves


def wizard(name, ac, **kw):
    return Build(name, 6, WIZ, ac, save_profs=WIZ_SAVES, **kw)


def barbarian(name, ac=BARB_AC, **kw):
    return Build(name, 12, BARB, ac, save_profs=BARB_SAVES, save_adv=DANGER_SENSE, **kw)


BUILDS = [
    wizard("Wizard", MAGE_ARMOR_AC, notes="Mage Armor, no reactions"),
    wizard("Wizard + Shield ({n}/fight)", MAGE_ARMOR_AC, shield="slots",
           notes="Shield spent greedily whenever it turns a hit into a miss"),
    wizard("Armored Wizard", ARMORED_AC, notes="medium armor + shield via dip/feats"),
    wizard("Armored Wizard + Shield ({n}/fight)", ARMORED_AC, shield="slots"),
    wizard("Armored Wizard + Shield ({n}) + Absorb Elements ({a})", ARMORED_AC,
           shield="slots", absorb=True,
           notes="Absorb Elements on elemental save abilities, Shield on attacks"),
    wizard("Armored Wizard + Shield ({n}) + Absorb ({a}), ranged attacks only", ARMORED_AC,
           shield="slots", absorb=True, attack_kinds=frozenset({"r"}),
           notes="perfect kiting: monsters can only use ranged (or thrown) attacks on you"),
    barbarian("Barbarian", notes="Unarmored Defense, not raging; Danger Sense from 2"),
    barbarian("Barbarian (Rage)", resist=combat.PHYSICAL,
              notes="resistance to Bludgeoning/Piercing/Slashing"),
    barbarian("Barbarian (Rage), melee attacks only", resist=combat.PHYSICAL,
              attack_kinds=frozenset({"m"}),
              notes="in melee: monsters use only melee (or thrown) attacks on you"),
    barbarian("Barbarian (Rage + Reckless)", resist=combat.PHYSICAL, mode="adv",
              notes="monsters attack with Advantage"),
    Build("Cleric AC 24, Dodging", 8, CLERIC, c({1: 24}), save_profs=frozenset({"wis", "cha"}),
          save_adv=DODGE_SAVES, mode="dis",
          notes="flat AC 24 (plate+shield+4); Dodge: attacks at Disadvantage, Adv on Dex saves"),
    barbarian("Barbarian AC 100 (Rage + Reckless)", ac=c({1: 100}), resist=combat.PHYSICAL,
              mode="adv", notes="only nat 20s hit (9.75%/attack with Advantage), always crits"),
]  # fmt: skip

REPORT_LEVELS = (1, 5, 11, 17, 20)


def choose_opener(m, b: Build, lvl: int, ac: int, routine):
    """The save ability the monster opens with against this PC, and P(PC fails).

    Candidates: damaging save abilities in the Action section. The biggest one is
    used if it is a recharge / limited-use ability, or if its expected damage beats
    the attack routine against this PC; otherwise the monster just attacks.
    """
    cands = [s for s in m.saves if s.section == "action" and s.mean_damage > 0]
    if not cands:
        return None, np.nan
    sv = max(cands, key=lambda s: s.mean_damage)
    dc = sv.dc or int(10 + (m.cr or 0) / 2)
    adv = sv.ability in b.save_adv(lvl)
    p_fail = 1.0 if sv.unavoidable else combat.save_fail_prob(dc, b.save_bonus(sv.ability, lvl), adv)
    expected = sv.mean_damage * (p_fail + (1 - p_fail) * (0.5 if sv.half_on_success else 0))
    if sv.recharge or sv.limited or expected >= combat.expected_routine_damage(routine, ac, b.mode):
        return sv, p_fail
    return None, np.nan


@register
class Builds(Analysis):
    name = "builds"
    help = "compare PC builds (wizard+Shield/Absorb, barbarian +/- Rage...) vs level-appropriate CR"

    def add_arguments(self, p):
        p.add_argument("--shield-slots", type=int, default=2,
                       help="Shield casts per fight (default 2)")
        p.add_argument("--absorb-slots", type=int, default=1,
                       help="Absorb Elements casts per fight (default 1)")
        p.add_argument("--attacks-only", action="store_true",
                       help="ignore monsters' saving-throw abilities")
        p.add_argument("--only", help="comma-separated substrings: keep matching builds only")
        p.add_argument("--level-offset", type=int, default=0,
                       help="PC level = monster CR + offset (default 0)")
        p.add_argument("--survive-rounds", type=int, default=3,
                       help="report P(still standing after this many rounds) (default 3)")
        p.add_argument("--cap-rounds", type=int, default=10,
                       help="fight length cap: rounds survived are counted up to this (default 10)")  # fmt: skip

    def run(self, monsters, args) -> Report:
        labels = [b[2] for b in args.bands]
        attackers = [m for m in monsters if m.routine and band_of(m.cr, args.bands)]
        bands = [band_of(m.cr, args.bands) for m in attackers]
        levels = [int(np.clip(round(m.cr + args.level_offset), 1, 20)) for m in attackers]
        k = args.survive_rounds
        builds = BUILDS
        names = [b.name.format(n=args.shield_slots, a=args.absorb_slots) for b in builds]
        if args.only:
            keep = [s.strip().lower() for s in args.only.split(",")]
            pairs = [(b, n) for b, n in zip(builds, names) if any(s in n.lower() for s in keep)]
            builds, names = [p[0] for p in pairs], [p[1] for p in pairs]

        rows = []
        for b, name in zip(builds, names):
            slots = {"none": 0, "slots": args.shield_slots, "unlimited": None}[b.shield]
            for m, band, lvl in zip(attackers, bands, levels):
                hp, ac = b.hp(lvl), b.ac(lvl)
                routine = m.routine_for(b.attack_kinds)
                opener, p_fail = ((None, np.nan) if args.attacks_only
                                  else choose_opener(m, b, lvl, ac, routine))  # fmt: skip
                surv = combat.survival_fight(
                    routine, ac, hp, b.mode, b.resist, slots, opener, p_fail,
                    args.absorb_slots if b.absorb else 0, args.cap_rounds,
                )  # fmt: skip
                surv = np.pad(surv, (0, args.cap_rounds + 1 - len(surv)))
                rows.append({
                    "build": name, "band": band, "level": lvl, "hp": hp, "ac": ac,
                    "rounds": surv[: args.cap_rounds].sum(),
                    "standing": surv[k],
                    "opener": opener is not None,
                    "p_fail": p_fail,
                    "no_attacks": not routine,
                    "harmless": not routine and opener is None,
                })  # fmt: skip
        df = pd.DataFrame(rows)

        def pivot(col, data=df, by="band", cols=labels):
            t = data.pivot_table(index="build", columns=by, values=col, aggfunc="mean")
            return t.reindex(index=names, columns=cols)

        model = ("attack routine only" if args.attacks_only
                 else "save-ability opener (recharging), then attacks")  # fmt: skip
        rep = Report(f"Defensive builds vs level-appropriate monsters ({model})")

        assume = pd.DataFrame(
            {f"L{lvl}": [f"AC {b.ac(lvl)}, {b.hp(lvl)} HP" for b in builds] for lvl in REPORT_LEVELS},
            index=names,
        )
        assume["notes"] = [b.notes for b in builds]
        assume.index.name = "build"
        rep.add("assumptions", "Build assumptions", assume)

        rep.add("rounds_to_drop",
                f"Expected rounds survived in a fight of up to {args.cap_rounds} rounds "
                "(1-on-1 vs one monster)",
                pivot("rounds"),
                note=f"Each monster is fought by a PC of level = CR {args.level_offset:+d} "
                     "(clamped 1-20); averaged over monsters in the band. "
                     f"{args.cap_rounds} = never dropped.",
                floatfmt=".1f")  # fmt: skip
        if df["no_attacks"].any():
            na, harm = pivot("no_attacks") * 100, pivot("harmless") * 100
            rows_ = {}
            for bname in names:
                if na.loc[bname].fillna(0).any():
                    rows_[f"{bname}: no usable attack"] = na.loc[bname]
                    rows_[f"{bname}: can't hurt you at all"] = harm.loc[bname]
            reach = pd.DataFrame(rows_).T
            reach.index.name = "% of monsters"
            rep.add("unreachable", "Monsters whose attacks can't reach you", reach,
                    floatfmt=".0f",
                    note="'can't hurt you at all' = no usable attack and no damaging save opener.")
        rep.add("standing", f"Chance (%) you're still standing after {k} rounds",
                pivot("standing") * 100, floatfmt=".0f")
        if "Barbarian (Rage)" in names:
            rel = pivot("rounds").div(pivot("rounds").loc["Barbarian (Rage)"], axis=1)
            rep.add("rounds_vs_rage", "Rounds to drop relative to a raging Barbarian",
                    rel, floatfmt=".2f")
        if not args.attacks_only:
            op = df[df["opener"]]
            rep.add("opener_rounds", "Rounds to drop vs monsters WITH a save ability only",
                    pivot("rounds", data=op), floatfmt=".1f")
            rep.add("save_fail", "Average chance (%) to fail the monster's opener save",
                    pivot("p_fail", data=op) * 100, floatfmt=".0f")
        lv = sorted(df["level"].unique())
        rep.add("rounds_by_level", "Expected rounds until you drop, by PC level (= monster CR)",
                pivot("rounds", by="level", cols=lv).T, floatfmt=".1f", show=False)

        rep.notes += [
            f"{len(attackers)} monsters that make attack rolls. Attack routine parsing as in "
            "`dndmath ac`. Opener = the monster's biggest damaging save ability in its Action "
            "section, used round 1 if it recharges / is limited-use or out-damages the attack "
            "routine vs this PC; then again when it recharges (Recharge X-6 rolled each later "
            "round); at-will or x/day abilities are used once.",
            "Saves: d20 + ability mod (+ proficiency if proficient) vs the ability's DC; "
            "Barbarian Danger Sense = Advantage on Dex saves from level 2.",
            "Rage resistance applies per damage type (B/P/S) to attacks and saves. Absorb "
            "Elements halves acid/cold/fire/lightning/thunder from the opener while slots last. "
            "Shield is used only on attack rounds, so the two never compete for the reaction.",
            "Not modelled: Relentless Rage (lvl 11), Evasion-type features, legendary actions "
            "and monster spellcasting, magic items, healing, temp HP, and the party "
            "(monsters attack only you).",
            "HP = max hit die at level 1 + average after, with the level's Con modifier applied "
            "retroactively.",
        ]
        return rep

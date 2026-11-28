"""Export data for the website (repo root):

* ``public/data/monsters.json`` - compact parsed monsters for the browser engine.
* ``tests/fixtures/survival.json`` - reference survival curves computed by the Python
  model, used by the site's test suite to check the TypeScript engine matches.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from dndmath import combat
from dndmath.analyses import Analysis, register
from dndmath.analyses.builds import BUILDS, choose_opener
from dndmath.data import load_monsters
from dndmath.dice import Dice
from dndmath.report import Report

# Python build name (format string) -> the website preset that mirrors it
PRESET_FOR = {
    "Wizard": "wizard",
    "Wizard + Shield ({n}/fight)": "wizardShield",
    "Armored Wizard + Shield ({n}) + Absorb Elements ({a})": "armoredFull",
    "Armored Wizard + Shield ({n}) + Absorb ({a}), ranged attacks only": "armoredKite",
    "Barbarian": "barbarian",
    "Barbarian (Rage)": "barbRage",
    "Barbarian (Rage + Reckless)": "barbReckless",
    "Cleric AC 24, Dodging": "clericDodge",
    "Barbarian AC 100 (Rage + Reckless)": "barbAC100",
}
FIXTURE_MONSTERS = [
    "Goblin Warrior", "Ogre", "Owlbear", "Hydra", "Aboleth", "Adult Red Dragon",
    "Adult Blue Dragon", "Purple Worm", "Ancient Red Dragon", "Lich", "Tarrasque",
    # elemental riders on attacks without an elemental breath: Shield vs Absorb choice
    "Fire Giant", "Salamander", "Efreeti",
    # older-book extras: 2014-style breath wording, automatic hits, unavoidable damage
    "Red Greatwyrm", "Marut", "Elder Tempest",
]  # fmt: skip
FIXTURE_CAP = 10


def _dice(d: Dice) -> list:
    return [[list(t) for t in d.terms], d.flat]


def _comps(components) -> list:
    return [[*_dice(d), t] for d, t in components]


def monster_record(m) -> dict:
    idx = {id(a): i for i, a in enumerate(m.attacks)}

    def routine(r):
        return [[idx[id(a)], n] for a, n in r]

    cands = [s for s in m.saves if s.section == "action" and s.mean_damage > 0]
    sv = max(cands, key=lambda s: s.mean_damage) if cands else None
    return {
        "n": m.name,
        "s": m.source,
        "cr": m.cr,
        "crs": m.cr_str,
        "ac": m.ac,
        "hp": m.hp,
        "atk": [[a.name, a.to_hit, "".join(a.kinds), _comps(a.components)] for a in m.attacks],
        "rt": routine(m.routine),
        "rm": routine(m.routine_for(frozenset("m"))),
        "rr": routine(m.routine_for(frozenset("r"))),
        "sv": None if sv is None else {
            "n": sv.name, "ab": sv.ability, "dc": sv.dc, "c": _comps(sv.components),
            "half": sv.half_on_success, "re": sv.recharge, "lim": sv.limited,
            **({"auto": True} if sv.unavoidable else {}),
        },
    }  # fmt: skip


def fixtures(monsters) -> list[dict]:
    by_name = {}
    for m in monsters:
        by_name.setdefault(m.name, m)
    out = []
    for mname in FIXTURE_MONSTERS:
        m = by_name.get(mname)
        if m is None:
            continue
        lvl = int(np.clip(round(m.cr), 1, 20))
        for b in BUILDS:
            if b.name not in PRESET_FOR:
                continue
            slots = {"none": 0, "slots": 2, "unlimited": None}[b.shield]
            absorb = 1 if b.absorb else 0
            hp, ac = b.hp(lvl), b.ac(lvl)
            routine = m.routine_for(b.attack_kinds)
            opener, p_fail = choose_opener(m, b, lvl, ac, routine)
            stand = combat.survival_fight(
                routine, ac, hp, b.mode, b.resist, slots, opener, p_fail, absorb, FIXTURE_CAP
            )
            stand = np.pad(stand, (0, FIXTURE_CAP + 1 - len(stand)))
            out.append({
                "monster": m.name, "source": m.source, "preset": PRESET_FOR[b.name],
                "level": lvl, "ac": ac, "hp": hp, "opener": opener is not None,
                "pFail": None if opener is None else p_fail,
                "stand": [round(float(x), 12) for x in stand],
            })  # fmt: skip
    return out


@register
class WebData(Analysis):
    name = "web-data"
    help = "export monsters.json and engine test fixtures for the website"

    def add_arguments(self, p):
        p.add_argument("--site-dir", type=Path, default=Path(".."),
                       help="website root (default: .., the repo root)")
        p.add_argument("--extra", type=Path, default=Path("extra_monsters.json"),
                       help="sublist of extra (older-book) monsters, flagged x=1 in the export")  # fmt: skip

    def run(self, monsters, args) -> Report:
        recs = [monster_record(m) for m in monsters if m.cr is not None]
        extra = load_monsters(args.extra, args.cache_dir, args.refresh) if args.extra.exists() else []
        recs += [{**monster_record(m), "x": 1} for m in extra]
        data_path = args.site_dir / "public" / "data" / "monsters.json"
        data_path.parent.mkdir(parents=True, exist_ok=True)
        lines = ",\n".join(json.dumps(r, separators=(",", ":")) for r in recs)
        data_path.write_text("[\n" + lines + "\n]\n", encoding="utf-8")

        fx = fixtures([*monsters, *extra])
        fx_path = args.site_dir / "tests" / "fixtures" / "survival.json"
        fx_path.parent.mkdir(parents=True, exist_ok=True)
        fx_path.write_text(json.dumps(fx, indent=1) + "\n", encoding="utf-8")

        rep = Report("Website data export")
        rep.add("summary", "Files written", pd.DataFrame({
            "file": [str(data_path), str(fx_path)],
            "records": [len(recs), len(fx)],
            "bytes": [data_path.stat().st_size, fx_path.stat().st_size],
        }))  # fmt: skip
        return rep

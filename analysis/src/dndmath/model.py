"""Parsed monster model built from raw 5etools JSON.

Parsing is deliberately conservative and every heuristic leaves a trace
(`Attack.excluded_damage`, `Monster.routine_note`) so results can be audited.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from fractions import Fraction

from dndmath.dice import Dice

SECTIONS = ("action", "bonus", "reaction", "legendary", "mythic")

NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "once": 1, "twice": 2,
    "thrice": 3,
}  # fmt: skip
_NUM = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)"

# ---------------------------------------------------------------- tag helpers

_TAG = re.compile(r"\{@(\w+)\s*([^{}]*)\}")
_TAG_DISPLAY = {
    "h": lambda a: "Hit: ",
    "hom": lambda a: "Hit or Miss: ",
    "hit": lambda a: f"+{a}" if not a.startswith("-") else a,
    "dc": lambda a: f"DC {a}",
    "recharge": lambda a: f"(Recharge {a or 6}-6)" if a and a != "6" else "(Recharge 6)",
    "atkr": lambda a: "Attack Roll:",
    "atk": lambda a: "Attack:",
    "actSave": lambda a: f"{a.title()} Saving Throw:",
    "actSaveFail": lambda a: "Failure:",
    "actSaveSuccess": lambda a: "Success:",
    "actSaveSuccessOrFail": lambda a: "Failure or Success:",
}


def strip_tags(text: str) -> str:
    """Render 5etools {@tag ...} markup as plain text."""

    def repl(m: re.Match) -> str:
        tag, arg = m.group(1), m.group(2).strip()
        if tag in _TAG_DISPLAY:
            return _TAG_DISPLAY[tag](arg)
        parts = arg.split("|")
        return parts[2] if len(parts) >= 3 and parts[2] else parts[0]

    prev = None
    while prev != text:
        prev, text = text, _TAG.sub(repl, text)
    return text


def flatten_entries(entries) -> list[str]:
    out: list[str] = []
    for e in entries or []:
        if isinstance(e, str):
            out.append(e)
        elif isinstance(e, dict):
            if isinstance(e.get("entry"), str):
                out.append(e["entry"])
            out += flatten_entries(e.get("entries") or e.get("items") or [])
    return out


def norm_name(name: str) -> str:
    name = strip_tags(name)
    name = re.sub(r"\(.*?\)", "", name)
    name = re.sub(r"[^a-z0-9 ]", "", name.lower())
    return re.sub(r"\s+", " ", name).strip()


def parse_cr(cr) -> tuple[float | None, str | None]:
    if cr is None:
        return None, None
    if isinstance(cr, dict):
        cr = cr.get("cr")
    try:
        return float(Fraction(cr)), cr
    except (TypeError, ValueError):
        return None, str(cr)


def parse_ac(ac) -> int | None:
    if not ac:
        return None
    first = ac[0]
    if isinstance(first, int):
        return first
    if isinstance(first, dict) and isinstance(first.get("ac"), int):
        return first["ac"]
    return None


# ------------------------------------------------------------------- attacks

_ATK = re.compile(r"\{@atkr? ([^}]*)\}")
_HIT = re.compile(r"\{@hit (-?\d+)\}")
_DMG = re.compile(r"\{@damage ([^}]*)\}")
_CONDITIONAL = re.compile(r"\b(if|while|when|unless|against)\b", re.I)


_DTYPE = re.compile(r"^\s*\)?\s*([A-Za-z]+)(?:,? or [A-Za-z]+)*\s+damage", re.I)


def _damage_type(after: str) -> str:
    m = _DTYPE.match(after)
    return m.group(1).lower() if m else "unknown"


def parse_hit_damage(hit_text: str) -> tuple[Dice, list[str], list[tuple[Dice, str]]]:
    """Damage dealt on a hit.

    Includes the first damage expression plus any "plus X (NdM) Type damage"
    riders. Excludes alternatives ("or 7 (2d4) if two-handed"), conditional
    riders ("plus 2 (1d4) if the attack had Advantage") and damage that appears
    later in follow-on effects. Returns (total, excluded fragments for auditing,
    [(dice, damage type)] components). "Fire or Lightning" records the first type.
    """
    tags = list(_DMG.finditer(hit_text))
    if not tags:
        plain = strip_tags(hit_text)
        m = re.match(r"\s*(\d+)\b", plain)
        if not m:
            return Dice(), [], []
        d = Dice.constant(int(m.group(1)))
        return d, [], [(d, _damage_type(plain[m.end() :]))]
    total = Dice()
    excluded: list[str] = []
    components: list[tuple[Dice, str]] = []
    for i, t in enumerate(tags):
        prev_end = tags[i - 1].end() if i else 0
        nxt = tags[i + 1].start() if i + 1 < len(tags) else len(hit_text)
        before = strip_tags(hit_text[prev_end : t.start()])
        # the rider's own clause: up to the next comma/semicolon/full stop
        after = re.split(r"[,;]|\.(?:\s|$)", strip_tags(hit_text[t.end() : nxt]))[0]
        expr = Dice.parse(t.group(1))
        dtype = _damage_type(after)
        if i == 0:
            total = expr
            components.append((expr, dtype))
            continue
        is_rider = re.search(r"\bplus\b", before) and "." not in before
        alt = re.search(r"\bor\b|\binstead\b", before)
        if is_rider and not alt and not _CONDITIONAL.search(after):
            total = total + expr
            components.append((expr, dtype))
        else:
            excluded.append(f"{t.group(1)} [{before.strip()[-30:]} ... {after.strip()[:40]}]")
    return total, excluded, components


@dataclass
class Attack:
    name: str
    section: str  # action / bonus / reaction / legendary / mythic
    kinds: tuple[str, ...]  # 'm', 'r'
    to_hit: int
    damage: Dice
    excluded_damage: list[str] = field(default_factory=list)
    text: str = ""
    components: tuple[tuple[Dice, str], ...] = ()  # (dice, damage type) per included part

    def __post_init__(self):
        if not self.components:
            self.components = ((self.damage, "unknown"),)

    @property
    def damage_types(self) -> str:
        return ",".join(t for _, t in self.components)

    @property
    def mean_damage(self) -> float:
        return self.damage.mean

    @classmethod
    def from_action(cls, action: dict, section: str) -> Attack | None:
        text = " ".join(flatten_entries(action.get("entries")))
        atk, hit = _ATK.search(text), _HIT.search(text)
        auto = bool(atk) and not hit and re.search(r"automatic(?:ally)? hit", text, re.I)
        if not atk or not (hit or auto):
            return None
        to_hit = int(hit.group(1)) if hit else AUTO_HIT
        kinds = tuple(k.strip()[0] for k in atk.group(1).split(","))
        hit_text = text.split("{@h}", 1)[1] if "{@h}" in text else ""
        hit_text = hit_text.split("{@hom}", 1)[0]
        damage, excluded, components = parse_hit_damage(hit_text)
        return cls(
            name=strip_tags(action.get("name", "?")),
            section=section,
            kinds=kinds,
            to_hit=to_hit,
            damage=damage,
            excluded_damage=excluded,
            text=strip_tags(text),
            components=tuple(components),
        )


# to_hit sentinel for attacks that hit automatically (no roll: no miss, no crit, no Shield)
AUTO_HIT = 999

_SAVE = re.compile(r"\{@actSave (\w+)\}")
_SAVE_DC = re.compile(r"\{@dc (\d+)\}")
_RECHARGE = re.compile(r"\{@recharge ?(\d*)\}")


@dataclass
class SaveAction:
    """An action that forces a saving throw (breath weapon, aura, ...)."""

    name: str
    section: str
    ability: str
    dc: int | None
    damage: Dice  # on a failed save
    components: tuple[tuple[Dice, str], ...]
    half_on_success: bool
    recharge: int | None  # e.g. 5 for "Recharge 5-6"
    limited: bool  # x/Day etc.
    text: str = ""
    unavoidable: bool = False  # damage lands regardless of the save (save only avoids a rider)

    @property
    def mean_damage(self) -> float:
        return self.damage.mean

    @classmethod
    def from_action(cls, action: dict, section: str) -> SaveAction | None:
        text = " ".join(flatten_entries(action.get("entries")))
        save = _SAVE.search(text)
        if not save:
            return None
        dc = _SAVE_DC.search(text)
        fail = text.split("{@actSaveFail}", 1)[1] if "{@actSaveFail}" in text else ""
        fail = re.split(r"\{@actSave(?:Success|SuccessOrFail)\}", fail)[0]
        damage, _, components = parse_hit_damage(fail) if "{@damage" in fail else (Dice(), [], [])
        success = text.split("{@actSaveSuccess}", 1)[1] if "{@actSaveSuccess}" in text else ""
        raw_name = action.get("name", "?")
        rc = _RECHARGE.search(raw_name)
        return cls(
            name=strip_tags(raw_name),
            section=section,
            ability=save.group(1),
            dc=int(dc.group(1)) if dc else None,
            damage=damage,
            components=tuple(components),
            half_on_success=bool(re.match(r"\s*Half damage", strip_tags(success), re.I)),
            recharge=int(rc.group(1) or 6) if rc else None,
            limited=bool(re.search(r"/Day|\d/", raw_name)),
            text=strip_tags(text),
        )

    @classmethod
    def from_legacy_action(cls, action: dict, section: str) -> SaveAction | None:
        """Older-book wordings:

        * "...must make a {@dc 24} Dexterity saving throw, taking 91 ({@damage 26d6}) fire
          damage on a failed save, or half as much damage on a successful one."
        * "...must make a {@dc 26} Dexterity saving throw. On a failed save, the creature
          takes 78 ({@damage 12d12}) fire damage. On a successful save, ... half as much."
        * "Every creature in that area takes 45 radiant damage. Each creature ... must
          succeed on a {@dc 20} Wisdom saving throw or be stunned" (damage unavoidable).

        Only damaging saves are returned."""
        text = " ".join(flatten_entries(action.get("entries")))
        m = _LEGACY_SAVE.search(text)
        if not m:
            return None
        rest = text[m.end() :]
        unavoidable = False
        after_fail = re.match(r"\.\s*On a failed save,?", rest)
        if after_fail:
            fail = re.split(r"\.(?:\s|$)", rest[after_fail.end() :])[0]
        else:
            fail = re.split(r"on a failed save|\.(?:\s|$)", rest)[0]
        if not re.search(r"\{@damage|\b\d+ \w+ damage", fail):
            # damage dealt before the save is mentioned, with no save against it
            before = re.split(r"\.(?:\s|$)", text[: m.start()])
            hits = [s for s in before if re.search(r"\btakes? \d+", s)]
            if not hits:
                return None
            fail = hits[-1][re.search(r"\btakes? ", hits[-1]).end() :]
            unavoidable = True
        damage, _, components = parse_hit_damage(fail[re.search(r"\d", fail).start() :])
        if damage.mean <= 0:
            return None
        raw_name = action.get("name", "?")
        rc = _RECHARGE.search(raw_name)
        return cls(
            name=strip_tags(raw_name),
            section=section,
            ability=m.group(2)[:3].lower(),
            dc=int(m.group(1)),
            damage=damage,
            components=tuple(components),
            half_on_success=not unavoidable and bool(re.search(r"half as much damage", rest)),
            recharge=int(rc.group(1) or 6) if rc else None,
            limited=bool(re.search(r"/Day|\d/", raw_name)),
            text=strip_tags(text),
            unavoidable=unavoidable,
        )


_LEGACY_SAVE = re.compile(
    r"\{@dc (\d+)\}\s*(Strength|Dexterity|Constitution|Intelligence|Wisdom|Charisma) saving throw"
)


# -------------------------------------------------------------- multiattack


def _match_attack(name: str, attacks: list[Attack]) -> Attack | None:
    key = norm_name(name)
    if not key:
        return None
    for a in attacks:
        if norm_name(a.name) == key:
            return a
    for a in attacks:
        n = norm_name(a.name)
        if n.rstrip("s") == key.rstrip("s") or key.startswith(n + " ") or n.startswith(key + " "):
            return a
    return None


def _options(text: str, attacks: list[Attack]) -> list[Attack]:
    parts = re.split(r",\s*(?:or\s+|and\s+)?|\s+or\s+|\s+and\s+", text)
    return [a for p in parts if (a := _match_attack(p, attacks))]


def _best(pool: list[Attack]) -> Attack:
    return max(pool, key=lambda a: (a.mean_damage, a.to_hit))


def parse_routine(
    ma_text: str,
    attacks: list[Attack],
    full_text: str = "",
    allowed: list[Attack] | None = None,
) -> tuple[list[tuple[Attack, int]], str]:
    """Interpret Multiattack text as [(attack, count)].

    Only the first sentence is used; "It can replace one attack with..." options
    are ignored. Generic "makes two attacks, using A or B" picks the strongest
    of the listed options.

    `allowed` restricts which attacks may be used (e.g. ranged only): named
    attacks outside it are dropped (not substituted), option lists are filtered.
    """
    main = re.split(r"(?<=\.)\s+", strip_tags(ma_text).strip())[0]
    ok_ids = None if allowed is None else {id(a) for a in allowed}

    def ok(a: Attack | None) -> bool:
        return a is not None and (ok_ids is None or id(a) in ok_ids)

    pool_all = attacks if allowed is None else allowed
    action_attacks = [a for a in pool_all if a.section == "action"] or pool_all
    routine: list[tuple[Attack, int]] = []
    notes: set[str] = set()

    if "as many" in main:  # e.g. hydra: "as many Bite attacks as it has heads"
        heads = re.search(rf"\b({_NUM}) heads\b", full_text, re.I)
        n = NUM_WORDS.get(heads.group(1).lower(), 1) if heads else 1
        named = re.search(r"as many (.+?) attacks? as", main)
        a = _match_attack(named.group(1), attacks) if named else None
        if a:
            return ([(a, n)] if ok(a) else []), "multiattack:variable"

    for m in re.finditer(rf"\b({_NUM})\s+(?:([^.;:\d]+?)\s+)?attacks?\b", main, re.I):
        word = m.group(1).lower()
        n = int(word) if word.isdigit() else NUM_WORDS[word]
        name = m.group(2)
        if name and re.fullmatch(r"(?:melee|ranged|weapon|other|more|additional)( \w+)?", name, re.I):
            name = None
        if name:
            a = _match_attack(name, attacks)
            if a:
                if ok(a):
                    routine.append((a, n))
                continue
            all_opts = _options(name, attacks)
            if all_opts:
                opts = [o for o in all_opts if ok(o)]
                if opts:
                    routine.append((_best(opts), n))
                notes.add("choice")
                continue
            notes.add("unknown-name")
        tail = re.match(
            r"\s*,?\s*(?:using|with (?:its |their |his |her )?)(.+?)(?: in any combination|[,.;]|$)",
            main[m.end() :],
        )
        all_opts = _options(tail.group(1), attacks) if tail else []
        opts = [o for o in all_opts if ok(o)]
        if all_opts:
            if opts:
                routine.append((_best(opts), n))
            notes.add("choice")
        elif action_attacks:
            routine.append((_best(action_attacks), n))
            notes.add("generic")

    for m in re.finditer(r"\buses (.+?) (twice|three times|four times)\b", main):
        count = {"twice": 2, "three times": 3, "four times": 4}[m.group(2)]
        a = _match_attack(m.group(1), attacks)
        if ok(a):
            routine.append((a, count))

    if not routine:
        if not action_attacks:
            return [], "multiattack:no-attacks"
        return [(_best(action_attacks), 1)], "multiattack:unparsed"
    return routine, "multiattack" + (":" + "+".join(sorted(notes)) if notes else "")


# ------------------------------------------------------------------- monster


@dataclass
class Monster:
    name: str
    source: str
    cr: float | None
    cr_str: str | None
    ac: int | None
    hp: int | None
    attacks: list[Attack]
    routine: list[tuple[Attack, int]]
    routine_note: str
    save_actions: list[str]  # names of actions that force saving throws
    raw: dict = field(repr=False)
    saves: list[SaveAction] = field(default_factory=list)  # parsed save-based actions
    multiattack_text: str = ""
    trait_text: str = ""

    def routine_for(self, kinds: frozenset[str] | None) -> list[tuple[Attack, int]]:
        """Attack routine using only attacks of these kinds ('m' melee, 'r' ranged).

        Attacks usable both ways (e.g. javelins) count as either. Returns [] if the
        monster has no such attack.
        """
        if kinds is None:
            return self.routine
        allowed = [a for a in self.attacks if set(a.kinds) & kinds]
        if not allowed:
            return []
        if self.multiattack_text:
            r, _ = parse_routine(self.multiattack_text, self.attacks, self.trait_text, allowed)
            if r:
                return r
        act = [a for a in allowed if a.section == "action"]
        return [(_best(act), 1)] if act else []

    @property
    def best_save(self) -> SaveAction | None:
        """The damaging save action with the highest failed-save damage."""
        dmg = [s for s in self.saves if s.mean_damage > 0]
        return max(dmg, key=lambda s: s.mean_damage) if dmg else None

    @classmethod
    def from_raw(cls, raw: dict) -> Monster:
        attacks: list[Attack] = []
        save_actions: list[str] = []
        saves: list[SaveAction] = []
        multiattack = None
        legacy_format = "{@actSave" not in json.dumps(raw)  # 2014-era stat block wording
        for section in SECTIONS:
            for act in raw.get(section) or []:
                if not isinstance(act, dict):
                    continue
                if section == "action" and norm_name(act.get("name", "")).startswith("multiattack"):
                    multiattack = act
                    continue
                atk = Attack.from_action(act, section)
                if atk:
                    attacks.append(atk)
                elif "{@actSave" in json.dumps(act):
                    save_actions.append(f"{section}:{strip_tags(act.get('name', '?'))}")
                    sv = SaveAction.from_action(act, section)
                    if sv:
                        saves.append(sv)
                elif legacy_format and "saving throw" in json.dumps(act):
                    sv = SaveAction.from_legacy_action(act, section)
                    if sv:
                        save_actions.append(f"{section}:{strip_tags(act.get('name', '?'))}")
                        saves.append(sv)

        action_attacks = [a for a in attacks if a.section == "action"]
        full = strip_tags(json.dumps(raw.get("trait", [])))
        text = " ".join(flatten_entries(multiattack.get("entries"))) if multiattack else ""
        if multiattack:
            routine, note = parse_routine(text, attacks, full)
        elif action_attacks:
            routine, note = [(_best(action_attacks), 1)], "single"
        else:
            routine, note = [], "no-attacks"

        cr, cr_str = parse_cr(raw.get("cr"))
        return cls(
            name=raw["name"],
            source=raw["source"],
            cr=cr,
            cr_str=cr_str,
            ac=parse_ac(raw.get("ac")),
            hp=(raw.get("hp") or {}).get("average"),
            attacks=attacks,
            routine=routine,
            routine_note=note,
            save_actions=save_actions,
            raw=raw,
            saves=saves,
            multiattack_text=text,
            trait_text=full,
        )

    # ---- convenience aggregates
    @property
    def attacks_per_round(self) -> int:
        return sum(n for _, n in self.routine)

    @property
    def routine_to_hit(self) -> float | None:
        """Attack-count-weighted mean to-hit of the routine."""
        n = self.attacks_per_round
        return sum(a.to_hit * c for a, c in self.routine) / n if n else None

    @property
    def max_to_hit(self) -> int | None:
        return max((a.to_hit for a in self.attacks), default=None)

    @property
    def routine_raw_damage(self) -> float:
        """Damage per round if every attack hits (no crits)."""
        return sum(a.mean_damage * c for a, c in self.routine)

    def routine_str(self) -> str:
        return ", ".join(f"{c}x {a.name} (+{a.to_hit}, {a.damage})" for a, c in self.routine)

"""Flat pandas views of parsed monsters, for ad hoc analysis and CSV export."""

from __future__ import annotations

import pandas as pd

from dndmath.model import Monster


def parse_bands(spec: str) -> list[tuple[float, float, str]]:
    """'0-1,2-4,5-8' -> [(0, 1, '0-1'), (2, 4, '2-4'), ...] (inclusive bounds)."""
    out = []
    for part in spec.split(","):
        lo, hi = part.strip().split("-")
        out.append((float(lo), float(hi), f"CR {part.strip()}"))
    return out


def band_of(cr: float | None, bands: list[tuple[float, float, str]]) -> str | None:
    if cr is None:
        return None
    for lo, hi, label in bands:
        if lo <= cr <= hi:
            return label
    return None


def monsters_frame(monsters: list[Monster], bands: list | None = None) -> pd.DataFrame:
    rows = []
    for m in monsters:
        rows.append(
            {
                "name": m.name,
                "source": m.source,
                "cr": m.cr,
                "cr_str": m.cr_str,
                "band": band_of(m.cr, bands) if bands else None,
                "ac": m.ac,
                "hp": m.hp,
                "n_attacks_defined": len(m.attacks),
                "attacks_per_round": m.attacks_per_round,
                "routine_to_hit": m.routine_to_hit,
                "max_to_hit": m.max_to_hit,
                "routine_raw_damage": m.routine_raw_damage,
                "n_save_actions": len(m.save_actions),
                "routine_note": m.routine_note,
                "routine": m.routine_str(),
            }
        )
    df = pd.DataFrame(rows)
    if bands:
        df["band"] = pd.Categorical(df["band"], [b[2] for b in bands], ordered=True)
    return df


def attacks_frame(monsters: list[Monster]) -> pd.DataFrame:
    rows = []
    for m in monsters:
        used = {id(a): n for a, n in m.routine}
        for a in m.attacks:
            rows.append(
                {
                    "monster": m.name,
                    "source": m.source,
                    "cr": m.cr,
                    "attack": a.name,
                    "section": a.section,
                    "kinds": ",".join(a.kinds),
                    "to_hit": a.to_hit,
                    "damage": str(a.damage),
                    "damage_types": a.damage_types,
                    "mean_damage": a.mean_damage,
                    "routine_count": used.get(id(a), 0),
                    "excluded_damage": " | ".join(a.excluded_damage),
                }
            )
    return pd.DataFrame(rows)

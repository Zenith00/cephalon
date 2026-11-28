"""Dump parsed monsters and attacks as CSV (for spreadsheets / pandas / auditing the parser)."""

from __future__ import annotations

from dndmath.analyses import Analysis, register
from dndmath.frames import attacks_frame, monsters_frame
from dndmath.report import Report


@register
class Export(Analysis):
    name = "export"
    help = "write monsters.csv and attacks.csv with parsed stats"

    def run(self, monsters, args) -> Report:
        rep = Report("Parsed monster data")
        mdf = monsters_frame(monsters, args.bands)
        adf = attacks_frame(monsters)
        rep.add("monsters", "Monsters", mdf, show=False)
        rep.add("attacks", "Attacks", adf, show=False)
        notes = mdf["routine_note"].value_counts().rename("monsters").to_frame()
        rep.add("routine_notes", "How each monster's attack routine was determined", notes)
        return rep

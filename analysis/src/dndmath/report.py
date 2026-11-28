"""Analysis output: titled tables rendered to markdown and saved as CSV."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd


@dataclass
class Table:
    key: str  # used as the CSV filename
    title: str
    df: pd.DataFrame
    note: str = ""
    floatfmt: str = ".2f"
    show: bool = True  # print in terminal / report.md (always saved as CSV)


@dataclass
class Report:
    title: str
    tables: list[Table] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, *args, **kwargs) -> Table:
        t = Table(*args, **kwargs)
        self.tables.append(t)
        return t

    def to_markdown(self) -> str:
        out = [f"# {self.title}", ""]
        for t in self.tables:
            if not t.show:
                continue
            out += [f"## {t.title}", ""]
            if t.note:
                out += [t.note, ""]
            out += [t.df.to_markdown(floatfmt=t.floatfmt, missingval=""), ""]
        if self.notes:
            out += ["## Notes", ""] + [f"- {n}" for n in self.notes] + [""]
        return "\n".join(out)

    def save(self, outdir: Path) -> None:
        outdir.mkdir(parents=True, exist_ok=True)
        for t in self.tables:
            t.df.to_csv(outdir / f"{t.key}.csv")
        (outdir / "report.md").write_text(self.to_markdown(), encoding="utf-8")

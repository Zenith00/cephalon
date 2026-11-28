"""Analysis registry.

To add an analysis, create a module in this package with a class like::

    @register
    class MyAnalysis(Analysis):
        name = "my-thing"
        help = "one-line description"

        def add_arguments(self, p): p.add_argument("--foo", type=int, default=1)

        def run(self, monsters, args) -> Report: ...

then import it at the bottom of this file. It becomes `dndmath my-thing`.
Common options (sublist, CR bands, output dir) are handled by the CLI;
`args.bands` holds the parsed CR bands.
"""

from __future__ import annotations

import argparse

from dndmath.model import Monster
from dndmath.report import Report

REGISTRY: dict[str, Analysis] = {}


class Analysis:
    name: str = ""
    help: str = ""

    def add_arguments(self, p: argparse.ArgumentParser) -> None:
        pass

    def run(self, monsters: list[Monster], args: argparse.Namespace) -> Report:
        raise NotImplementedError


def register(cls: type[Analysis]) -> type[Analysis]:
    REGISTRY[cls.name] = cls()
    return cls


from dndmath.analyses import ac, builds, damage_types, export, web_data  # noqa: E402,F401

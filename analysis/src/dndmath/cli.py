"""Command line entry point: `uv run dndmath <analysis> [options]`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dndmath.analyses import REGISTRY
from dndmath.data import DEFAULT_CACHE, load_monsters
from dndmath.frames import parse_bands

DEFAULT_BANDS = "0-1,2-4,5-8,9-12,13-16,17-20,21-30"


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    g = common.add_argument_group("data")
    g.add_argument("--sublist", default="dnd_2024_maths.json",
                   help="5etools bestiary sublist export (default: dnd_2024_maths.json)")
    g.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    g.add_argument("--refresh", action="store_true", help="re-download 5etools data")
    g.add_argument("--include-no-cr", action="store_true",
                   help="keep creatures without a CR (summon-spell stat blocks)")
    g.add_argument("--sources", help="only these sources, comma-separated (e.g. XMM,FRAiF)")
    g.add_argument("--bands", default=DEFAULT_BANDS,
                   help=f"CR bands, inclusive (default {DEFAULT_BANDS})")
    g.add_argument("--out", type=Path, help="output directory (default output/<analysis>)")
    g.add_argument("--quiet", action="store_true", help="don't print the report")  # fmt: skip

    parser = argparse.ArgumentParser(prog="dndmath", description=__doc__)
    sub = parser.add_subparsers(dest="analysis", required=True)
    for name, analysis in REGISTRY.items():
        p = sub.add_parser(name, help=analysis.help, parents=[common])
        analysis.add_arguments(p)
    return parser


def main(argv: list[str] | None = None) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    args.bands = parse_bands(args.bands)
    monsters = load_monsters(args.sublist, args.cache_dir, args.refresh, args.include_no_cr)
    if args.sources:
        keep = {s.strip().lower() for s in args.sources.split(",")}
        monsters = [m for m in monsters if m.source.lower() in keep]
    analysis = REGISTRY[args.analysis]
    report = analysis.run(monsters, args)
    out = args.out or Path("output") / analysis.name
    report.save(out)
    if not args.quiet:
        print(report.to_markdown())
    print(f"\nsaved {len(report.tables)} tables + report.md to {out}", file=sys.stderr)


if __name__ == "__main__":
    main()

"""Loading 5etools bestiary data: download/cache source files and resolve sublists."""

from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from dndmath.model import Monster

BASE_URL = "https://raw.githubusercontent.com/5etools-mirror-3/5etools-src/main/data/bestiary/"
DEFAULT_CACHE = Path("data/cache")


def _download(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"downloading {url}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "dndmath"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        dest.write_bytes(resp.read())


def _cached_json(name: str, cache_dir: Path, refresh: bool) -> dict:
    path = cache_dir / name
    if refresh or not path.exists():
        _download(BASE_URL + name, path)
    return json.loads(path.read_text(encoding="utf-8"))


def bestiary_index(cache_dir: Path = DEFAULT_CACHE, refresh: bool = False) -> dict[str, str]:
    """Map of source abbreviation (lowercased) -> bestiary filename."""
    idx = _cached_json("index.json", cache_dir, refresh)
    return {k.lower(): v for k, v in idx.items()}


def load_source(source: str, cache_dir: Path = DEFAULT_CACHE, refresh: bool = False) -> list[dict]:
    """Raw monster dicts for one source (e.g. 'XMM')."""
    fname = bestiary_index(cache_dir).get(source.lower())
    if fname is None:
        raise KeyError(f"unknown bestiary source {source!r}")
    return _cached_json(fname, cache_dir, refresh).get("monster", [])


def parse_hash(h: str) -> tuple[str, str]:
    """'adult%20red%20dragon_xmm' -> ('adult red dragon', 'xmm')."""
    name, source = h.rsplit("_", 1)
    return urllib.parse.unquote(name).lower(), source.lower()


def _resolve_copy(raw: dict, lookup: dict[tuple[str, str], dict]) -> dict:
    """Minimal support for 5etools `_copy` inheritance (base merged with overrides).

    `_mod` operations (text replacement etc.) are not applied.
    """
    if "_copy" not in raw:
        return raw
    ref = raw["_copy"]
    base = lookup.get((ref["name"].lower(), ref["source"].lower()))
    if base is None:
        print(f"warning: cannot resolve _copy base for {raw['name']}", file=sys.stderr)
        return raw
    if "_mod" in ref:
        print(f"warning: ignoring _mod on {raw['name']}", file=sys.stderr)
    merged = dict(_resolve_copy(base, lookup))
    merged.update({k: v for k, v in raw.items() if k != "_copy"})
    return merged


def load_raw_sublist(
    sublist_path: str | Path, cache_dir: Path = DEFAULT_CACHE, refresh: bool = False
) -> list[dict]:
    """Resolve a 5etools bestiary sublist export to raw monster dicts."""
    sub = json.loads(Path(sublist_path).read_text(encoding="utf-8"))
    keys = [parse_hash(item["h"]) for item in sub["items"]]
    lookup: dict[tuple[str, str], dict] = {}
    for source in sorted({s for _, s in keys}):
        for m in load_source(source, cache_dir, refresh):
            lookup[(m["name"].lower(), m["source"].lower())] = m
    out = []
    for key in keys:
        if key not in lookup:
            print(f"warning: {key} not found in bestiary data", file=sys.stderr)
            continue
        out.append(_resolve_copy(lookup[key], lookup))
    return out


def load_monsters(
    sublist_path: str | Path = "dnd_2024_maths.json",
    cache_dir: Path = DEFAULT_CACHE,
    refresh: bool = False,
    include_no_cr: bool = False,
) -> list[Monster]:
    """Load and parse every monster in the sublist."""
    monsters = [Monster.from_raw(r) for r in load_raw_sublist(sublist_path, cache_dir, refresh)]
    if not include_no_cr:
        monsters = [m for m in monsters if m.cr is not None]
    return monsters

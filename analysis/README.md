# dndmath

Monster math for D&D 2024, driven by a 5etools bestiary sublist export
(`dnd_2024_maths.json`). The sublist only holds monster references; stat blocks
are downloaded once from the 5etools data mirror into `data/cache/`.

## Usage

```powershell
uv run dndmath ac                    # AC / Shield / HP analysis -> output/ac/
uv run dndmath ac --hp-ac 15,19 --shield-slots 3 --roll adv
uv run dndmath ac --bands "0-4,5-10,11-16,17-30" --sources XMM
uv run dndmath export                # monsters.csv + attacks.csv -> output/export/
uv run dndmath builds                # build survivability comparison -> output/builds/
uv run dndmath damage-types          # Rage vs Absorb Elements vs Shield -> output/damage-types/
uv run dndmath web-data              # ../public/data/monsters.json + ../tests/fixtures (the website)
uv run dndmath <analysis> --help
uv run pytest
```

Each run prints a markdown report and writes every table as CSV plus `report.md`.

## Layout

| module | purpose |
|---|---|
| `data.py` | download/cache 5etools files, resolve sublist hashes (`load_monsters`) |
| `model.py` | `Monster` / `Attack` parsing: to-hit, hit damage (riders vs conditional), Multiattack routine |
| `dice.py` | `Dice` expressions with exact PMFs and crit doubling |
| `combat.py` | hit chance (adv/dis), expected damage, exact per-round damage distributions, Shield, rounds-to-drop |
| `frames.py` | pandas views (`monsters_frame`, `attacks_frame`) and CR banding |
| `report.py` | `Report`/`Table` -> markdown + CSV |
| `analyses/` | one module per analysis, auto-registered as a CLI subcommand |

## Adding an analysis

Create `src/dndmath/analyses/my_thing.py`:

```python
from dndmath.analyses import Analysis, register
from dndmath.frames import monsters_frame
from dndmath.report import Report

@register
class MyThing(Analysis):
    name = "my-thing"
    help = "what it does"

    def add_arguments(self, p):
        p.add_argument("--foo", type=int, default=1)

    def run(self, monsters, args):
        df = monsters_frame(monsters, args.bands)
        rep = Report("My thing")
        rep.add("by_band", "Something by CR band", df.groupby("band", observed=True)["hp"].mean().to_frame())
        return rep
```

and add it to the import line at the bottom of `analyses/__init__.py`.
For ad hoc work in a notebook or REPL: `from dndmath import load_monsters, monsters_frame`.

## Parsing caveats

* Routine = the Multiattack's first sentence. "Can replace one attack with..."
  options are ignored. "Using A or B" picks the higher-damage option. Monsters
  without a Multiattack use their best single attack.
* Hit damage = base damage plus "plus X (NdM)" riders. Alternatives
  ("or ... two-handed / if Bloodied"), conditional riders ("if it had
  Advantage") and follow-on or ongoing damage are excluded and listed in
  `attacks.csv:excluded_damage`.
* Saving-throw actions, bonus actions, reactions and legendary actions are not
  part of the damage routine.
* Creatures without a CR (summon-spell stat blocks) are dropped unless you pass `--include-no-cr`.

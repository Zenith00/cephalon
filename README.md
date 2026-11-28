# Cephalon: Survival Lab

How long does a D&D 2024 build stay standing against real stat blocks? The site does
exact dice math (no simulation noise) over 690 monsters from the 2024 sources: to-hit,
crits, damage types and resistances, Multiattack routines, breath weapons and saves,
the Shield and Absorb Elements reactions, and Advantage/Disadvantage.

- **Duel**: one monster against every build. Survival curve by round, and the
  distribution of damage from one round of attacks.
- **Across CR**: every monster, each fought at level = its CR. Expected rounds survived,
  likelihood of still being up, or rounds relative to another build.
- **AC & to-hit**: monster to-hit by CR, hit chance by your AC, and what one more point
  of AC is worth.

Builds are editable, start from presets, and are saved in the browser.

A few headline monsters from older books (Red Greatwyrm, Marut, Elder Tempest) are
listed in `analysis/extra_monsters.json`. They can be picked in Duel and optionally
counted in Across CR; the AC charts and the Python reports stay 2024-only. To add more,
put their 5etools hashes (`name_source`, e.g. `marut_mpmm`) in that file and run
`npm run data`.

## Layout

| path | what |
|---|---|
| `src/engine.ts` | survival engine: dice distributions, attack rounds, Shield, saves, survival curves (pure, no DOM) |
| `src/model.ts` | monsters, builds and presets, level schedules, running a fight |
| `src/charts.ts` | dependency-free SVG line charts (hover, legend, table view) |
| `src/main.ts`, `index.html`, `src/styles.css` | the UI |
| `public/data/monsters.json` | parsed monster data (generated) |
| `tests/` | engine tests, including parity with the Python model (`tests/fixtures/survival.json`, generated) |
| `analysis/` | the `dndmath` Python package: parses the 5etools bestiary, runs the analyses, exports the site data |

## Develop

```sh
npm install
npm run dev        # http://localhost:10020
npm test           # engine tests + Python parity fixtures
npm run build      # static site in dist/
```

## Regenerate the data

The monster list is the 5etools sublist in `analysis/dnd_2024_maths.json`. Stat blocks
are downloaded once from the 5etools data mirror into `analysis/data/cache/`.

```sh
npm run data       # = cd analysis && uv run dndmath web-data
```

This rewrites `public/data/monsters.json` and the parity fixtures. Commit both.

The analysis package also has its own command-line reports:

```sh
cd analysis
uv run dndmath ac              # value of AC / Shield by CR and HP
uv run dndmath builds          # build survivability comparison
uv run dndmath damage-types    # damage type mix, Rage vs Absorb Elements vs Shield
uv run dndmath export          # monsters.csv / attacks.csv for spreadsheets
uv run pytest
```

See `analysis/README.md` for how to add an analysis.

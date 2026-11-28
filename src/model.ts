/** Monsters, builds and presets, and running a fight between them. */
import {
  RESIST_GROUPS, expectedRoutine, meanDamage, saveFailProb, survival, expectedRounds,
  type Attack, type Component, type DiceTerm, type Opener, type Pmf, type ResistGroup,
  type RollMode, type Routine, type SaveAbility,
} from "./engine";

export const ABILITIES = ["str", "dex", "con", "int", "wis", "cha"] as const;
export type Ability = (typeof ABILITIES)[number];
export const DAMAGE_TYPES = [
  "bludgeoning", "piercing", "slashing", "acid", "cold", "fire", "lightning", "thunder",
  "necrotic", "poison", "psychic", "radiant", "force",
];

/* ---------------------------------------------------------------- monsters */

type RawComp = [DiceTerm[], number, string];
export interface MonsterRecord {
  n: string; s: string; cr: number; crs: string; ac: number | null; hp: number | null;
  atk: [string, number, string, RawComp[]][];
  rt: [number, number][]; rm: [number, number][]; rr: [number, number][];
  sv: { n: string; ab: string; dc: number | null; c: RawComp[]; half: boolean; re: number | null; lim: boolean; auto?: boolean } | null;
  x?: number; // 1 = extra monster from an older book (Duel only by default)
}
export interface Monster {
  name: string; src: string; cr: number; crs: string; ac: number | null; hp: number | null;
  extra: boolean;
  atks: Attack[];
  rt: Routine; // all attacks
  rm: Routine; // melee (or thrown) attacks only
  rr: Routine; // ranged (or thrown) attacks only
  sv: SaveAbility | null;
}
const comps = (cs: RawComp[]): Component[] => cs.map(([terms, flat, type]) => ({ terms, flat, type }));

export function prepMonster(r: MonsterRecord): Monster {
  const atks: Attack[] = r.atk.map(([name, toHit, kinds, cs]) => ({ name, toHit, kinds, comps: comps(cs) }));
  const R = (arr: [number, number][]): Routine => arr.map(([i, n]) => ({ a: atks[i], n }));
  return {
    name: r.n, src: r.s, cr: r.cr, crs: r.crs, ac: r.ac, hp: r.hp, extra: !!r.x, atks,
    rt: R(r.rt), rm: R(r.rm), rr: R(r.rr),
    sv: r.sv && {
      name: r.sv.n, ab: r.sv.ab, dc: r.sv.dc, comps: comps(r.sv.c), half: r.sv.half, re: r.sv.re, lim: r.sv.lim,
      auto: !!r.sv.auto,
    },
  };
}

/* ---------------------------------------------------------------- builds */

export type Reach = "all" | "m" | "r";
export type ShieldMode = "none" | "slots" | "always";
/** A build as the user edits it (plain JSON, saved in localStorage). */
export interface Build {
  id: number;
  slot: number; // colour slot 0-7, fixed for the build's life
  on: boolean;
  open: boolean;
  name: string;
  hd: number;
  hpPerLevel: number;
  ac: string; // schedule, e.g. "18; 5:19"
  abil: Record<Ability, string>; // modifier schedules
  prof: Ability[];
  adv: Ability[];
  advFrom: number;
  resist: ResistGroup[];
  mode: RollMode;
  shield: ShieldMode;
  shieldSlots: number;
  absorb: number;
  reach: Reach;
  /** % chance each melee-only attack never reaches you (positioning, kiting, Mobile...). */
  avoidMelee: number;
}
export type BuildSpec = Omit<Build, "id" | "slot" | "on" | "open">;

const WIZ = { str: "-1", dex: "2", con: "2", int: "3; 4:4; 8:5", wis: "1", cha: "0" };
const BARB = { str: "3; 4:4; 16:5", dex: "2", con: "3; 8:4; 12:5; 20:7", int: "-1", wis: "1", cha: "0" };
const BARB_AC = "15; 8:16; 12:17; 20:19"; // Unarmored Defense: 10 + Dex 2 + Con
const DEFAULTS: BuildSpec = {
  name: "Build", hd: 8, hpPerLevel: 0, ac: "15", abil: { str: "0", dex: "0", con: "0", int: "0", wis: "0", cha: "0" },
  prof: [], adv: [], advFrom: 1, resist: [], mode: "normal", shield: "none", shieldSlots: 2, absorb: 0, reach: "all", avoidMelee: 0,
};
const spec = (s: Partial<BuildSpec>): BuildSpec => ({ ...DEFAULTS, ...s, abil: { ...DEFAULTS.abil, ...(s.abil ?? {}) } });

export const PRESETS: Record<string, { label: string; blurb: string; spec: BuildSpec }> = {
  wizard: { label: "Wizard", blurb: "Mage Armor (AC 15), Dex +2, Con +2", spec: spec({ name: "Wizard", hd: 6, ac: "15", abil: WIZ, prof: ["int", "wis"] }) },
  wizardShield: { label: "Wizard + Shield", blurb: "Mage Armor, 2 Shield casts a fight", spec: spec({ name: "Wizard + Shield", hd: 6, ac: "15", abil: WIZ, prof: ["int", "wis"], shield: "slots" }) },
  armoredFull: { label: "Armored Wizard + Shield + Absorb", blurb: "Medium armor + shield via dip/feats (AC 18, 19 from 5)", spec: spec({ name: "Armored Wizard + Shield + Absorb", hd: 6, ac: "18; 5:19", abil: WIZ, prof: ["int", "wis"], shield: "slots", absorb: 1 }) },
  armoredKite: { label: "Armored Wizard, kiting", blurb: "As above, only ranged attacks reach you", spec: spec({ name: "Armored Wizard, kiting", hd: 6, ac: "18; 5:19", abil: WIZ, prof: ["int", "wis"], shield: "slots", absorb: 1, reach: "r" }) },
  barbarian: { label: "Barbarian", blurb: "Unarmored Defense, Danger Sense from 2, no Rage", spec: spec({ name: "Barbarian", hd: 12, ac: BARB_AC, abil: BARB, prof: ["str", "con"], adv: ["dex"], advFrom: 2 }) },
  barbRage: { label: "Barbarian (Rage)", blurb: "Resists bludgeoning, piercing, slashing", spec: spec({ name: "Barbarian (Rage)", hd: 12, ac: BARB_AC, abil: BARB, prof: ["str", "con"], adv: ["dex"], advFrom: 2, resist: ["phys"] }) },
  barbReckless: { label: "Barbarian (Rage + Reckless)", blurb: "Monsters attack you with Advantage", spec: spec({ name: "Barbarian (Rage + Reckless)", hd: 12, ac: BARB_AC, abil: BARB, prof: ["str", "con"], adv: ["dex"], advFrom: 2, resist: ["phys"], mode: "adv" }) },
  barbAC100: { label: "Barbarian AC 100 (Reckless)", blurb: "Only natural 20s hit, and they crit", spec: spec({ name: "Barbarian AC 100 (Reckless)", hd: 12, ac: "100", abil: BARB, prof: ["str", "con"], adv: ["dex"], advFrom: 2, resist: ["phys"], mode: "adv" }) },
  fighter: { label: "Fighter (plate + shield)", blurb: "AC 18, plate from level 5 (AC 20)", spec: spec({ name: "Fighter (plate + shield)", hd: 10, ac: "18; 5:20", abil: { str: "3; 4:4; 8:5", dex: "0", con: "2; 6:3; 12:4", int: "0", wis: "1", cha: "0" }, prof: ["str", "con"] }) },
  clericDodge: { label: "Cleric AC 24, Dodging", blurb: "Plate + shield + 4 from items, takes the Dodge action", spec: spec({ name: "Cleric AC 24, Dodging", hd: 8, ac: "24", abil: { str: "2", dex: "0", con: "2; 8:3", int: "-1", wis: "3; 4:4; 8:5", cha: "0" }, prof: ["wis", "cha"], adv: ["dex"], mode: "dis" }) },
};
export const DEFAULT_PRESETS = ["wizardShield", "armoredFull", "barbRage", "fighter"];

/** "15; 5:19" -> level => value (15 for levels 1-4, 19 from 5). */
export function schedule(text: string): (lvl: number) => number {
  const pts: [number, number][] = [];
  for (let t of String(text ?? "").split(/[;,]/)) {
    t = t.trim();
    const m = t.match(/^(\d+)\s*:\s*(-?\d+)$/);
    if (m) pts.push([+m[1], +m[2]]);
    else if (/^-?\d+$/.test(t)) pts.push([1, +t]);
  }
  pts.sort((a, b) => a[0] - b[0]);
  return (lvl) => {
    let v = pts.length ? pts[0][1] : 0;
    for (const [l, x] of pts) if (l <= lvl) v = x;
    return v;
  };
}

export interface Compiled {
  b: Build;
  mode: RollMode;
  resist: Set<string>;
  shieldSlots: number | null;
  absorb: number;
  avoidMelee: number; // 0-1
  hp(lvl: number): number;
  ac(lvl: number): number;
  saveBonus(ab: string, lvl: number): number;
  saveAdv(ab: string, lvl: number): boolean;
}
export const proficiency = (lvl: number) => 2 + Math.floor((lvl - 1) / 4);

export function compile(b: Build): Compiled {
  const mods = Object.fromEntries(ABILITIES.map((a) => [a, schedule(b.abil[a])])) as Record<Ability, (l: number) => number>;
  const acF = schedule(b.ac);
  const hd = +b.hd || 8;
  return {
    b,
    mode: b.mode,
    resist: new Set(b.resist.flatMap((g) => RESIST_GROUPS[g] ?? [])),
    shieldSlots: b.shield === "none" ? 0 : b.shield === "always" ? null : Math.max(0, +b.shieldSlots || 0),
    absorb: Math.max(0, +b.absorb || 0),
    avoidMelee: Math.min(1, Math.max(0, (+b.avoidMelee || 0) / 100)),
    hp(lvl) {
      const con = mods.con(lvl);
      return Math.max(1, Math.round(hd + con + (lvl - 1) * (hd / 2 + 1 + con) + (+b.hpPerLevel || 0) * lvl));
    },
    ac: (lvl) => acF(lvl),
    saveBonus(ab, lvl) {
      const m = mods[ab as Ability];
      return (m ? m(lvl) : 0) + (b.prof.includes(ab as Ability) ? proficiency(lvl) : 0);
    },
    saveAdv(ab, lvl) { return b.adv.includes(ab as Ability) && lvl >= (+b.advFrom || 1); },
  };
}

export function buildTags(b: Build): string[] {
  const t: string[] = [];
  if (b.resist.includes("phys")) t.push("B/P/S resist");
  if (b.resist.includes("elem")) t.push("elemental resist");
  if (b.resist.includes("other")) t.push("magic-type resist");
  if (b.mode === "adv") t.push("attacked with Adv");
  if (b.mode === "dis") t.push("attacked with Dis");
  if (b.shield === "slots") t.push(`Shield ×${b.shieldSlots}`);
  if (b.shield === "always") t.push("Shield every round");
  if (+b.absorb) t.push(`Absorb ×${b.absorb}`);
  if (b.reach === "m") t.push("melee attacks only");
  if (b.reach === "r") t.push("ranged attacks only");
  if (+b.avoidMelee > 0 && b.reach !== "r") t.push(`avoids ${Math.min(100, +b.avoidMelee)}% of melee attacks`);
  if (b.adv.length) t.push(`Adv on ${b.adv.join("/").toUpperCase()} saves`);
  return t;
}

/* ---------------------------------------------------------------- fights */

export const routineFor = (m: Monster, reach: Reach): Routine => (reach === "m" ? m.rm : reach === "r" ? m.rr : m.rt);
export const levelFor = (cr: number, offset = 0) => Math.min(20, Math.max(1, Math.round(cr + offset)));

/**
 * The monster opens with its save ability if it recharges / is limited-use, or if
 * it out-damages the attack routine against this build. Mirrors builds.choose_opener.
 */
export function chooseOpener(m: Monster, cb: Compiled, lvl: number, ac: number, routine: Routine): Opener | null {
  const sv = m.sv;
  if (!sv) return null;
  const dc = sv.dc || Math.floor(10 + (m.cr || 0) / 2);
  const pFail = sv.auto ? 1 : saveFailProb(dc, cb.saveBonus(sv.ab, lvl), cb.saveAdv(sv.ab, lvl));
  const expected = meanDamage(sv) * (pFail + (1 - pFail) * (sv.half ? 0.5 : 0));
  if (sv.re || sv.lim || expected >= expectedRoutine(routine, ac, cb.mode, cb.avoidMelee)) return { sv, pFail };
  return null;
}

export interface FightResult {
  hp: number;
  ac: number;
  routine: Routine;
  opener: Opener | null;
  stand: Pmf;
  rounds: number;
}
export function fight(m: Monster, cb: Compiled, lvl: number, cap: number): FightResult {
  const hp = cb.hp(lvl);
  const ac = cb.ac(lvl);
  const routine = routineFor(m, cb.b.reach);
  const opener = chooseOpener(m, cb, lvl, ac, routine);
  const stand = survival({
    routine, ac, hp, mode: cb.mode, resist: cb.resist, shieldSlots: cb.shieldSlots,
    opener, absorbSlots: cb.absorb, cap, avoidMelee: cb.avoidMelee,
  });
  return { hp, ac, routine, opener, stand, rounds: expectedRounds(stand, cap) };
}

/* ---------------------------------------------------------------- text helpers */

export function dmgText(cs: Component[]): string {
  return cs.map((c) => {
    const d = c.terms.map(([n, s]) => `${n}d${s}`).join(" + ");
    const f = c.flat ? (d ? (c.flat > 0 ? ` + ${c.flat}` : ` − ${-c.flat}`) : String(c.flat)) : "";
    return `${d}${f} ${c.type}`;
  }).join(" plus ");
}

/** "2d6 + 1d4 + 5" -> dice terms and flat modifier. */
export function parseDice(text: string): { terms: DiceTerm[]; flat: number } {
  const s = String(text).replace(/\s+/g, "").replace(/−/g, "-");
  const terms: DiceTerm[] = [];
  let flat = 0;
  for (const m of s.matchAll(/([+-])?(?:(\d*)d(\d+)|(\d+))/g)) {
    const sign = m[1] === "-" ? -1 : 1;
    if (m[3]) terms.push([+(m[2] || 1), +m[3]]);
    else if (m[4]) flat += sign * +m[4];
  }
  return { terms, flat };
}

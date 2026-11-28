/**
 * Survival engine: exact probability distributions for D&D 2024 combat.
 * Pure functions, no DOM - mirrors analysis/src/dndmath/combat.py and is checked
 * against it by tests/engine.test.ts.
 *
 * Rules: nat 20 always hits and crits (damage dice doubled), nat 1 always misses.
 * Shield (+5 AC as a reaction, including vs the triggering attack) never stops a
 * nat 20. Saving throws have no automatic success/failure.
 */

export type Pmf = Float64Array;
export type RollMode = "normal" | "adv" | "dis";
export type DiceTerm = [count: number, sides: number];

export interface Component {
  terms: DiceTerm[];
  flat: number;
  type: string;
}
/** Anything that deals typed damage: an attack (on hit) or a save ability (on fail). */
export interface Damager {
  comps: Component[];
  _id?: number;
}
export interface Attack extends Damager {
  name: string;
  toHit: number;
  kinds: string; // "m", "r" or "mr"
}
export interface RoutineEntry {
  a: Attack;
  n: number;
}
export type Routine = RoutineEntry[];
export interface SaveAbility extends Damager {
  name: string;
  ab: string;
  dc: number | null;
  half: boolean;
  re: number | null; // recharge X-6
  lim: boolean; // limited use
  auto?: boolean; // damage lands whatever the save (the save only avoids a rider)
}
export interface Opener {
  sv: SaveAbility;
  pFail: number;
}

export const RESIST_GROUPS = {
  phys: ["bludgeoning", "piercing", "slashing"],
  elem: ["acid", "cold", "fire", "lightning", "thunder"],
  other: ["necrotic", "poison", "psychic", "radiant", "force"],
} as const;
export type ResistGroup = keyof typeof RESIST_GROUPS;
const ELEMENTAL: ReadonlySet<string> = new Set(RESIST_GROUPS.elem);

/* ---------------------------------------------------------------- d20 */

const d20Cache = new Map<RollMode, Pmf>();
/** P(kept d20 shows r), indexed 1..20. */
export function d20(mode: RollMode): Pmf {
  let p = d20Cache.get(mode);
  if (p) return p;
  p = new Float64Array(21);
  for (let r = 1; r <= 20; r++) {
    p[r] =
      mode === "adv" ? (r * r - (r - 1) * (r - 1)) / 400
      : mode === "dis" ? ((21 - r) ** 2 - (20 - r) ** 2) / 400
      : 0.05;
  }
  d20Cache.set(mode, p);
  return p;
}

/** toHit sentinel for attacks with no attack roll: always hit, never crit, Shield can't trigger. */
export const AUTO_HIT = 999;

export function attackProbs(toHit: number, ac: number, mode: RollMode) {
  if (toHit >= AUTO_HIT) return { miss: 0, hit: 1, crit: 0 };
  const q = d20(mode);
  let hit = 0;
  for (let r = 2; r <= 19; r++) if (r + toHit >= ac) hit += q[r];
  return { miss: 1 - hit - q[20], hit, crit: q[20] };
}

export function saveFailProb(dc: number, bonus: number, adv: boolean): number {
  const p = Math.min(1, Math.max(0, (dc - bonus - 1) / 20));
  return adv ? p * p : p;
}

/* ---------------------------------------------------------------- pmf algebra */

/** Convolution, optionally truncated to `limit` entries (mass beyond = "dropped"). */
export function conv(a: Pmf, b: Pmf, limit = Infinity): Pmf {
  const n = Math.min(a.length + b.length - 1, limit);
  const out = new Float64Array(Math.max(n, 1));
  for (let i = 0; i < a.length && i < n; i++) {
    const ai = a[i];
    if (!ai) continue;
    const m = Math.min(b.length, n - i);
    for (let j = 0; j < m; j++) out[i + j] += ai * b[j];
  }
  return out;
}

/** acc += w * p (allocating / growing acc as needed). */
export function addInto(acc: Pmf | null, p: Pmf, w = 1): Pmf {
  if (!acc) acc = new Float64Array(p.length);
  else if (p.length > acc.length) {
    const t = new Float64Array(p.length);
    t.set(acc);
    acc = t;
  }
  if (w) for (let i = 0; i < p.length; i++) acc[i] += w * p[i];
  return acc;
}

export function pmfMean(p: Pmf): number {
  let m = 0;
  for (let i = 0; i < p.length; i++) m += i * p[i];
  return m;
}

/** Distribution of floor(X / 2). */
function halve(p: Pmf): Pmf {
  const out = new Float64Array(Math.floor((p.length - 1) / 2) + 1);
  for (let i = 0; i < p.length; i++) out[i >> 1] += p[i];
  return out;
}

const dieCache = new Map<number, Pmf>();
function die(sides: number): Pmf {
  let p = dieCache.get(sides);
  if (!p) {
    p = new Float64Array(sides + 1).fill(1 / sides);
    p[0] = 0;
    dieCache.set(sides, p);
  }
  return p;
}

const diceCache = new Map<string, Pmf>();
/** Sum of dice + flat; negative totals clamp to 0. */
export function dicePmf(terms: DiceTerm[], flat: number): Pmf {
  const key = JSON.stringify(terms) + "|" + flat;
  const hit = diceCache.get(key);
  if (hit) return hit;
  let p: Pmf = Float64Array.of(1);
  for (const [n, s] of terms) for (let k = 0; k < n; k++) p = conv(p, die(s));
  let out: Pmf;
  if (flat >= 0) {
    out = new Float64Array(p.length + flat);
    out.set(p, flat);
  } else {
    const cut = -flat;
    out = new Float64Array(Math.max(1, p.length - cut));
    for (let i = 0; i < p.length; i++) out[Math.max(0, i - cut)] += p[i];
  }
  diceCache.set(key, out);
  return out;
}

const doubled = (terms: DiceTerm[]): DiceTerm[] => terms.map(([n, s]) => [2 * n, s]);
const diceMean = (terms: DiceTerm[], flat: number) =>
  terms.reduce((t, [n, s]) => t + (n * (s + 1)) / 2, 0) + flat;

export function meanDamage(d: Damager, crit = false): number {
  const terms = d.comps.flatMap((c) => c.terms);
  const flat = d.comps.reduce((t, c) => t + c.flat, 0);
  return Math.max(0, diceMean(crit ? doubled(terms) : terms, flat));
}

let uid = 0;
const hitCache = new Map<string, [Pmf, Pmf]>();
/**
 * [normal hit pmf, crit pmf] for a damager, with resistance applied per damage type
 * (a "slashing plus fire" hit vs Rage halves only the slashing part).
 */
export function hitPmfs(d: Damager, resist: ReadonlySet<string>): [Pmf, Pmf] {
  if (d._id === undefined) d._id = ++uid;
  const key = d._id + "|" + [...resist].sort().join(",");
  const cached = hitCache.get(key);
  if (cached) return cached;
  const touched = d.comps.some((c) => resist.has(c.type));
  const make = (crit: boolean): Pmf => {
    if (!touched) {
      // whole expression clamped once, like the Python model
      const terms = d.comps.flatMap((c) => c.terms);
      const flat = d.comps.reduce((t, c) => t + c.flat, 0);
      return dicePmf(crit ? doubled(terms) : terms, flat);
    }
    const byType = new Map<string, Pmf>();
    for (const c of d.comps) {
      const p = dicePmf(crit ? doubled(c.terms) : c.terms, c.flat);
      const prev = byType.get(c.type);
      byType.set(c.type, prev ? conv(prev, p) : p);
    }
    let total: Pmf = Float64Array.of(1);
    for (const [t, p] of byType) total = conv(total, resist.has(t) ? halve(p) : p);
    return total;
  };
  const out: [Pmf, Pmf] = [make(false), make(true)];
  hitCache.set(key, out);
  return out;
}

/* ---------------------------------------------------------------- rounds */

/** Share of this attack that never reaches you: `avoidMelee` applies to melee-only attacks. */
const reachFactor = (a: Attack, avoidMelee: number) => (a.kinds === "m" ? 1 - avoidMelee : 1);

export function expectedRoutine(routine: Routine, ac: number, mode: RollMode, avoidMelee = 0): number {
  let t = 0;
  for (const { a, n } of routine) {
    const p = attackProbs(a.toHit, ac, mode);
    t += n * reachFactor(a, avoidMelee) * (p.hit * meanDamage(a) + p.crit * meanDamage(a, true));
  }
  return t;
}

/** Attack-count-weighted hit chance (including crits). */
export function routineHitChance(routine: Routine, ac: number, mode: RollMode, avoidMelee = 0): number {
  let t = 0;
  let n = 0;
  for (const { a, n: c } of routine) {
    const p = attackProbs(a.toHit, ac, mode);
    t += c * reachFactor(a, avoidMelee) * (p.hit + p.crit);
    n += c;
  }
  return n ? t / n : NaN;
}

export const hasElemental = (routine: Routine) =>
  routine.some(({ a }) => a.comps.some((c) => ELEMENTAL.has(c.type)));

/**
 * One round of attacks with ONE reaction (mirrors combat.round_pmf_reaction):
 * - Shield first: the first hit that would miss against AC + 5 (never a nat 20 or an
 *   automatic hit) triggers it; +5 AC lasts the rest of the round.
 * - Otherwise Absorb Elements on a landed hit carrying elemental damage: that hit's and
 *   later hits' elemental damage is halved. While Shield is available the reaction is
 *   held for it, so Absorb is only used on the round's last attack.
 * `avoidMelee` is the chance each melee-only attack never reaches you.
 * Returns sub-distributions (no reaction, Shield cast, Absorb cast) summing to 1.
 */
export function roundReaction(
  routine: Routine, ac: number, mode: RollMode, resist: ReadonlySet<string>,
  allowShield: boolean, allowAbsorb: boolean, limit = Infinity, avoidMelee = 0,
): { none: Pmf; shield: Pmf; absorb: Pmf } {
  const q = d20(mode);
  const absorbed = new Set([...resist, ...ELEMENTAL]);
  // 0 = reaction free, 1 = Shield up, 2 = Absorb Elements up
  let states: (Pmf | null)[] = [Float64Array.of(1), null, null];
  const total = routine.reduce((t, { n }) => t + n, 0);
  let k = 0;
  for (const { a, n } of routine) {
    const [hitP, critP] = hitPmfs(a, resist);
    const elemental = allowAbsorb && a.comps.some((c) => ELEMENTAL.has(c.type));
    const [aHit, aCrit] = allowAbsorb ? hitPmfs(a, absorbed) : [hitP, critP];
    const auto = a.toHit >= AUTO_HIT;
    const reach = reachFactor(a, avoidMelee);
    for (let c = 0; c < n; c++) {
      k++;
      const elem = elemental && (!allowShield || k === total);
      const next: (Pmf | null)[] = [null, null, null];
      for (const st of [0, 1, 2] as const) {
        const pmf = states[st];
        if (!pmf) continue;
        const eff = st === 1 ? ac + 5 : ac;
        let pHit = auto ? 1 : 0;
        let pBlock = 0;
        if (!auto) {
          for (let r = 2; r <= 19; r++) {
            if (r + a.toHit < eff) continue;
            if (allowShield && st === 0 && r + a.toHit < ac + 5) pBlock += q[r];
            else pHit += q[r];
          }
        }
        let pCrit = auto ? 0 : q[20];
        pHit *= reach;
        pBlock *= reach;
        pCrit *= reach;
        const useAbsorbed = st === 2 || (st === 0 && elem);
        const [h, cr] = useAbsorbed ? [aHit, aCrit] : [hitP, critP];
        let landed: Pmf | null = null;
        if (pHit) landed = addInto(landed, conv(pmf, h, limit), pHit);
        if (pCrit) landed = addInto(landed, conv(pmf, cr, limit), pCrit);
        next[st] = addInto(next[st], pmf, 1 - pCrit - pHit - pBlock);
        if (landed) {
          const to = st === 0 && elem ? 2 : st;
          next[to] = addInto(next[to], landed);
        }
        if (pBlock) next[1] = addInto(next[1], pmf, pBlock);
      }
      states = next;
    }
  }
  const z = Float64Array.of(0);
  return { none: states[0] ?? z, shield: states[1] ?? z, absorb: states[2] ?? z };
}

/** Round damage split by whether Shield was cast (no Absorb Elements). */
export function roundSplit(
  routine: Routine, ac: number, mode: RollMode, resist: ReadonlySet<string>,
  shield: boolean, limit = Infinity, avoidMelee = 0,
): { noCast: Pmf; cast: Pmf } {
  const r = roundReaction(routine, ac, mode, resist, shield, false, limit, avoidMelee);
  return { noCast: r.none, cast: r.shield };
}

export function roundPmf(
  routine: Routine, ac: number, mode: RollMode, resist: ReadonlySet<string>, limit = Infinity,
  avoidMelee = 0,
): Pmf {
  return roundSplit(routine, ac, mode, resist, false, limit, avoidMelee).noCast;
}

export function savePmf(sv: SaveAbility, pFail: number, resist: ReadonlySet<string>): Pmf {
  const fail = hitPmfs(sv, resist)[0];
  const succ = sv.half ? halve(fail) : Float64Array.of(1);
  return addInto(addInto(null, fail, pFail), succ, 1 - pFail);
}

const trunc = (p: Pmf, n: number) => (p.length > n ? p.subarray(0, n) : p);

export interface SurvivalInput {
  routine: Routine;
  ac: number;
  hp: number;
  mode?: RollMode;
  resist?: ReadonlySet<string>;
  /** Shield casts for the fight; null = every round (identical to +5 AC). */
  shieldSlots?: number | null;
  /** Monster's save-ability opener: used round 1, then again whenever it recharges. */
  opener?: Opener | null;
  /**
   * Absorb Elements casts. Spent on an elemental opener; if the opener isn't elemental
   * (or there is none), on elemental attack damage instead, competing with Shield for
   * the one reaction per round.
   */
  absorbSlots?: number;
  /** Rounds to simulate. */
  cap?: number;
  /** Chance (0-1) each melee-only attack never reaches you. */
  avoidMelee?: number;
}

/** P(still standing after k rounds) for k = 0..cap. */
export function survival({
  routine, ac, hp, mode = "normal", resist = new Set(), shieldSlots = 0,
  opener = null, absorbSlots = 0, cap = 10, avoidMelee = 0,
}: SurvivalInput): Pmf {
  hp = Math.max(1, Math.round(hp));
  const always = shieldSlots === null;
  const S = always ? 0 : Math.max(0, shieldSlots);
  const base = trunc(roundPmf(routine, always ? ac + 5 : ac, mode, resist, hp, avoidMelee), hp);
  const variants = new Map<string, { none: Pmf; shield: Pmf; absorb: Pmf }>();
  const attackRound = (sOk: boolean, aOk: boolean) => {
    const key = `${sOk}${aOk}`;
    let v = variants.get(key);
    if (!v) variants.set(key, (v = roundReaction(routine, ac, mode, resist, sOk, aOk, hp, avoidMelee)));
    return v;
  };
  let svPlain: Pmf | null = null;
  let svAbsorb: Pmf | null = null;
  let absorbable = false;
  let pAgain = 0;
  if (opener) {
    svPlain = trunc(savePmf(opener.sv, opener.pFail, resist), hp);
    absorbable = opener.sv.comps.some((c) => ELEMENTAL.has(c.type));
    svAbsorb = absorbable
      ? trunc(savePmf(opener.sv, opener.pFail, new Set([...resist, ...ELEMENTAL])), hp)
      : svPlain;
    pAgain = opener.sv.re ? (7 - opener.sv.re) / 6 : 0;
  }
  // Absorb on attack riders only if it isn't being saved for an elemental opener
  const absorbOnAttacks = absorbSlots > 0 && !always && !absorbable && hasElemental(routine);
  // state key = shieldLeft * 100 + absorbLeft -> damage-so-far distribution (alive only)
  const start = new Float64Array(hp);
  start[0] = 1;
  let dists = new Map<number, Pmf>([[S * 100 + absorbSlots, start]]);
  const out = new Float64Array(cap + 1);
  out[0] = 1;
  for (let rnd = 0; rnd < cap; rnd++) {
    const pSave = opener ? (rnd === 0 ? 1 : pAgain) : 0;
    const next = new Map<number, Pmf>();
    const put = (key: number, arr: Pmf, w: number) => {
      if (!w) return;
      let cur = next.get(key);
      if (!cur) next.set(key, (cur = new Float64Array(hp)));
      const m = Math.min(hp, arr.length);
      for (let i = 0; i < m; i++) cur[i] += w * arr[i];
    };
    for (const [key, d] of dists) {
      const s = Math.floor(key / 100);
      const a = key % 100;
      if (pSave) {
        if (a && absorbable) put(key - 1, conv(d, svAbsorb!, hp), pSave);
        else put(key, conv(d, svPlain!, hp), pSave);
      }
      if (pSave < 1) {
        const w = 1 - pSave;
        const sOk = s > 0;
        const aOk = a > 0 && absorbOnAttacks;
        if (sOk || aOk) {
          const r = attackRound(sOk, aOk);
          put(key, conv(d, r.none, hp), w);
          if (sOk) put(key - 100, conv(d, r.shield, hp), w);
          if (aOk) put(key - 1, conv(d, r.absorb, hp), w);
        } else put(key, conv(d, base, hp), w);
      }
    }
    dists = next;
    let alive = 0;
    for (const d of dists.values()) for (let i = 0; i < d.length; i++) alive += d[i];
    out[rnd + 1] = alive;
    if (alive < 1e-12) break;
  }
  return out;
}

/** Expected rounds survived within the cap: sum of P(standing after k) for k < cap. */
export function expectedRounds(stand: Pmf, cap = stand.length - 1): number {
  let t = 0;
  for (let k = 0; k < cap; k++) t += stand[k];
  return t;
}

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  attackProbs, dicePmf, expectedRoutine, hitPmfs, pmfMean, roundPmf, roundReaction, roundSplit, saveFailProb,
  survival, addInto, type Attack,
} from "../src/engine";
import { PRESETS, compile, fight, prepMonster, schedule, type Build, type MonsterRecord } from "../src/model";

const read = (p: string) => JSON.parse(readFileSync(new URL(p, import.meta.url), "utf8"));
const monsters = (read("../public/data/monsters.json") as MonsterRecord[]).map(prepMonster);
const fixtures = read("./fixtures/survival.json") as {
  monster: string; source: string; preset: string; level: number; ac: number; hp: number;
  opener: boolean; pFail: number | null; stand: number[];
}[];

const atk = (toHit: number, dice: string, type = "slashing"): Attack => {
  const m = dice.match(/(\d+)d(\d+)(?:\s*\+\s*(\d+))?/)!;
  return { name: "x", toHit, kinds: "m", comps: [{ terms: [[+m[1], +m[2]]], flat: +(m[3] ?? 0), type }] };
};
const buildFrom = (key: string): Build => ({ ...structuredClone(PRESETS[key].spec), id: 1, slot: 0, on: true, open: false });

describe("dice and attack rolls", () => {
  it("dice pmf sums to 1 with the right mean", () => {
    const p = dicePmf([[2, 6], [1, 4]], 5);
    expect(p.reduce((a, b) => a + b, 0)).toBeCloseTo(1, 12);
    expect(pmfMean(p)).toBeCloseTo(7 + 2.5 + 5, 10);
  });
  it("hit chance has nat 1 / nat 20 floors", () => {
    expect(attackProbs(5, 16, "normal").hit + attackProbs(5, 16, "normal").crit).toBeCloseTo(0.5);
    expect(attackProbs(20, 10, "normal").miss).toBeCloseTo(0.05);
    expect(attackProbs(0, 100, "adv").crit).toBeCloseTo(1 - 0.95 ** 2);
  });
  it("saves: no auto success, advantage squares the fail chance", () => {
    expect(saveFailProb(15, 2, false)).toBeCloseTo(0.6);
    expect(saveFailProb(15, 2, true)).toBeCloseTo(0.36);
  });
  it("resistance halves only the matching damage type", () => {
    const a: Attack = { name: "Rend", toHit: 10, kinds: "m", comps: [
      { terms: [[2, 6]], flat: 0, type: "slashing" }, { terms: [[1, 6]], flat: 0, type: "fire" }] };
    const [hit] = hitPmfs(a, new Set(["slashing"]));
    expect(pmfMean(hit)).toBeCloseTo(3.25 + 3.5, 10);
  });
});

describe("rounds", () => {
  const routine = [{ a: atk(7, "2d6+4"), n: 2 }, { a: atk(9, "3d8+5", "piercing"), n: 1 }];
  it("round pmf mean equals the analytic expectation", () => {
    expect(pmfMean(roundPmf(routine, 16, "normal", new Set()))).toBeCloseTo(expectedRoutine(routine, 16, "normal"), 10);
  });
  it.each([12, 16, 20])("reactive Shield equals +5 AC within a round (AC %i)", (ac) => {
    const s = roundSplit(routine, ac, "normal", new Set(), true);
    const shield = addInto(addInto(null, s.noCast), s.cast);
    const plus5 = roundPmf(routine, ac + 5, "normal", new Set());
    const n = Math.max(shield.length, plus5.length);
    for (let i = 0; i < n; i++) expect(shield[i] ?? 0).toBeCloseTo(plus5[i] ?? 0, 12);
  });
  it("limited Shield sits between no Shield and Shield every round", () => {
    const r = [{ a: atk(7, "2d6+4"), n: 3 }];
    const sum = (p: Float64Array) => p.reduce((a, b) => a + b, 0);
    const none = sum(survival({ routine: r, ac: 16, hp: 60, cap: 15 }));
    const two = sum(survival({ routine: r, ac: 16, hp: 60, cap: 15, shieldSlots: 2 }));
    const every = sum(survival({ routine: r, ac: 16, hp: 60, cap: 15, shieldSlots: null }));
    expect(none).toBeLessThan(two);
    expect(two).toBeLessThan(every);
  });
});

describe("one reaction per round (Shield or Absorb Elements)", () => {
  const rend: Attack = { name: "Rend", toHit: 12, kinds: "m", comps: [
    { terms: [[1, 10]], flat: 8, type: "slashing" }, { terms: [[2, 4]], flat: 0, type: "fire" }] };
  const routine = [{ a: rend, n: 3 }];
  const mass = (p: Float64Array) => p.reduce((a, b) => a + b, 0);
  const total = (r: { none: Float64Array; shield: Float64Array; absorb: Float64Array }) =>
    pmfMean(r.none) + pmfMean(r.shield) + pmfMean(r.absorb);
  it("the three outcomes partition the round", () => {
    const r = roundReaction(routine, 18, "normal", new Set(), true, true);
    expect(mass(r.none) + mass(r.shield) + mass(r.absorb)).toBeCloseTo(1, 12);
    expect(mass(r.absorb)).toBeGreaterThan(0);
  });
  it("adding Absorb on top of Shield can only help", () => {
    expect(total(roundReaction(routine, 18, "normal", new Set(), true, true)))
      .toBeLessThan(total(roundReaction(routine, 18, "normal", new Set(), true, false)));
  });
  it("Absorb alone halves the fire of every hit after it triggers", () => {
    const r = roundReaction([{ a: rend, n: 1 }], 0, "normal", new Set(), false, true);
    // only nat 1 misses: every landing hit triggers Absorb, fire part halved
    expect(mass(r.absorb)).toBeCloseTo(0.95, 12);
    const plain = pmfMean(roundPmf([{ a: rend, n: 1 }], 0, "normal", new Set()));
    expect(total(r)).toBeLessThan(plain);
  });
});

describe("avoiding melee attacks", () => {
  const melee = atk(7, "2d6+4");
  const either: Attack = { ...atk(7, "1d6+4"), kinds: "mr" };
  it("scales melee-only damage and leaves melee-or-ranged attacks alone", () => {
    const r = [{ a: melee, n: 2 }, { a: either, n: 1 }];
    const full = expectedRoutine([{ a: melee, n: 2 }], 16, "normal");
    const other = expectedRoutine([{ a: either, n: 1 }], 16, "normal");
    expect(pmfMean(roundPmf(r, 16, "normal", new Set(), Infinity, 0.3))).toBeCloseTo(0.7 * full + other, 10);
    expect(expectedRoutine(r, 16, "normal", 0.3)).toBeCloseTo(0.7 * full + other, 10);
  });
  it("100% avoidance of a melee-only routine means you never drop", () => {
    const s = survival({ routine: [{ a: melee, n: 3 }], ac: 10, hp: 5, avoidMelee: 1, cap: 5 });
    expect([...s]).toEqual([1, 1, 1, 1, 1, 1]);
  });
  it("still works with limited Shield", () => {
    const r = [{ a: melee, n: 3 }];
    const sum = (p: Float64Array) => p.reduce((a, b) => a + b, 0);
    const a = sum(survival({ routine: r, ac: 16, hp: 60, cap: 15, shieldSlots: 2 }));
    const b = sum(survival({ routine: r, ac: 16, hp: 60, cap: 15, shieldSlots: 2, avoidMelee: 0.5 }));
    expect(b).toBeGreaterThan(a);
  });
});

describe("level schedules", () => {
  it("parses 'base; level:value'", () => {
    const f = schedule("15; 8:16; 12:17");
    expect([1, 7, 8, 11, 12, 20].map(f)).toEqual([15, 15, 16, 16, 17, 17]);
  });
});

describe("parity with the Python model (tests/fixtures/survival.json)", () => {
  it("has fixtures", () => expect(fixtures.length).toBeGreaterThan(50));
  it.each(fixtures.map((f) => [`${f.preset} vs ${f.monster} (L${f.level})`, f] as const))("%s", (_, f) => {
    const m = monsters.find((x) => x.name === f.monster && x.src === f.source)!;
    expect(m).toBeTruthy();
    const cb = compile(buildFrom(f.preset));
    expect(cb.hp(f.level)).toBe(f.hp);
    expect(cb.ac(f.level)).toBe(f.ac);
    const res = fight(m, cb, f.level, f.stand.length - 1);
    expect(res.opener !== null).toBe(f.opener);
    if (f.pFail !== null) expect(res.opener!.pFail).toBeCloseTo(f.pFail, 10);
    f.stand.forEach((v, k) => expect(res.stand[k]).toBeCloseTo(v, 5));
  });
});

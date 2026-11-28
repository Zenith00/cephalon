import "./styles.css";
import { drawChart } from "./charts";
import {
  AUTO_HIT, RESIST_GROUPS, addInto, expectedRoutine, hasElemental, pmfMean, roundPmf, roundReaction,
  routineHitChance, type Attack, type Opener, type Pmf, type ResistGroup, type RollMode, type Routine,
  type SaveAbility,
} from "./engine";
import {
  ABILITIES, DAMAGE_TYPES, DEFAULT_PRESETS, PRESETS, buildTags, compile, dmgText, fight, levelFor,
  parseDice, type Ability, type Build, type Compiled, type Monster, type MonsterRecord, prepMonster,
} from "./model";

/* ---------------------------------------------------------------- helpers */
const $ = <T extends HTMLElement = HTMLElement>(sel: string, root: ParentNode = document) => root.querySelector<T>(sel)!;
const $$ = <T extends Element = HTMLElement>(sel: string, root: ParentNode = document) => [...root.querySelectorAll<T>(sel)] as T[];
const inputVal = (sel: string) => $<HTMLInputElement>(sel).value;
const esc = (s: unknown) =>
  String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const pct = (v: number | null | undefined, d = 0) => (v == null || Number.isNaN(v) ? "–" : `${(100 * v).toFixed(d)}%`);
const fix = (v: number | null | undefined, d = 1) => (v == null || Number.isNaN(v) ? "–" : v.toFixed(d));

const MAX_BUILDS = 8;
const STORE_KEY = "cephalon-survival-builds-v1";
const BANDS: [number, number, string][] = [
  [0, 1, "CR 0–1"], [2, 4, "CR 2–4"], [5, 8, "CR 5–8"], [9, 12, "CR 9–12"],
  [13, 16, "CR 13–16"], [17, 20, "CR 17–20"], [21, 30, "CR 21–30"],
];
const bandOf = (cr: number) => BANDS.findIndex(([lo, hi]) => (lo === 0 ? cr <= hi : cr >= lo && cr <= hi));
const CR_GROUPS = ["≤1", ...Array.from({ length: 19 }, (_, i) => String(i + 2)), "21+"];
const crGroup = (cr: number) => (cr <= 1 ? 0 : cr >= 21 ? 20 : Math.round(cr) - 1);
const color = (b: Build) => `var(--s${b.slot + 1})`;

/* ---------------------------------------------------------------- state */
let builds: Build[] = [];
let nextId = 1;
let monsters: Monster[] = [];
let duelMonster: Monster | null = null;

function freeSlot(): number {
  const used = new Set(builds.map((b) => b.slot));
  return [...Array(MAX_BUILDS).keys()].find((i) => !used.has(i)) ?? 0;
}
function makeBuild(key: string): Build {
  return { ...structuredClone(PRESETS[key].spec), id: nextId++, slot: freeSlot(), on: true, open: false };
}
function save() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({ builds, nextId }));
  } catch {
    /* storage unavailable: builds just won't persist */
  }
}
function load() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (raw) {
      const s = JSON.parse(raw) as { builds?: Build[]; nextId?: number };
      if (Array.isArray(s.builds) && s.builds.length) {
        builds = s.builds.slice(0, MAX_BUILDS);
        nextId = s.nextId ?? 100;
        return;
      }
    }
  } catch {
    /* fall through to defaults */
  }
  resetBuilds();
}
function resetBuilds() {
  builds = [];
  nextId = 1;
  for (const k of DEFAULT_PRESETS) builds.push(makeBuild(k));
}
const activeBuilds = () => builds.filter((b) => b.on).map((b) => ({ b, cb: compile(b) }));
const cap = () => Math.min(40, Math.max(2, +inputVal("#cap") || 10));
const standN = () => Math.min(cap(), Math.max(1, +inputVal("#standN") || 3));

/* ---------------------------------------------------------------- build rack */
function factsHtml(b: Build) {
  const cb = compile(b);
  const ac = cb.ac(1) === cb.ac(20) ? `${cb.ac(1)}` : `${cb.ac(1)}→${cb.ac(20)}`;
  return `d${b.hd} · AC ${ac} · HP ${cb.hp(1)} / ${cb.hp(5)} / ${cb.hp(11)} / ${cb.hp(20)} <span class="muted">(L1/5/11/20)</span>`;
}
const tagsHtml = (b: Build) => buildTags(b).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
const opt = (v: string | number, label: string, cur: string | number) =>
  `<option value="${v}" ${String(v) === String(cur) ? "selected" : ""}>${esc(label)}</option>`;

function editorHtml(b: Build) {
  const id = `b${b.id}`;
  const resistOpts: [ResistGroup, string][] = [
    ["phys", "Bludgeoning, piercing, slashing (Rage)"],
    ["elem", "Acid, cold, fire, lightning, thunder"],
    ["other", "Necrotic, poison, psychic, radiant, force"],
  ];
  return `<div class="editor">
    <label class="field"><span>Name</span><input type="text" id="${id}-name" data-f="name" value="${esc(b.name)}"></label>
    <div class="row2">
      <label class="field"><span>Hit die</span><select id="${id}-hd" data-f="hd">${[6, 8, 10, 12].map((d) => opt(d, `d${d}`, b.hd)).join("")}</select></label>
      <label class="field"><span>Extra HP per level</span><input type="number" id="${id}-hpl" data-f="hpPerLevel" value="${b.hpPerLevel}"></label>
    </div>
    <label class="field"><span>Armor Class</span><input type="text" id="${id}-ac" data-f="ac" value="${esc(b.ac)}"><span class="hint">e.g. 15, or 18; 5:19</span></label>
    <div class="field"><span>Ability modifiers and saves</span>
      <div class="abil"><span class="h"></span><span class="h">Modifier</span><span class="h">Prof</span><span class="h">Adv</span>
      ${ABILITIES.map((a) => `<span class="num">${a.toUpperCase()}</span>
        <input type="text" id="${id}-m-${a}" data-f="abil.${a}" value="${esc(b.abil[a] ?? "0")}" aria-label="${a} modifier">
        <label><input type="checkbox" id="${id}-p-${a}" data-f="prof.${a}" ${b.prof.includes(a) ? "checked" : ""} aria-label="${a} save proficiency"></label>
        <label><input type="checkbox" id="${id}-a-${a}" data-f="adv.${a}" ${b.adv.includes(a) ? "checked" : ""} aria-label="advantage on ${a} saves"></label>`).join("")}
      </div>
      <label class="row2"><span class="hint">Save advantage starts at level</span><input type="number" min="1" max="20" id="${id}-advfrom" data-f="advFrom" value="${b.advFrom}"></label>
    </div>
    <label class="field"><span>Monsters attack you</span><select id="${id}-mode" data-f="mode">
      ${opt("normal", "Normally", b.mode)}${opt("adv", "With Advantage (e.g. Reckless Attack)", b.mode)}${opt("dis", "With Disadvantage (e.g. Dodge)", b.mode)}</select></label>
    <div class="field"><span>Resistance</span><div class="checks">
      ${resistOpts.map(([g, l]) => `<label><input type="checkbox" id="${id}-r-${g}" data-f="resist.${g}" ${b.resist.includes(g) ? "checked" : ""}> ${l}</label>`).join("")}
    </div></div>
    <div class="row2">
      <label class="field"><span>Shield spell</span><select id="${id}-shield" data-f="shield">
        ${opt("none", "None", b.shield)}${opt("slots", "Limited casts", b.shield)}${opt("always", "Every round", b.shield)}</select></label>
      <label class="field"><span>Shield casts per fight</span><input type="number" min="0" max="9" id="${id}-ss" data-f="shieldSlots" value="${b.shieldSlots}"></label>
    </div>
    <div class="row2">
      <label class="field"><span>Absorb Elements casts</span><input type="number" min="0" max="9" id="${id}-ae" data-f="absorb" value="${b.absorb}"></label>      <label class="field"><span>Attacks that reach you</span><select id="${id}-reach" data-f="reach">
        ${opt("all", "All", b.reach)}${opt("m", "Melee only", b.reach)}${opt("r", "Ranged only (kiting)", b.reach)}</select></label>
    </div>
    <span class="hint">One reaction per round. Shield is used when it turns a hit into a miss. Absorb Elements is saved for an elemental breath weapon; otherwise it's used on elemental damage from attacks, on the round's last attack while you still have Shield.</span>
    <label class="field"><span>Chance to avoid each melee attack (%)</span>
      <input type="number" min="0" max="100" step="5" id="${id}-avoid" data-f="avoidMelee" value="${b.avoidMelee ?? 0}">
      <span class="hint">Positioning, partial kiting, Mobile, a bodyguard. Applies to melee-only attacks; thrown or ranged attacks still reach you.</span></label>
    <div class="add-row">
      <button class="btn" type="button" data-act="dup" ${builds.length >= MAX_BUILDS ? "disabled" : ""}>Duplicate</button>
      <button class="btn" type="button" data-act="del">Remove</button>
    </div>
  </div>`;
}

function renderBuilds() {
  $("#build-count").textContent = `${builds.length} of ${MAX_BUILDS}`;
  $("#builds").innerHTML = builds.map((b) => `<li class="build" data-id="${b.id}" data-off="${!b.on}">
      <div class="build-row">
        <span class="swatch" style="background:${color(b)}"></span>
        <div class="build-main">
          <div class="build-name">${esc(b.name)}</div>
          <div class="facts num">${factsHtml(b)}</div>
          <div class="tags">${tagsHtml(b)}</div>
        </div>
        <div class="build-actions">
          <button class="icon-btn" type="button" data-act="toggle" aria-pressed="${b.on}">${b.on ? "Hide" : "Show"}</button>
          <button class="icon-btn" type="button" data-act="edit" aria-expanded="${b.open}">${b.open ? "Done" : "Edit"}</button>
        </div>
      </div>
      ${b.open ? editorHtml(b) : ""}
    </li>`).join("");
  $<HTMLButtonElement>("#add-build").disabled = builds.length >= MAX_BUILDS;
}
const buildOf = (el: Element) => builds.find((x) => x.id === +(el.closest<HTMLElement>(".build")!.dataset.id ?? -1))!;

$("#builds").addEventListener("click", (e) => {
  const btn = (e.target as Element).closest<HTMLButtonElement>("button[data-act]");
  if (!btn) return;
  const b = buildOf(btn);
  switch (btn.dataset.act) {
    case "toggle": b.on = !b.on; break;
    case "edit": b.open = !b.open; break;
    case "del": builds = builds.filter((x) => x !== b); break;
    case "dup":
      if (builds.length < MAX_BUILDS) {
        const c: Build = { ...structuredClone(b), id: nextId++, name: `${b.name} (copy)`, open: true, slot: freeSlot() };
        b.open = false;
        builds.splice(builds.indexOf(b) + 1, 0, c);
      }
      break;
  }
  save();
  renderBuilds();
  scheduleUpdate();
});
$("#builds").addEventListener("input", (e) => {
  const el = e.target as HTMLInputElement | HTMLSelectElement;
  const f = el.dataset.f;
  if (!f) return;
  const b = buildOf(el);
  const [k, sub] = f.split(".");
  if (k === "abil") b.abil[sub as Ability] = el.value;
  else if (k === "prof" || k === "adv" || k === "resist") {
    const set = new Set<string>(b[k]);
    if ((el as HTMLInputElement).checked) set.add(sub); else set.delete(sub);
    (b as unknown as Record<string, string[]>)[k] = [...set];
  } else {
    const numeric = ["hd", "hpPerLevel", "advFrom", "shieldSlots", "absorb", "avoidMelee"].includes(k);
    (b as unknown as Record<string, unknown>)[k] = numeric ? +el.value || 0 : el.value;
  }
  save();
  const li = el.closest<HTMLElement>(".build")!;
  $(".build-name", li).textContent = b.name;
  $(".facts", li).innerHTML = factsHtml(b);
  $(".tags", li).innerHTML = tagsHtml(b);
  scheduleUpdate();
});
$("#preset-select").innerHTML = Object.entries(PRESETS).map(([k, p]) => `<option value="${k}">${esc(p.label)}</option>`).join("");
const showBlurb = () => { $("#preset-blurb").textContent = PRESETS[inputVal("#preset-select")].blurb; };
$("#preset-select").addEventListener("change", showBlurb);
showBlurb();
$("#add-build").addEventListener("click", () => {
  if (builds.length >= MAX_BUILDS) return;
  builds.push(makeBuild(inputVal("#preset-select")));
  save();
  renderBuilds();
  scheduleUpdate();
});
$("#reset").addEventListener("click", () => {
  resetBuilds();
  save();
  renderBuilds();
  scheduleUpdate();
});
$("#cap").addEventListener("input", () => scheduleUpdate());
$("#standN").addEventListener("input", () => scheduleUpdate());

/* ---------------------------------------------------------------- views */
type Tab = "duel" | "across" | "ac";
let currentTab: Tab = "duel";
let timer: number | undefined;
function scheduleUpdate() {
  clearTimeout(timer);
  timer = window.setTimeout(updateView, 120);
}
function updateView() {
  if (!monsters.length) return;
  if (currentTab === "duel") renderDuel();
  else if (currentTab === "across") void renderAcross();
  else renderAC();
}
function showTab(t: string) {
  currentTab = (["duel", "across", "ac"].includes(t) ? t : "duel") as Tab;
  for (const k of ["duel", "across", "ac"]) $(`#tab-${k}`).hidden = k !== currentTab;
  for (const a of $$<HTMLAnchorElement>(".tabs a")) a.setAttribute("aria-current", a.dataset.tab === currentTab ? "page" : "false");
  updateView();
}
window.addEventListener("hashchange", () => showTab(location.hash.slice(1)));

/* ---- duel */
const monsterLabel = (m: Monster) => `${m.name} (${m.src}) · CR ${m.crs}`;
const reachText = (k: string) => (k.includes("m") && k.includes("r") ? "melee or ranged" : k.includes("r") ? "ranged" : "melee");
function renderMonCard(m: Monster) {
  const toHit = (a: Attack) => (a.toHit >= AUTO_HIT ? "automatic hit (no roll, can't be Shielded)" : `<span class="num">+${a.toHit}</span> to hit`);
  const lines = (r: Routine) => r.map(({ a, n }) =>
    `<li>${n}× ${esc(a.name)}: ${toHit(a)}, ${esc(dmgText(a.comps))} <span class="muted">(${reachText(a.kinds)})</span></li>`).join("");
  const sv = m.sv;
  const recharge = sv?.re ? `, recharge ${sv.re}–6` : sv?.lim ? ", limited use" : "";
  const svName = sv ? sv.name.replace(/\s*\((?:Recharge[^)]*|\d+\/Day[^)]*)\)/i, "") : "";
  const svText = !sv ? "" : sv.auto
    ? `${esc(svName)}: ${esc(dmgText(sv.comps))}, no save against the damage (a ${esc(sv.ab.toUpperCase())} DC ${sv.dc ?? "?"} save only avoids the rider)${recharge}`
    : `${esc(svName)}: ${esc(sv.ab.toUpperCase())} save DC ${sv.dc ?? "?"}, ${esc(dmgText(sv.comps))}${sv.half ? ", half on a success" : ""}${recharge}`;
  $("#mon-card").innerHTML = `<div class="nm">${esc(m.name)}</div>
    <div class="num">CR ${esc(m.crs)}${m.ac ? ` · AC ${m.ac}` : ""}${m.hp ? ` · ${m.hp} HP` : ""} · ${esc(m.src)}${m.extra ? ` <span class="tag">older book</span>` : ""}</div>
    <div><span class="label">Attack routine</span><ul>${m.rt.length ? lines(m.rt) : "<li>No attack rolls</li>"}</ul></div>
    ${sv ? `<div><span class="label">Save ability</span> ${svText}</div>` : ""}`;
}
/**
 * Damage distribution of one attack round, with the build's reaction available
 * (Shield, or Absorb Elements when it isn't being saved for an elemental breath).
 */
function attackRoundPmf(cb: Compiled, routine: Routine, ac: number, opener: Opener | null): Pmf {
  if (!routine.length) return Float64Array.of(1);
  const av = cb.avoidMelee;
  if (cb.shieldSlots === null) return roundPmf(routine, ac + 5, cb.mode, cb.resist, Infinity, av);
  const openerElemental = !!opener && opener.sv.comps.some((c) => RESIST_GROUPS.elem.includes(c.type as never));
  const sOk = cb.shieldSlots > 0;
  const aOk = cb.absorb > 0 && !openerElemental && hasElemental(routine);
  if (!sOk && !aOk) return roundPmf(routine, ac, cb.mode, cb.resist, Infinity, av);
  const r = roundReaction(routine, ac, cb.mode, cb.resist, sOk, aOk, Infinity, av);
  return addInto(addInto(addInto(null, r.none), r.shield), r.absorb);
}
function renderDuel() {
  const m = duelMonster;
  if (!m) return;
  renderMonCard(m);
  const lvlIn = +inputVal("#duel-level");
  const lvl = lvlIn >= 1 && lvlIn <= 20 ? Math.round(lvlIn) : levelFor(m.cr);
  $<HTMLInputElement>("#duel-level").placeholder = `= CR (${levelFor(m.cr)})`;
  const C = cap();
  const N = standN();
  const res = activeBuilds().map(({ b, cb }) => {
    const f = fight(m, cb, lvl, C);
    const pmf = attackRoundPmf(cb, f.routine, f.ac, f.opener);
    const hit = f.routine.length ? routineHitChance(f.routine, f.ac, cb.mode, cb.avoidMelee) : NaN;
    return { b, f, pmf, hit, mean: pmfMean(pmf) };
  });
  if (!res.length) {
    $("#duel-table").innerHTML = `<p class="muted">Show at least one build to see results.</p>`;
    $("#ch-surv").innerHTML = "";
    $("#ch-dmg").innerHTML = "";
    return;
  }
  const best = Math.max(...res.map((r) => r.f.rounds));
  $("#duel-table").innerHTML = `<table>
    <thead><tr><th>Level ${lvl}</th><th>AC</th><th>HP</th><th>Hit %</th><th>Dmg/round</th><th>Fail save</th><th>Rounds</th><th>Up after ${N}</th></tr></thead>
    <tbody>${res.map((r) => `<tr>
      <td><span class="swatch" style="background:${color(r.b)}"></span>${esc(r.b.name)}</td>
      <td>${r.f.ac}</td><td>${r.f.hp}</td>
      <td>${r.f.routine.length ? pct(r.hit) : "can't reach you"}</td>
      <td>${fix(r.mean)}</td>
      <td>${r.f.opener ? pct(r.f.opener.pFail) : "–"}</td>
      <td class="${r.f.rounds === best ? "best" : ""}">${fix(r.f.rounds)}${r.f.stand[C] > 0.5 ? "+" : ""}</td>
      <td>${pct(r.f.stand[N])}</td></tr>`).join("")}</tbody></table>
    <p class="note">Rounds: expected rounds survived in a fight of up to ${C} rounds ("+" means you're usually still up at the end). Hit %: the monster's chance to hit you. Dmg/round: average damage from one round of its attacks, after Shield and resistance. Fail save: your chance to fail its breath weapon or other save ability.</p>`;
  drawChart($("#ch-surv"), {
    title: "Likelihood of still being up",
    sub: `Level ${lvl} vs ${m.name}, by round`,
    x: [...Array(C + 1).keys()], xTitle: "Round", xTipFmt: (l) => `After round ${l}`,
    series: res.map((r) => ({ name: r.b.name, color: color(r.b), values: [...r.f.stand] })),
    yMin: 0, yMax: 1, yFmt: (v) => pct(v), yTickFmt: (v) => pct(v),
  });
  let maxX = 1;
  for (const r of res) {
    let c = 0;
    for (let i = 0; i < r.pmf.length; i++) {
      c += r.pmf[i];
      if (c >= 0.998) { maxX = Math.max(maxX, i); break; }
    }
  }
  drawChart($("#ch-dmg"), {
    title: "Damage from one round of attacks",
    sub: "Chance a single attack round deals at least this much",
    x: [...Array(maxX + 1).keys()], xTitle: "Damage", xTipFmt: (l) => `${l}+ damage`,
    series: res.map((r) => {
      const ex: number[] = [];
      let tail = 1;
      for (let i = 0; i <= maxX; i++) {
        ex.push(Math.max(0, tail));
        tail -= r.pmf[i] ?? 0;
      }
      return { name: r.b.name, color: color(r.b), values: ex };
    }),
    yMin: 0, yMax: 1, yFmt: (v) => pct(v, 1), yTickFmt: (v) => pct(v),
  });
}
function pickMonster(text: string) {
  const t = text.trim().toLowerCase();
  if (!t) return;
  const m = monsters.find((x) => monsterLabel(x).toLowerCase() === t)
    ?? monsters.find((x) => x.name.toLowerCase() === t)
    ?? monsters.find((x) => x.name.toLowerCase().startsWith(t))
    ?? monsters.find((x) => x.name.toLowerCase().includes(t));
  if (m) {
    duelMonster = m;
    $<HTMLInputElement>("#mon-search").value = monsterLabel(m);
    scheduleUpdate();
  }
}
$("#mon-search").addEventListener("change", (e) => pickMonster((e.target as HTMLInputElement).value));
$("#mon-search").addEventListener("keydown", (e) => {
  if (e.key === "Enter") pickMonster((e.target as HTMLInputElement).value);
});
$("#duel-level").addEventListener("input", () => scheduleUpdate());

/* ---- custom monster */
interface CmAttack { n: number; toHit: number; dmg: string; type: string; kind: string }
const cmAtks: CmAttack[] = [
  { n: 2, toHit: 6, dmg: "2d8+4", type: "bludgeoning", kind: "m" },
  { n: 0, toHit: 6, dmg: "2d6+4", type: "piercing", kind: "r" },
];
function renderCmAtks() {
  $("#cm-atks").innerHTML = cmAtks.map((a, i) => `<div class="cm-atk">
    <input type="number" min="0" max="8" value="${a.n}" data-i="${i}" data-k="n" id="cm-n-${i}" aria-label="Count">
    <input type="number" value="${a.toHit}" data-i="${i}" data-k="toHit" id="cm-h-${i}" aria-label="To-hit bonus">
    <input type="text" value="${esc(a.dmg)}" data-i="${i}" data-k="dmg" id="cm-d-${i}" aria-label="Damage dice">
    <select data-i="${i}" data-k="type" id="cm-t-${i}" aria-label="Damage type">${DAMAGE_TYPES.map((t) => opt(t, t, a.type)).join("")}</select>
    <select data-i="${i}" data-k="kind" id="cm-k-${i}" aria-label="Reach">${opt("m", "Melee", a.kind)}${opt("r", "Ranged", a.kind)}${opt("mr", "Either", a.kind)}</select>
    <button class="icon-btn" type="button" data-del="${i}" aria-label="Remove attack">✕</button></div>`).join("");
}
$("#cm-atks").addEventListener("input", (e) => {
  const el = e.target as HTMLInputElement;
  if (el.dataset.i == null) return;
  const a = cmAtks[+el.dataset.i] as unknown as Record<string, string | number>;
  a[el.dataset.k!] = el.type === "number" ? +el.value : el.value;
});
$("#cm-atks").addEventListener("click", (e) => {
  const b = (e.target as Element).closest<HTMLElement>("[data-del]");
  if (b) { cmAtks.splice(+b.dataset.del!, 1); renderCmAtks(); }
});
$("#cm-add-atk").addEventListener("click", () => {
  cmAtks.push({ n: 1, toHit: 6, dmg: "1d8+3", type: "slashing", kind: "m" });
  renderCmAtks();
});
$("#cm-sv-type").innerHTML = DAMAGE_TYPES.map((t) => opt(t, t, "fire")).join("");
$("#cm-use").addEventListener("click", () => {
  const atks = cmAtks.filter((a) => a.n > 0).map((a, i) => {
    const d = parseDice(a.dmg);
    const atk: Attack = { name: `Attack ${i + 1}`, toHit: +a.toHit, kinds: a.kind, comps: [{ terms: d.terms, flat: d.flat, type: a.type }] };
    return { atk, n: a.n };
  });
  const R = (f: (k: string) => boolean): Routine => atks.filter((x) => f(x.atk.kinds)).map((x) => ({ a: x.atk, n: x.n }));
  const cr = +inputVal("#cm-cr") || 0;
  let sv: SaveAbility | null = null;
  if ($<HTMLInputElement>("#cm-sv-on").checked) {
    const d = parseDice(inputVal("#cm-sv-dmg"));
    const re = +inputVal("#cm-sv-re");
    sv = {
      name: "Save ability", ab: inputVal("#cm-sv-ab"), dc: +inputVal("#cm-sv-dc"),
      comps: [{ terms: d.terms, flat: d.flat, type: inputVal("#cm-sv-type") }],
      half: $<HTMLInputElement>("#cm-sv-half").checked, re: re || null, lim: !re,
    };
  }
  duelMonster = {
    name: inputVal("#cm-name") || "Custom monster", src: "custom", cr, crs: String(cr), ac: null, hp: null, extra: true,
    atks: atks.map((x) => x.atk), rt: R(() => true), rm: R((k) => k.includes("m")), rr: R((k) => k.includes("r")), sv,
  };
  $<HTMLInputElement>("#mon-search").value = "";
  scheduleUpdate();
});

/* ---- across CR */
interface AcrossAcc { rounds: Float64Array; stand: Float64Array[]; n: Float64Array; bandRounds: Float64Array; bandN: Float64Array }
let across: { key: string; acc: AcrossAcc[]; cap: number } | null = null;
let acrossToken = 0;
async function computeAcross(act: { b: Build; cb: Compiled }[]) {
  const C = cap();
  const off = +inputVal("#offset") || 0;
  const withExtra = $<HTMLInputElement>("#across-extra").checked;
  const key = JSON.stringify([act.map((x) => x.b), C, off, withExtra]);
  if (across?.key === key) return across;
  const token = ++acrossToken;
  const G = CR_GROUPS.length;
  const acc: AcrossAcc[] = act.map(() => ({
    rounds: new Float64Array(G), stand: Array.from({ length: G }, () => new Float64Array(C + 1)), n: new Float64Array(G),
    bandRounds: new Float64Array(BANDS.length), bandN: new Float64Array(BANDS.length),
  }));
  const list = monsters.filter((m) => m.rt.length && (withExtra || !m.extra));
  const prog = $("#across-progress");
  for (let i = 0; i < list.length; i++) {
    const m = list[i];
    const g = crGroup(m.cr);
    const band = bandOf(m.cr);
    const lvl = levelFor(m.cr, off);
    act.forEach(({ cb }, k) => {
      const f = fight(m, cb, lvl, C);
      const a = acc[k];
      a.rounds[g] += f.rounds;
      a.n[g] += 1;
      for (let r = 0; r <= C; r++) a.stand[g][r] += f.stand[r];
      if (band >= 0) { a.bandRounds[band] += f.rounds; a.bandN[band] += 1; }
    });
    if (i % 25 === 24) {
      prog.textContent = `Fighting every monster… ${i + 1} of ${list.length}`;
      await new Promise((r) => setTimeout(r, 0));
      if (token !== acrossToken) return null;
    }
  }
  prog.textContent = `${list.length} monsters × ${act.length} builds, at level = CR ${off >= 0 ? "+" : "−"} ${Math.abs(off)} (kept within 1–20).`;
  across = { key, acc, cap: C };
  return across;
}
let relChoice: number | null = null;
async function renderAcross() {
  const act = activeBuilds();
  const relSel = $<HTMLSelectElement>("#rel-build");
  relSel.innerHTML = act.map(({ b }) => `<option value="${b.id}">${esc(b.name)}</option>`).join("");
  if (relChoice && act.some(({ b }) => b.id === relChoice)) relSel.value = String(relChoice);
  const metric = inputVal("#metric") as "rounds" | "stand" | "rel";
  $("#rel-wrap").hidden = metric !== "rel";
  if (!act.length) {
    $("#ch-across").innerHTML = `<p class="muted">Show at least one build to see results.</p>`;
    $("#across-bands").innerHTML = "";
    return;
  }
  const data = await computeAcross(act);
  if (!data || currentTab !== "across") return;
  const N = standN();
  const refIdx = Math.max(0, act.findIndex(({ b }) => b.id === +relSel.value));
  const ref = data.acc[refIdx];
  const series = act.map(({ b }, k) => {
    const a = data.acc[k];
    const values = CR_GROUPS.map((_, g) => {
      if (!a.n[g]) return null;
      if (metric === "rounds") return a.rounds[g] / a.n[g];
      if (metric === "stand") return a.stand[g][N] / a.n[g];
      return a.rounds[g] / ref.rounds[g];
    });
    return { name: b.name, color: color(b), values };
  });
  const fmt = {
    rounds: (v: number | null) => fix(v, 1),
    stand: (v: number | null) => pct(v),
    rel: (v: number | null) => (v == null ? "–" : `${v.toFixed(2)}×`),
  }[metric];
  const title = {
    rounds: `Expected rounds survived (fight of up to ${data.cap} rounds)`,
    stand: `Likelihood of still being up after ${N} rounds`,
    rel: `Rounds survived relative to ${act[refIdx].b.name}`,
  }[metric];
  drawChart($("#ch-across"), {
    title, sub: "Average over monsters of each CR; your level = the monster's CR",
    xLabels: CR_GROUPS, xTitle: "Monster CR", xTipFmt: (l) => `CR ${l}`,
    series, yMin: metric === "rel" ? undefined : 0, yMax: metric === "stand" ? 1 : undefined,
    yFmt: fmt, yTickFmt: (v) => fmt(v), height: 320,
  });
  $("#across-bands").innerHTML = `<table><thead><tr><th>Rounds survived by CR band</th>${BANDS.map((b) => `<th>${b[2]}</th>`).join("")}</tr></thead><tbody>${
    act.map(({ b }, k) => {
      const a = data.acc[k];
      return `<tr><td><span class="swatch" style="background:${color(b)}"></span>${esc(b.name)}</td>${BANDS.map((_, j) => `<td>${a.bandN[j] ? fix(a.bandRounds[j] / a.bandN[j]) : "–"}</td>`).join("")}</tr>`;
    }).join("")}</tbody></table>`;
}
$("#metric").addEventListener("change", () => void renderAcross());
$("#rel-build").addEventListener("change", (e) => { relChoice = +(e.target as HTMLSelectElement).value; void renderAcross(); });
$("#offset").addEventListener("input", () => scheduleUpdate());
$("#across-extra").addEventListener("change", () => scheduleUpdate());

/* ---- AC & to-hit */
function renderAC() {
  const mode = inputVal("#ac-mode") as RollMode;
  const list = monsters.filter((m) => m.rt.length && !m.extra); // 2024 books only
  const groups: number[][] = CR_GROUPS.map(() => []);
  for (const m of list) {
    let t = 0;
    let n = 0;
    for (const { a, n: c } of m.rt) if (a.toHit < AUTO_HIT) { t += a.toHit * c; n += c; }
    if (n) groups[crGroup(m.cr)].push(t / n);
  }
  const quant = (arr: number[], p: number) => {
    if (!arr.length) return null;
    const s = [...arr].sort((a, b) => a - b);
    const i = (s.length - 1) * p;
    const lo = Math.floor(i);
    return s[lo] + (s[Math.ceil(i)] - s[lo]) * (i - lo);
  };
  drawChart($("#ch-tohit"), {
    title: "Monster to-hit bonus by CR",
    sub: "Median of each monster's attack routine; the band covers the middle 80% of monsters",
    xLabels: CR_GROUPS, xTitle: "Monster CR", xTipFmt: (l) => `CR ${l}`,
    series: [{ name: "To-hit (median)", color: "var(--s1)", values: groups.map((g) => quant(g, 0.5)), lo: groups.map((g) => quant(g, 0.1)), hi: groups.map((g) => quant(g, 0.9)) }],
    yFmt: (v) => (v == null ? "–" : `+${v.toFixed(1)}`), yTickFmt: (v) => `+${v}`, height: 260, noEndLabels: true,
  });
  const acs = Array.from({ length: 17 }, (_, i) => 10 + i);
  const hit = BANDS.map(() => acs.map(() => 0));
  const dpr = BANDS.map(() => [...acs, 27].map(() => 0));
  const cnt = BANDS.map(() => 0);
  for (const m of list) {
    const bi = bandOf(m.cr);
    if (bi < 0) continue;
    cnt[bi]++;
    acs.forEach((ac, j) => { hit[bi][j] += routineHitChance(m.rt, ac, mode); });
    [...acs, 27].forEach((ac, j) => { dpr[bi][j] += expectedRoutine(m.rt, ac, mode); });
  }
  const bandColor = (i: number) => `var(--b${i + 1})`;
  drawChart($("#ch-hit"), {
    title: "Monster hit chance by your AC", sub: "Average over the monsters in each CR band",
    x: acs, xTitle: "Your AC", xTipFmt: (l) => `AC ${l}`,
    series: BANDS.map((b, i) => ({ name: b[2], color: bandColor(i), values: hit[i].map((v) => (cnt[i] ? v / cnt[i] : null)) })),
    yMin: 0, yMax: 1, yFmt: (v) => pct(v), yTickFmt: (v) => pct(v),
  });
  drawChart($("#ch-marg"), {
    title: "Damage cut by one more point of AC", sub: "Share of attack damage removed going from this AC to AC + 1",
    x: acs, xTitle: "Your AC", xTipFmt: (l) => `AC ${l} → ${+l + 1}`,
    series: BANDS.map((b, i) => ({ name: b[2], color: bandColor(i), values: acs.map((_, j) => (dpr[i][j] > 0 ? 1 - dpr[i][j + 1] / dpr[i][j] : null)) })),
    yMin: 0, yFmt: (v) => pct(v, 1), yTickFmt: (v) => pct(v),
  });
}
$("#ac-mode").addEventListener("change", () => renderAC());

/* ---------------------------------------------------------------- boot */
load();
renderBuilds();
renderCmAtks();
fetch(`${import.meta.env.BASE_URL}data/monsters.json`)
  .then((r) => {
    if (!r.ok) throw new Error(String(r.status));
    return r.json() as Promise<MonsterRecord[]>;
  })
  .then((data) => {
    monsters = data.map(prepMonster).sort((a, b) => a.cr - b.cr || a.name.localeCompare(b.name));
    const extras = monsters.filter((m) => m.extra);
    $("#mcount").textContent = String(monsters.length - extras.length);
    $("#extra-count").textContent = extras.length
      ? `Include ${extras.length} older-book monsters (${extras.map((m) => m.name).join(", ")})`
      : "Include older-book monsters";
    $<HTMLInputElement>("#mon-search").placeholder = `Search ${monsters.length} monsters`;
    $("#mon-list").innerHTML = monsters.map((m) => `<option value="${esc(monsterLabel(m))}"></option>`).join("");
    duelMonster = monsters.find((m) => m.name === "Adult Red Dragon") ?? monsters[0];
    $<HTMLInputElement>("#mon-search").value = monsterLabel(duelMonster);
    showTab(location.hash.slice(1));
  })
  .catch(() => {
    $("#mon-card").textContent = "Couldn't load the monster data (data/monsters.json). Run `npm run data` to regenerate it, then reload.";
  });

/**
 * Small dependency-free SVG line charts: responsive, theme-aware (colors are CSS
 * custom properties), crosshair + tooltip on hover, legend for 2+ series, direct
 * end labels for up to 4 series, and a table view for every chart.
 */

export interface Series {
  name: string;
  color: string; // CSS color, usually var(--s1)
  values: (number | null)[];
  lo?: (number | null)[];
  hi?: (number | null)[];
}
export interface ChartConfig {
  title: string;
  sub?: string;
  series: Series[];
  /** numeric x values ... */
  x?: number[];
  /** ... or categorical labels */
  xLabels?: string[];
  xTitle?: string;
  xFmt?: (v: number) => string;
  xTipFmt?: (label: string) => string;
  yFmt?: (v: number | null) => string;
  yTickFmt?: (v: number) => string;
  yMin?: number;
  yMax?: number;
  height?: number;
  noEndLabels?: boolean;
}

type Host = HTMLElement & { _cfg?: ChartConfig; _observed?: boolean; _table?: boolean };

const esc = (s: unknown) =>
  String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
const ok = (v: number | null | undefined): v is number => v != null && !Number.isNaN(v);

const ro = new ResizeObserver((entries) => {
  for (const e of entries) {
    const h = e.target as Host;
    if (h._cfg) drawChart(h, h._cfg);
  }
});

export function niceTicks(min: number, max: number, count = 5) {
  if (max - min < 1e-9) max = min + 1;
  const step0 = (max - min) / count;
  const mag = 10 ** Math.floor(Math.log10(step0));
  const err = step0 / mag;
  const step = (err >= 7.5 ? 10 : err >= 3.5 ? 5 : err >= 1.5 ? 2 : 1) * mag;
  const lo = Math.floor(min / step + 1e-9) * step;
  const hi = Math.ceil(max / step - 1e-9) * step;
  const ticks: number[] = [];
  for (let v = lo; v <= hi + step / 2; v += step) ticks.push(+v.toFixed(10));
  return { lo, hi, ticks };
}

export function drawChart(host: Host, cfg: ChartConfig): void {
  host._cfg = cfg;
  if (!host._observed) {
    ro.observe(host);
    host._observed = true;
  }
  const series = cfg.series.filter((s) => s.values.some(ok));
  const tableOpen = host._table === true;
  host.innerHTML = `
    <div><div class="chart-title">${esc(cfg.title)}</div>${cfg.sub ? `<div class="chart-sub">${esc(cfg.sub)}</div>` : ""}</div>
    ${series.length >= 2 ? `<div class="legend">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>` : ""}
    <div class="plot"></div>
    <div class="chart-foot"><button class="linkbtn" type="button">${tableOpen ? "Hide table" : "Show as table"}</button></div>
    <div class="tablewrap" ${tableOpen ? "" : "hidden"}></div>`;
  const plot = host.querySelector<HTMLElement>(".plot")!;
  const W = Math.max(260, plot.clientWidth || host.clientWidth || 600);
  const H = cfg.height ?? 280;
  const numeric = !!cfg.x;
  const xs = cfg.x ?? (cfg.xLabels ?? []).map((_, i) => i);
  const n = xs.length;
  if (!n || !series.length) {
    plot.innerHTML = `<p class="muted">Nothing to show yet.</p>`;
    return;
  }
  const xLabel = (i: number) => (numeric ? (cfg.xFmt ?? String)(xs[i]) : cfg.xLabels![i]);
  const endLabels = series.length <= 4 && W >= 560 && !cfg.noEndLabels;
  const m = { l: 46, r: endLabels ? 156 : 14, t: 10, b: cfg.xTitle ? 40 : 24 };
  const iw = W - m.l - m.r;
  const ih = H - m.t - m.b;

  const all = series.flatMap((s) => [...s.values, ...(s.lo ?? []), ...(s.hi ?? [])]).filter(ok);
  const ymin = cfg.yMin ?? Math.min(0, ...all);
  const ymax = cfg.yMax ?? Math.max(...all, ymin + 1e-6);
  const yt = niceTicks(ymin, ymax, Math.max(3, Math.round(ih / 50)));
  if (cfg.yMin != null) yt.lo = cfg.yMin;
  if (cfg.yMax != null) yt.hi = cfg.yMax;
  yt.ticks = yt.ticks.filter((v) => v >= yt.lo - 1e-9 && v <= yt.hi + 1e-9);

  const x0 = xs[0];
  const x1 = xs[n - 1];
  const X = (v: number) => m.l + (x1 === x0 ? iw / 2 : ((v - x0) / (x1 - x0)) * iw);
  const clampY = (v: number) => Math.min(yt.hi, Math.max(yt.lo, v));
  const Y = (v: number) => m.t + ih - ((clampY(v) - yt.lo) / (yt.hi - yt.lo)) * ih;
  const tickFmt = cfg.yTickFmt ?? ((v: number) => String(v));
  const valFmt = cfg.yFmt ?? ((v: number | null) => (ok(v) ? v.toFixed(2) : "–"));

  let svg = `<svg viewBox="0 0 ${W} ${H}" height="${H}" role="img" aria-label="${esc(cfg.title)}">`;
  for (const v of yt.ticks) {
    svg += `<line x1="${m.l}" x2="${m.l + iw}" y1="${Y(v)}" y2="${Y(v)}" class="gridline"/>`;
    svg += `<text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${esc(tickFmt(v))}</text>`;
  }
  svg += `<line x1="${m.l}" x2="${m.l + iw}" y1="${m.t + ih}" y2="${m.t + ih}" class="axisline"/>`;
  let xticks: number[];
  if (numeric) xticks = niceTicks(x0, x1, Math.max(3, Math.round(iw / 70))).ticks.filter((v) => v >= x0 && v <= x1);
  else {
    const every = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(iw / 42))));
    xticks = xs.filter((i) => i % every === 0 || i === n - 1);
  }
  for (const v of xticks) {
    svg += `<line x1="${X(v)}" x2="${X(v)}" y1="${m.t + ih}" y2="${m.t + ih + 4}" class="axisline"/>`;
    svg += `<text x="${X(v)}" y="${m.t + ih + 16}" text-anchor="middle">${esc(numeric ? (cfg.xFmt ?? String)(v) : cfg.xLabels![v])}</text>`;
  }
  if (cfg.xTitle) svg += `<text x="${m.l + iw / 2}" y="${H - 4}" text-anchor="middle">${esc(cfg.xTitle)}</text>`;

  const path = (vals: (number | null)[]) => {
    let d = "";
    let pen = false;
    vals.forEach((v, i) => {
      if (!ok(v)) {
        pen = false;
        return;
      }
      d += `${pen ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(v).toFixed(1)}`;
      pen = true;
    });
    return d;
  };
  for (const s of series) {
    if (!s.lo || !s.hi) continue;
    const pts = xs.map((_, i) => i).filter((i) => ok(s.lo![i]) && ok(s.hi![i]));
    if (!pts.length) continue;
    let d = pts.map((i, k) => `${k ? "L" : "M"}${X(xs[i]).toFixed(1)},${Y(s.hi![i]!).toFixed(1)}`).join("");
    for (const i of [...pts].reverse()) d += `L${X(xs[i]).toFixed(1)},${Y(s.lo![i]!).toFixed(1)}`;
    svg += `<path d="${d}Z" style="fill:${s.color};opacity:0.16"/>`;
  }
  for (const s of series) {
    svg += `<path d="${path(s.values)}" fill="none" style="stroke:${s.color}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>`;
  }
  if (endLabels) {
    const labs = series.map((s) => {
      let i = s.values.length - 1;
      while (i > 0 && !ok(s.values[i])) i--;
      return { s, y: Y(s.values[i] ?? 0) };
    }).sort((a, b) => a.y - b.y);
    for (let i = 1; i < labs.length; i++) if (labs[i].y - labs[i - 1].y < 15) labs[i].y = labs[i - 1].y + 15;
    const over = labs.length ? labs[labs.length - 1].y - (m.t + ih) : 0;
    if (over > 0) for (const l of labs) l.y -= over;
    for (const l of labs) {
      const nm = l.s.name.length > 23 ? l.s.name.slice(0, 22) + "…" : l.s.name;
      svg += `<text class="endlbl" x="${m.l + iw + 8}" y="${l.y + 4}">${esc(nm)}</text>`;
    }
  }
  svg += `<g class="hover" style="display:none"><line class="ch axisline" y1="${m.t}" y2="${m.t + ih}"/>${series.map(() => `<circle r="4" stroke-width="2" class="ring"/>`).join("")}</g>`;
  svg += `<rect class="hit" x="${m.l}" y="${m.t}" width="${iw}" height="${ih}" fill="transparent"/></svg>`;
  plot.innerHTML = svg + `<div class="tip" hidden></div>`;

  const svgEl = plot.querySelector("svg")!;
  const hov = plot.querySelector<SVGGElement>(".hover")!;
  const ch = plot.querySelector<SVGLineElement>(".ch")!;
  const tip = plot.querySelector<HTMLElement>(".tip")!;
  const circles = [...hov.querySelectorAll("circle")];
  const move = (ev: PointerEvent) => {
    const r = svgEl.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * W;
    let best = 0;
    let bd = Infinity;
    xs.forEach((v, i) => {
      const d = Math.abs(X(v) - px);
      if (d < bd) {
        bd = d;
        best = i;
      }
    });
    const cx = X(xs[best]);
    hov.style.display = "";
    ch.setAttribute("x1", String(cx));
    ch.setAttribute("x2", String(cx));
    series.forEach((s, k) => {
      const v = s.values[best];
      const c = circles[k];
      if (!ok(v)) {
        c.style.display = "none";
        return;
      }
      c.style.display = "";
      c.setAttribute("cx", String(cx));
      c.setAttribute("cy", String(Y(v)));
      c.style.fill = s.color;
    });
    tip.innerHTML =
      `<div class="t">${esc((cfg.xTipFmt ?? ((l) => l))(xLabel(best)))}</div>` +
      series.map((s) => {
        const band = s.lo && s.hi ? ` <span class="muted">(${esc(valFmt(s.lo[best]))}–${esc(valFmt(s.hi[best]))})</span>` : "";
        return `<div class="r"><span><i style="background:${s.color}"></i>${esc(s.name)}</span><b class="num">${esc(valFmt(s.values[best]))}${band}</b></div>`;
      }).join("");
    tip.hidden = false;
    const scale = r.width / W;
    let left = cx * scale + 12;
    if (left + tip.offsetWidth > r.width) left = cx * scale - tip.offsetWidth - 12;
    tip.style.left = `${Math.max(0, left)}px`;
    tip.style.top = `${Math.max(0, ev.clientY - r.top - tip.offsetHeight / 2)}px`;
  };
  const hit = plot.querySelector<SVGRectElement>("rect.hit")!;
  hit.addEventListener("pointermove", move);
  hit.addEventListener("pointerdown", move);
  hit.addEventListener("pointerleave", () => {
    hov.style.display = "none";
    tip.hidden = true;
  });

  const tw = host.querySelector<HTMLElement>(".tablewrap")!;
  if (tableOpen) {
    tw.innerHTML = `<table><thead><tr><th>${esc(cfg.xTitle ?? "")}</th>${series.map((s) => `<th>${esc(s.name)}</th>`).join("")}</tr></thead><tbody>${
      xs.map((_, i) => `<tr><td>${esc(xLabel(i))}</td>${series.map((s) => `<td>${esc(valFmt(s.values[i]))}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  }
  host.querySelector(".chart-foot button")!.addEventListener("click", () => {
    host._table = !host._table;
    drawChart(host, cfg);
  });
}

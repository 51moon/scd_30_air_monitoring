// Air quality dashboard: fetches /api/latest and /api/data and draws
// simple SVG line charts (no external libraries, works offline).
"use strict";

// /api/latest is a single-row query, cheap enough to poll often; the charts
// are only reloaded when it reports a new measurement row
const POLL_MS = 5 * 1000;
const SVG_NS = "http://www.w3.org/2000/svg";
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const RANGES = ["1h", "2h", "6h", "12h", "24h", "2d", "7d", "30d", "1y"];
let currentRange = RANGES.includes(localStorage.getItem("range")) ? localStorage.getItem("range") : "24h";
let lastData = null;

// ---------------------------------------------------------------- helpers

function co2Rating(ppm) {
  if (ppm < 1000) return ["good", "good"];
  if (ppm < 2000) return ["warn", "ventilate!"];
  return ["bad", "poor"];
}

const pad2 = (n) => String(n).padStart(2, "0");

function fmtTime(ts, withDate) {
  const d = new Date(ts * 1000);
  const t = `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
  return withDate ? `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]} ${t}` : t;
}

function el(name, attrs, parent) {
  const e = document.createElementNS(SVG_NS, name);
  for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

// "nice" tick spacing for a value span, aiming at about `count` ticks
function niceStep(span, count) {
  const raw = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  return (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
}

// time ticks aligned to local hours / days / months
function timeTicks(t0, t1, maxTicks) {
  const M = 60, H = 3600, D = 86400;
  const span = t1 - t0;
  const ticks = [];
  if (span > 60 * D) {                                   // months
    const d = new Date(t0 * 1000);
    d.setDate(1); d.setHours(0, 0, 0, 0);
    const every = Math.ceil((span / (30 * D)) / maxTicks);
    while (d.getTime() / 1000 <= t1) {
      const ts = d.getTime() / 1000;
      if (ts >= t0 && d.getMonth() % every === 0) ticks.push([ts, MONTHS[d.getMonth()]]);
      d.setMonth(d.getMonth() + 1);
    }
    return ticks;
  }
  const steps = [10 * M, 15 * M, 30 * M, H, 2 * H, 3 * H, 6 * H, 12 * H, D, 2 * D, 5 * D, 7 * D];
  const step = steps.find((s) => span / s <= maxTicks) || 7 * D;
  const d = new Date(t0 * 1000);
  d.setSeconds(0, 0);
  if (step >= H) d.setMinutes(0);
  if (step >= D) d.setHours(0);
  while (d.getTime() / 1000 <= t1) {
    const ts = d.getTime() / 1000;
    const ok = step >= D
      ? Math.round((ts - new Date(2024, 0, 1).getTime() / 1000) / D) % (step / D) === 0
      : step >= H ? d.getHours() % (step / H) === 0
      : d.getMinutes() % (step / M) === 0;
    if (ts >= t0 && ok) {
      ticks.push([ts, step >= D ? `${WEEKDAYS[d.getDay()]} ${d.getDate()} ${MONTHS[d.getMonth()]}`
                                : `${d.getHours() === 0 && d.getMinutes() === 0 && span > 12 * H ? WEEKDAYS[d.getDay()] + " " : ""}${pad2(d.getHours())}:${pad2(d.getMinutes())}`]);
    }
    if (step >= D) d.setDate(d.getDate() + 1);
    else if (step >= H) d.setHours(d.getHours() + 1);
    else d.setMinutes(d.getMinutes() + 1);
  }
  return ticks;
}

// ------------------------------------------------------------------ chart

/**
 * Median as a line, min..max as a shaded band.
 * opts: {ts, step, t0, t1, median: [], min: [], max: [], include: [y...],
 *        thresholds: [{y, color}], decimals, unit}
 */
function drawChart(container, opts) {
  container.textContent = "";
  const W = container.clientWidth, H = container.clientHeight;
  const m = { l: 44, r: 8, t: 8, b: 22 };
  const pw = W - m.l - m.r, ph = H - m.t - m.b;

  if (!opts.ts.length) {
    const div = document.createElement("div");
    div.className = "empty";
    div.textContent = "No data in this time range";
    container.appendChild(div);
    return;
  }

  // y domain
  let lo = Infinity, hi = -Infinity;
  for (const v of opts.min) lo = Math.min(lo, v);
  for (const v of opts.max) hi = Math.max(hi, v);
  for (const v of opts.include || []) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  const yStep = niceStep(hi - lo, 4);
  lo = Math.floor(lo / yStep) * yStep;
  hi = Math.ceil(hi / yStep) * yStep;

  const x = (t) => m.l + ((t - opts.t0) / (opts.t1 - opts.t0)) * pw;
  const y = (v) => m.t + ph - ((v - lo) / (hi - lo)) * ph;

  const svg = el("svg", { viewBox: `0 0 ${W} ${H}` }, container);
  const axis = el("g", { class: "axis" }, svg);

  // horizontal grid + y labels
  for (let v = lo; v <= hi + yStep / 2; v += yStep) {
    el("line", { class: "gridline", x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }, axis);
    const t = el("text", { x: m.l - 6, y: y(v) + 4, "text-anchor": "end" }, axis);
    t.textContent = v.toFixed(yStep < 1 ? 1 : 0);
  }
  // time labels
  for (const [ts, label] of timeTicks(opts.t0, opts.t1, Math.max(2, Math.floor(pw / 90)))) {
    el("line", { class: "gridline", x1: x(ts), x2: x(ts), y1: m.t, y2: m.t + ph }, axis);
    const t = el("text", { x: x(ts), y: H - 6, "text-anchor": "middle" }, axis);
    t.textContent = label;
  }
  // thresholds
  for (const th of opts.thresholds || []) {
    if (th.y > lo && th.y < hi) {
      el("line", { class: "threshold", stroke: th.color, x1: m.l, x2: W - m.r, y1: y(th.y), y2: y(th.y) }, svg);
    }
  }
  // split into contiguous segments where data is missing
  const gap = opts.step * 2.5;
  const segments = [];
  for (let i = 0; i < opts.ts.length; i++) {
    if (i === 0 || opts.ts[i] - opts.ts[i - 1] > gap) segments.push([]);
    segments[segments.length - 1].push(i);
  }
  const pt = (i, v) => `${x(opts.ts[i]).toFixed(1)},${y(v).toFixed(1)}`;
  let band = "", line = "";
  for (const seg of segments) {
    // band: along the maxima, then back along the minima
    band += "M" + seg.map((i) => pt(i, opts.max[i])).join("L")
          + "L" + seg.slice().reverse().map((i) => pt(i, opts.min[i])).join("L") + "Z";
    line += "M" + seg.map((i) => pt(i, opts.median[i])).join("L");
  }
  // gaps between segments: dashed straight line between the last median before
  // and the first median after the gap, so the curve stays readable but is
  // clearly marked as interpolated, not measured
  const gaps = [];
  for (let k = 1; k < segments.length; k++) {
    const prev = segments[k - 1];
    gaps.push([prev[prev.length - 1], segments[k][0]]);
  }
  el("path", { class: "band", d: band }, svg);
  el("path", { class: "series", d: line }, svg);
  if (gaps.length) {
    el("path", { class: "series interpolated",
                 d: gaps.map(([a, b]) => `M${pt(a, opts.median[a])}L${pt(b, opts.median[b])}`).join("") }, svg);
  }

  // hover: vertical cursor + tooltip with the nearest point
  const cursor = el("line", { class: "cursor", y1: m.t, y2: m.t + ph, visibility: "hidden" }, svg);
  const tip = document.getElementById("tooltip");
  const withDate = opts.t1 - opts.t0 > 86400;
  svg.addEventListener("pointermove", (ev) => {
    const rect = svg.getBoundingClientRect();
    const t = opts.t0 + ((ev.clientX - rect.left - m.l) / pw) * (opts.t1 - opts.t0);
    let a = 0, b = opts.ts.length - 1;
    while (b - a > 1) { const c = (a + b) >> 1; if (opts.ts[c] < t) a = c; else b = c; }
    const f = (v) => v.toFixed(opts.decimals);
    let px;
    if (opts.ts[a] < t && t < opts.ts[b] && opts.ts[b] - opts.ts[a] > gap) {
      // inside a gap: no measurement, show the interpolated value as such
      const w = (t - opts.ts[a]) / (opts.ts[b] - opts.ts[a]);
      px = x(t);
      tip.textContent = `${fmtTime(t, withDate)} · no measurement`
        + ` · interpolated ≈ ${f(opts.median[a] + w * (opts.median[b] - opts.median[a]))} ${opts.unit}`;
    } else if (t > opts.ts[b] && opts.t1 - opts.ts[b] > gap) {
      px = x(Math.min(t, opts.t1));
      tip.textContent = `${fmtTime(t, withDate)} · no measurement`;
    } else {
      const i = Math.abs(opts.ts[a] - t) < Math.abs(opts.ts[b] - t) ? a : b;
      px = x(opts.ts[i]);
      tip.textContent = `${fmtTime(opts.ts[i], withDate)} · median ${f(opts.median[i])} ${opts.unit}`
        + ` (${f(opts.min[i])} – ${f(opts.max[i])})`;
    }
    cursor.setAttribute("x1", px); cursor.setAttribute("x2", px);
    cursor.setAttribute("visibility", "visible");
    tip.hidden = false;
    const tx = Math.min(ev.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
    tip.style.left = `${tx}px`;
    tip.style.top = `${ev.clientY - 36}px`;
  });
  svg.addEventListener("pointerleave", () => {
    cursor.setAttribute("visibility", "hidden");
    tip.hidden = true;
  });
}

// ------------------------------------------------------------------- data

async function getJSON(url) {
  const r = await fetch(url, { cache: "no-store" });
  if (!r.ok) throw new Error(`${url}: ${r.status} ${await r.text()}`);
  return r.json();
}

function renderLatest(latest) {
  const upd = document.getElementById("updated");
  if (!latest) { upd.textContent = "no measurements yet"; return; }
  document.getElementById("v-co2").textContent = Math.round(latest.co2);
  document.getElementById("v-temp").textContent = latest.temp.toFixed(1);
  document.getElementById("v-rh").textContent = latest.rh.toFixed(0);
  const [cls, text] = co2Rating(latest.co2);
  document.getElementById("tile-co2").className = `tile ${cls}`;
  document.getElementById("v-rating").textContent = text;
  const age = Date.now() / 1000 - latest.ts;
  upd.textContent = `Updated ${fmtTime(latest.ts, age > 86400)}` + (age > 600 ? " (stale!)" : "");
}

function renderCharts() {
  const d = lastData;
  if (!d) return;
  const base = { ts: d.ts, step: d.step, t0: d.since, t1: Date.now() / 1000 };
  const css = getComputedStyle(document.documentElement);
  drawChart(document.getElementById("chart-co2"), {
    ...base, median: d.co2, min: d.co2_min, max: d.co2_max,
    include: [400, 1100],
    thresholds: [{ y: 1000, color: css.getPropertyValue("--warn") },
                 { y: 2000, color: css.getPropertyValue("--bad") }],
    decimals: 0, unit: "ppm",
  });
  drawChart(document.getElementById("chart-temp"), {
    ...base, median: d.temp, min: d.temp_min, max: d.temp_max, decimals: 1, unit: "°C",
  });
  drawChart(document.getElementById("chart-rh"), {
    ...base, median: d.rh, min: d.rh_min, max: d.rh_max, include: [40, 60],
    thresholds: [{ y: 40, color: css.getPropertyValue("--good") },
                 { y: 60, color: css.getPropertyValue("--good") }],
    decimals: 0, unit: "%",
  });
}

let lastTs = null;

// Reload the tiles, and the charts whenever a new measurement has been
// stored since the last load (or always, with force).
async function refresh(force) {
  try {
    const latest = await getJSON("/api/latest");
    renderLatest(latest);
    const ts = latest ? latest.ts : null;
    if (force || ts !== lastTs) {
      lastData = await getJSON(`/api/data?range=${currentRange}`);
      lastTs = ts;
      renderCharts();
    }
  } catch (e) {
    document.getElementById("updated").textContent = `Error: ${e.message}`;
  }
}

function selectRange(range) {
  currentRange = range;
  localStorage.setItem("range", range);
  for (const b of document.querySelectorAll("#ranges button")) {
    b.classList.toggle("active", b.dataset.range === range);
  }
  document.getElementById("export").href = `/api/export.csv?range=${range}`;
  refresh(true);
}

document.getElementById("ranges").addEventListener("click", (ev) => {
  if (ev.target.dataset.range) selectRange(ev.target.dataset.range);
});
let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(renderCharts, 150);
});

selectRange(currentRange);
setInterval(() => { if (!document.hidden) refresh(); }, POLL_MS);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });

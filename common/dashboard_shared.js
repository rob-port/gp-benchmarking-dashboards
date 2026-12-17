/* ================================================================ SHARED: helpers and charts
   The same in every benchmarking page: common/dashboard_shared.js, built into each page by
   common/dashboard.py where the template says SHARED_JS. Change it here, not in the pages. */

// Small tools
const $ = id => document.getElementById(id);
const css = name => getComputedStyle(document.documentElement).getPropertyValue(name).trim();   // a colour from the STYLE section
const nf = new Intl.NumberFormat("en-GB");
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmtMonth = m => new Date(m + "T00:00:00Z").toLocaleDateString("en-GB", { month: "short", year: "numeric", timeZone: "UTC" });
const fmtDay = d => new Date(d + "T00:00:00Z").toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const capital = s => s.replace(/^./, c => c.toUpperCase());
const andList = a => a.length < 2 ? a.join("") : a.slice(0, -1).join(", ") + " and " + a[a.length - 1];
// Rounding as Excel's ROUND: exact halves go away from zero (12.25 -> 12.3, -145.5 -> -146). The
// tiny 1e-9 stops computer arithmetic tipping a half the wrong way.
const roundAway = (x, places) => { const f = 10 ** places; return Math.sign(x) * Math.round(Math.abs(x) * f + 1e-9) / f || 0; };
function rgba(hex, alpha) {                        // "#6b6c67" + 0.35 -> see-through grey, for bands
  const n = parseInt(hex.replace("#", ""), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

// Colours: each practice shown gets the next of these (see --blue ... in the STYLE section)
const COLOURS = ["--blue", "--second", "--third", "--fourth"];
const colourOf = k => css(COLOURS[k % COLOURS.length]);   // the k-th practice shown

// "Data published 26 Nov 2026 · Page built 4 Dec 2026", for the page header (dates from the bundle)
function datesText(dates) {
  if (!dates) return "";
  return [dates.published && `Data published ${fmtDay(dates.published)}`, dates.built && `Page built ${fmtDay(dates.built)}`]
    .filter(Boolean).join(" · ");
}

// Shared chart settings, so every chart looks the same
function layout(extra) {
  return Object.assign({
    margin: { l: 56, r: 12, t: 8, b: 40 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    font: { family: css("--font"), color: css("--text-2"), size: 12 },
    hoverlabel: { bgcolor: css("--card"), bordercolor: css("--line"), font: { family: css("--font"), color: css("--text"), size: 12 } },
  }, extra);
}
const dateAxis = (o = {}) => Object.assign({ type: "date", tickformat: "%b %y", showgrid: false, linecolor: css("--line"),
  ticks: "outside", tickcolor: css("--line"), ticklen: 4, fixedrange: true }, o);
const valueAxis = (o = {}) => Object.assign({ gridcolor: css("--line"), zeroline: false, linecolor: "rgba(0,0,0,0)",
  fixedrange: true, automargin: true }, o);
const PLOT_OPTIONS = { displayModeBar: false, responsive: true };

// Value at a position in a sorted list (0.5 = median, 0.25 / 0.75 = edges of the middle half),
// the same as pandas' default (linear interpolation)
function quantile(sorted, q) {
  if (!sorted.length) return null;
  const pos = (sorted.length - 1) * q, lo = Math.floor(pos), hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}
// "Higher than 82%", or "Lower than ..." when below the middle (st: higherThan, lowerThan)
function position(st) {
  if (st.higherThan == null) return "";
  const up = st.higherThan >= st.lowerThan, share = up ? st.higherThan : st.lowerThan;
  return (up ? "Higher" : "Lower") + (share === 1 ? " than all" : ` than ${Math.round(share * 100)}%`);
}

// SPARKLINE: the small chart at the bottom of a card. One coloured line per practice shown,
// dotted line = the group median. S: one group-stats object per month (med, who[j].v). No axes, no hover.
function drawSparkline(id, x, S) {
  const lines = S.length ? S[0].who.length : 0;
  Plotly.react(id, [
    { x, y: S.map(s => s.med), type: "scatter", mode: "lines", line: { color: css("--text"), width: 1.2, dash: "dot" }, hoverinfo: "skip" },
    ...Array.from({ length: lines }, (_, j) => ({ x, y: S.map(s => s.who[j].v), type: "scatter", mode: "lines",
      line: { color: colourOf(j), width: 1.8 }, hoverinfo: "skip" })),
  ], { margin: { l: 0, r: 0, t: 2, b: 2 }, paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)", showlegend: false,
       xaxis: { visible: false, fixedrange: true }, yaxis: { visible: false, fixedrange: true } },
  { displayModeBar: false, responsive: true, staticPlot: true });
}

/* RANK CHART: one dot per practice in the group, with each practice shown as a big dot in its colour.
   o: row (every practice's figure), others (the group's other practices with a figure),
      st (group stats: vals, p25, med, p75, who[j].v), label(i) (hover text for practice i),
      hv(v) (a figure as text), name(w) (a shown practice's name), tickformat,
      dot (optional: { size, opacity, outline } for the other practices' dots when there are few),
      notNegative (optional: the measure can't be below zero). */
function drawRankChart(id, o) {
  const { row, others, st, label, hv, name } = o;
  const mine = st.who.filter(w => w.v != null), mineVals = mine.map(w => w.v);
  if (!others.length && !mine.length) { Plotly.purge(id); return; }
  // spread the dots up and down a little (always the same way) so they don't sit on top of each other
  const jitter = i => { const t = Math.sin(i * 12.9898) * 43758.5453; return (t - Math.floor(t)) * 2 - 1; };
  // x-axis range: the usual "extreme value" fences (quartiles -/+ 3 x the interquartile range),
  // cut back to the real data and always including the practices shown. Practices beyond the range
  // (usually recording problems) are shown as one arrow at each edge, with their real values in its hover label.
  const lo0 = st.vals.length ? st.vals[0] : Math.min(...mineVals), hi0 = st.vals.length ? st.vals[st.vals.length - 1] : Math.max(...mineVals);
  const iqr = st.p25 != null ? st.p75 - st.p25 : 0;
  let lo = st.p25 != null ? Math.max(lo0, st.p25 - 3 * iqr) : lo0, hi = st.p75 != null ? Math.min(hi0, st.p75 + 3 * iqr) : hi0;
  if (mine.length) { lo = Math.min(lo, ...mineVals); hi = Math.max(hi, ...mineVals); }
  if (o.notNegative) lo = Math.max(0, lo);
  // a little space either side; for measures that can't be negative, never below zero
  const neverNegative = lo0 >= 0 && mineVals.every(v => v >= 0);
  const pad = (hi - lo) * 0.06 || Math.abs(hi) * 0.1 || 1, x1 = hi + pad;
  // (if every value is the same, e.g. a change measured over no time, centre the axis on it)
  const x0 = hi === lo || !neverNegative || lo - pad >= 0 ? lo - pad : lo > 0 ? 0 : -pad * 0.4;
  const inside = others.filter(i => row[i] >= lo && row[i] <= hi);
  const below = others.filter(i => row[i] < lo), above = others.filter(i => row[i] > hi);
  const big = inside.length > 500;   // England: smaller, fainter dots
  const dot = o.dot || { size: 7, opacity: 0.75, outline: 0 };
  const traces = [{
    // plain SVG, not WebGL ("scattergl"), which many NHS remote desktops can't draw
    type: "scatter", mode: "markers", x: inside.map(i => row[i]), y: inside.map(jitter),
    marker: { color: css("--grey"), size: big ? 4 : dot.size, opacity: big ? 0.45 : dot.opacity,
              line: { color: css("--card"), width: big ? 0 : dot.outline } },
    customdata: inside.map(label), hovertemplate: "%{customdata}<extra></extra>",
  }];
  const edge = (x1 - x0) * 0.015;
  [[below, x0 + edge, "triangle-left"], [above, x1 - edge, "triangle-right"]].forEach(([list, x, symbol]) => {
    if (!list.length) return;
    const vals = list.map(i => row[i]).sort((a, b) => a - b);
    const text = list.length <= 8 ? list.sort((a, b) => row[a] - row[b]).map(label).join("<br>")
      : `${list.length} off scale: ${hv(vals[0])} to ${hv(vals[vals.length - 1])}`;
    traces.push({ type: "scatter", mode: "markers", x: [x], y: [0], marker: { color: css("--text-2"), size: 12, symbol },
      customdata: [text], hovertemplate: "%{customdata}<extra></extra>" });
  });
  const shapes = [];
  if (st.p25 != null) shapes.push({ type: "rect", xref: "x", yref: "paper", x0: st.p25, x1: st.p75, y0: 0, y1: 1,
    fillcolor: rgba(css("--grey"), 0.25), line: { width: 0 }, layer: "below" });
  if (st.med != null) shapes.push({ type: "line", xref: "x", yref: "paper", x0: st.med, x1: st.med, y0: 0, y1: 1,
    line: { color: css("--text"), width: 1.5, dash: "dash" } });
  // the practices shown: a big dot each in its colour (named in the legend and the hover label)
  st.who.forEach((w, j) => {
    if (w.v == null) return;
    traces.push({ type: "scatter", mode: "markers", x: [w.v], y: [0], marker: { color: colourOf(j), size: 15, line: { color: css("--card"), width: 2 } },
      customdata: [`${esc(name(w))}: ${hv(w.v)}`], hovertemplate: "%{customdata}<extra></extra>" });
  });
  const notes = [], off = n => `${n} off scale`;
  if (below.length) notes.push({ xref: "paper", yref: "paper", x: 0, y: -0.13, yanchor: "top", xanchor: "left", showarrow: false,
    text: "◀ " + off(below.length), font: { size: 11, color: css("--text-2") } });
  if (above.length) notes.push({ xref: "paper", yref: "paper", x: 1, y: -0.13, yanchor: "top", xanchor: "right", showarrow: false,
    text: off(above.length) + " ▶", font: { size: 11, color: css("--text-2") } });
  Plotly.react(id, traces, layout({
    margin: { l: 12, r: 12, t: 8, b: below.length || above.length ? 66 : 40 },
    xaxis: valueAxis({ tickformat: o.tickformat, range: [x0, x1] }),
    yaxis: { visible: false, range: [-1.5, 1.6], fixedrange: true },
    shapes, annotations: notes, showlegend: false, hovermode: "closest",
  }), PLOT_OPTIONS);
}

/* DOWNLOAD: the figures behind the page, as a CSV file (the "Download data" button in the toolbar).
   One row per measure and month (or year): each practice shown, then the comparison group's
   median, quartiles and how many practices it has, as the page works them out for the current
   choices (comparison group, filters, practices). Figures are unrounded; percentages are 0-100.
   o: topic (for the file name), period ("Month" or "Year"), periods [{ label, k }],
      measures [{ label, pct, stats(k) }] (stats(k): the page's own group figures for period k),
      names (a column heading per practice shown), compared (e.g. "BNSSG ICB, women aged 25–44"),
      codes (the practices' codes) and cmp (the comparison's short name), for the file name. */
function figuresCSV(o) {
  const num = (v, pct) => v == null || !isFinite(v) ? "" : String(+(pct ? v * 100 : v).toPrecision(10));
  const rows = [["Measure", o.period, ...o.names, "Compared with", "Comparison median", "Comparison lower quartile",
                 "Comparison upper quartile", "Practices in comparison"]];
  o.measures.forEach(M => o.periods.forEach(p => {
    const st = M.stats(p.k);
    rows.push([M.label + (M.pct ? " (%)" : ""), p.label, ...st.who.map(w => num(w.v, M.pct)), o.compared,
               num(st.med, M.pct), num(st.p25, M.pct), num(st.p75, M.pct), st.n]);
  }));
  return rows;
}
const csvCell = v => /[",\n\r]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v);
const csvText = rows => rows.map(r => r.map(csvCell).join(",")).join("\r\n") + "\r\n";
const fileWord = s => String(s).replace(/[^A-Za-z0-9]+/g, "_").replace(/^_|_$/g, "");
function saveFile(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = document.createElement("a");
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
// The button, at the end of the toolbar. make() gives figuresCSV's options for the current choices.
function addDownload(make) {
  const bar = document.querySelector(".toolbar");
  if (!bar) return;
  const box = document.createElement("div");
  box.className = "ctl dl";
  box.innerHTML = `<span class="label" id="dlL">Data</span><button type="button" class="dlbtn" id="dlBtn" aria-describedby="dlL"
    title="Every measure over the whole period, for the practices shown and the comparison chosen">Download CSV</button>`;
  box.querySelector("button").onclick = () => {
    const o = make();
    // the byte-order mark tells Excel the file is UTF-8 (practice names, the "–" in age groups)
    saveFile(`${fileWord(o.topic)}_${o.codes.map(fileWord).join("_")}_vs_${fileWord(o.cmp)}.csv`,
             "﻿" + csvText(figuresCSV(o)), "text/csv;charset=utf-8");
  };
  bar.appendChild(box);
}

/* ================================================================ WEB: the workforce page's data
   For the website only (see common/dashboard_web.js): makes the web data files
   (workforce/data_processing/step4_make_bundle.py --web) into the same bundle the single-file
   page has (workforce_bundle.json), for the practices picked, as if step 4 had been run with
   --practices <the picks>:
   - the comparator groups are the first practice's local authority and ICB, and England;
   - the names (B.meta.labels) are worked out as subjects.py does;
   - the groups' role mix in the web files counts every practice, so the picked practices are
     taken back off, as step 4 leaves them out (tests/test_web_data.py test_group_role_mix
     checks this rule against the bundle). */
const WEB_TOPIC = {
  icbName: (N, i) => N.practices[i][2] ? N.icbs[N.practices[i][2]][1] : "No ICB",

  async build(N, picks, get) {
    const P = N.practices, G = N.grids, M = N.meta, NM = M.months.length, home = picks[0];
    const homeIcb = P[home][2], homeLa = P[home][3];
    const codes = picks.map(i => P[i][0]);
    const [files, england, icbRows, laRows] = await Promise.all([
      Promise.all(codes.map(c => get(`practice/${fileKey(c)}.json`))),
      get("groups/england.json"),
      homeIcb ? get(`groups/icb_${fileKey(homeIcb)}.json`) : null,
      homeLa ? get(`groups/la_${fileKey(homeLa)}.json`) : null,
    ]);
    const labels = this.labels(N, picks, homeIcb, homeLa);

    // A group's role mix with the picked practices taken off: each one comes off in the months
    // it's in the group and would have been counted (big enough list, and data good enough for
    // each staff group's part of the row; with strict, also not estimated or flagged)
    const layout = Object.values(M.mixLayout), width = layout.reduce((a, n) => a + n + 1, 0);
    const minus = (rows, inGroup) => Object.fromEntries(["0", "1"].map(strict => [strict, M.months.map((_, m) => {
      const row = rows && rows[strict][m] ? rows[strict][m].slice() : new Array(width).fill(0);
      picks.forEach((i, k) => {
        const mix = files[k].mix[m], pts = G.pts[m][i];
        if (!mix || !inGroup(k, m) || pts == null || pts < M.minList) return;
        let pos = 0, cat = 0;
        layout.forEach((n, g) => {
          const q = +G.q[m][4 * i + g];
          if (q !== 3 && (strict === "0" || (q <= 1 && !G.flag[m][i]))) {
            for (let c = 0; c < n; c++) row[pos + c] = Math.round((row[pos + c] - mix[cat + c]) * 1000) / 1000;
            row[pos + n] -= pts;
          }
          pos += n + 1; cat += n;
        });
      });
      return row;
    })]));
    const groups = {};
    const add = (name, rows, inGroup) => { const r = minus(rows, inGroup); groups[name + "|0"] = r["0"]; groups[name + "|1"] = r["1"]; };
    // (a practice's local authority is from its address, so the same every month; its ICB can change)
    if (labels.local) add(labels.local, laRows, k => P[picks[k]][3] === homeLa);
    add(labels.icb, icbRows, (k, m) => files[k].icb[m] === homeIcb);
    add("England", england, () => true);

    const elsewhere = picks.filter(i => P[i][2] !== homeIcb).map(i => P[i][1]);
    return {
      meta: { months: M.months, minList: M.minList, homeIcb, flagRules: M.flagRules, built: M.built, labels, dates: M.dates },
      // [code, name, in the ICB (1/0), in the local authority (1/0), IMD 2025, ICB]
      practices: P.map(p => [p[0], p[1], +(!!homeIcb && p[2] === homeIcb), +(!!homeLa && p[3] === homeLa), p[4],
                             p[2] ? shortIcb(N.icbs[p[2]][1]) : ""]),
      subjects: picks.map(i => ({ code: P[i][0], name: P[i][1], i })),
      grids: G,
      mix: { keys: M.mixKeys, layout: M.mixLayout, groups,
             subjects: Object.fromEntries(codes.map((c, k) => [c, files[k].mix])) },
      roles: { meta: M.roles, data: Object.fromEntries(codes.map((c, k) => [c, files[k].roles])) },
      __note: elsewhere.length ? `The comparisons are with ${labels.icb} and ${labels.local || "no local authority"} `
        + `(the first practice's), including for ${andList(elsewhere)}.` : "",
    };
  },

  // The wording, as workforce/data_processing/subjects.py choose() works it out
  labels(N, picks, homeIcb, homeLa) {
    const P = N.practices, n = picks.length, codes = picks.map(i => P[i][0]);
    const same = (a, b) => a.length === b.length && a.every(c => b.includes(c));
    const group = ((N.meta.groupNames || []).find(([cs]) => same(cs, codes)) || [])[1];
    let combined, allOf, practices, practicesOf;
    if (n === 1) combined = allOf = practices = practicesOf = P[picks[0]][1];
    else if (group) {
      combined = n === 2 ? `${group} (both practices)` : `${group} (${n} practices)`;
      allOf = n === 2 ? `Both ${group} practices` : `All ${n} ${group} practices`;
      practices = `${group} practices`; practicesOf = `${group}'s practices`;
    } else {
      combined = allOf = n === 2 ? "Both selected practices" : `All ${n} selected practices`;
      practices = "Selected practices"; practicesOf = "the selected practices";
    }
    const la = homeLa && N.las[homeLa], icb = homeIcb && N.icbs[homeIcb];
    return { local: la ? la[1] : null, localArea: la ? la[2] : null,
             icb: icb ? icb[0] : "ICB", icbFull: icb ? icb[1] : "no ICB",
             practices, practicesOf, combined, allOf };
  },

  // The Practice drop-down: each practice, then side by side, then added up (by position); in
  // the address, a practice's code, "all" (side by side) or "sum"
  views: {
    select: "subjSel",
    toView: (value, B) => { const k = +value, n = B.subjects.length; return k < n ? B.subjects[k].code : k === n ? "all" : "sum"; },
    toValue: (view, B) => {
      const n = B.subjects.length;
      if (n > 1 && view === "all") return n;
      if (n > 1 && view === "sum") return n + 1;
      const k = B.subjects.findIndex(s => s.code === view);
      return k >= 0 ? k : null;
    },
  },
};
// 'NHS Bristol, ... Integrated Care Board' -> 'Bristol, ...' (common/practices.py short_icb)
function shortIcb(name) {
  let s = (name || "").trim();
  if (s.startsWith("NHS ")) s = s.slice(4);
  for (const tail of [" Integrated Care Board", " ICB"]) if (s.endsWith(tail)) s = s.slice(0, -tail.length);
  return s.trim();
}

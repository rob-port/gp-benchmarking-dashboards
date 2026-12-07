/* ================================================================ WEB: the patients page's data
   For the website only (see common/dashboard_web.js): makes the web data files
   (patients/data_processing/step3_make_benchmark_bundle.py --web) into the same bundle the
   single-file page has (patients_benchmark_bundle.json), for the practices picked.
   The ICB comparison is with the first practice's ICB, as on the single-file page. Practices
   picked from other ICBs are compared with it too (with a note), and their own ICB's filter
   figures are loaded so the filters work for them. tests/test_web_data.py checks these files
   against the bundle. */
const WEB_TOPIC = {
  icbName: (N, i) => N.practices[i][2] ? N.icbs[N.practices[i][2]] + " ICB" : "No ICB",

  async build(N, picks, get) {
    const P = N.practices, home = picks[0], icb = P[home][2];
    const members = icb ? P.map((p, i) => p[2] === icb ? i : -1).filter(i => i >= 0) : [];
    // the filters' figures: the home ICB's file, and any other picked practice's ICB's
    const icbs = [...new Set(picks.map(i => P[i][2]).filter(Boolean))];
    const files = Object.fromEntries(await Promise.all(icbs.map(async k => [k, await get(`icb/${fileKey(k)}.json`)])));
    const want = new Set([...members, ...picks].map(String)), data = {};
    for (const f of Object.values(files)) for (const [i, rows] of Object.entries(f.data)) if (want.has(i)) data[i] = rows;
    const elsewhere = picks.filter(i => P[i][2] !== icb).map(i => P[i][1]);
    return {
      cube: icb ? { sexes: N.filters.sexes, ages: N.filters.ages, data } : null,
      practice: { code: P[home][0], name: P[home][1], icbName: icb ? N.icbs[icb] : "No" },
      months: N.months,
      practices: P.map(p => [p[0], p[1]]),
      self: home, choices: picks, icb: members,
      list: N.list, under15: N.under15, over65: N.over65, ageSum: N.ageSum,
      rules: N.rules, dates: N.dates,
      __note: elsewhere.length ? `The ICB comparison is with ${N.icbs[icb] || "no"} ICB (the first practice's), `
        + `including for ${andList(elsewhere)}.` : "",
    };
  },

  // The Practice drop-down: one practice (its number) or "all"; in the address, its code or "all"
  views: {
    select: "practiceSel",
    toView: (value, B) => value === "all" ? "all" : B.practices[+value][0],
    toValue: (view, B) => view === "all" ? "all" : B.practices.findIndex(p => p[0] === view),
  },
};

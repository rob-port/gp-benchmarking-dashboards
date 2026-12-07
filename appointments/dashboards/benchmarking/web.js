/* ================================================================ WEB: the appointments page's data
   For the website only (see common/dashboard_web.js): makes the web data files
   (appointments/data_processing/step3_make_bundle.py --web) into the same bundle the
   single-file page has (benchmark_bundle.json), for the practices picked.
   The ICB comparison is with the first practice's ICB, as on the single-file page. Practices
   picked from other ICBs are compared with it too (with a note), and their own ICB's breakdown
   is loaded so the filters work for them. The filters' combinations are numbered the same in
   every ICB's file (N.dims). tests/test_web_data.py checks these files against the bundle. */
const WEB_TOPIC = {
  icbName: (N, i) => N.practices[i][2] ? N.icbs[N.practices[i][2]] + " ICB" : "No ICB",

  async build(N, picks, get) {
    const P = N.practices, home = picks[0], icb = P[home][2];
    const members = P.map((p, i) => p[2] === icb ? i : -1).filter(i => i >= 0);
    let cube = null;
    if (N.dims) {
      const icbs = [...new Set(picks.map(i => P[i][2]).filter(Boolean))];
      const files = await Promise.all(icbs.map(k => get(`icb/${fileKey(k)}.json`)));
      const want = new Set([...members, ...picks].map(String));
      cube = { dims: N.dims, data: {}, list: {} };
      for (const f of files) for (const i of Object.keys(f.data)) if (want.has(i)) {
        cube.data[i] = f.data[i];
        cube.list[i] = f.list[i];
      }
    }
    const elsewhere = picks.filter(i => P[i][2] !== icb).map(i => P[i][1]);
    return {
      cube,
      practice: { code: P[home][0], name: P[home][1], icbName: N.icbs[icb] || "" },
      months: N.months,
      practices: P.map(p => [p[0], p[1]]),
      self: home, choices: picks, icb: members,
      total: N.total, rate: N.rate, dna: N.dna, same: N.same, f2f: N.f2f,
      rules: N.rules, defs: N.defs, dates: N.dates,
      __note: elsewhere.length ? `The ICB comparison is with ${N.icbs[icb]} ICB (the first practice's), `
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

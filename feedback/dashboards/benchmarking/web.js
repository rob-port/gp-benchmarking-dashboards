/* ================================================================ WEB: the patient feedback page's data
   For the website only (see common/dashboard_web.js): makes the web data files
   (feedback/data_processing/step3_make_bundle.py --web) into the same bundle the single-file
   page has (benchmark_bundle.json), for the practices picked.
   The ICB comparison is with the first practice's ICB, as on the single-file page. The picked
   practices' detail (their answers and collection methods) comes from their ICB's file. */
const WEB_TOPIC = {
  icbName: (N, i) => N.practices[i][2] ? (N.icbs[N.practices[i][2]] || N.practices[i][2]) + " ICB" : "No ICB",

  async build(N, picks, get) {
    const P = N.practices, home = picks[0], icb = P[home][2];
    const members = P.map((p, i) => p[2] === icb ? i : -1).filter(i => i >= 0);
    const icbs = [...new Set(picks.map(i => P[i][2]).filter(Boolean))];
    const files = await Promise.all(icbs.map(k => get(`icb/${fileKey(k)}.json`).catch(() => ({ detail: {} }))));
    const detail = {};
    for (const f of files) for (const i of picks) if (f.detail[i]) detail[i] = f.detail[i];
    const elsewhere = picks.filter(i => P[i][2] !== icb).map(i => P[i][1]);
    return {
      practice: { code: P[home][0], name: P[home][1], icbName: N.icbs[icb] || "" },
      months: N.months,
      practices: P.map(p => [p[0], p[1]]),
      self: home, choices: picks, icb: members,
      resp: N.resp, n: N.n, vgood: N.vgood, pos: N.pos, neg: N.neg, modes: N.modes, digital: N.digital, list: N.list,
      status: N.status,
      pooled: { england: N.pooled.england, icb: N.pooled.icbs[icb] || N.months.map(() => null) },
      detail, labels: N.labels, rules: N.rules, dates: N.dates,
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

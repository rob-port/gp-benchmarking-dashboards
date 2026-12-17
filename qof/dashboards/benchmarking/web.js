/* ================================================================ WEB: the QOF page's data
   For the website only (see common/dashboard_web.js): national.json
   (qof/data_processing/step3_make_bundle.py --web) is already the bundle for the website's
   ICB (common/settings.py SITE_ICB), so this only sets which practices are shown: the first
   practice picked, and the others in its Practice drop-down. tests/test_web_data.py checks it
   makes the same bundle as the single-file page. */
const WEB_TOPIC = {
  icbName: (N, i) => N.practices[i][2] ? N.icbs[N.practices[i][2]] + " ICB" : "No ICB",

  async build(N, picks) {
    const P = N.practices, home = picks[0];
    return {
      practice: { code: P[home][0], name: P[home][1], icbName: N.icbs[P[home][2]] },
      years: N.years,
      practices: P.map(p => [p[0], p[1]]),
      self: home, choices: picks, icb: N.icb,
      areas: N.areas, indicators: N.indicators, registers: N.registers, measures: N.measures,
      rules: N.rules, dates: N.dates,
    };
  },

  // The Practice drop-down: one practice (its number) or "all"; in the address, its code or "all"
  views: {
    select: "practiceSel",
    toView: (value, B) => value === "all" ? "all" : B.practices[+value][0],
    toValue: (view, B) => view === "all" ? "all" : B.practices.findIndex(p => p[0] === view),
  },
};

/* ================================================================ WEB: loading the data and picking practices
   Only in the website's pages (common/dashboard.py render_web_page), not the single-file ones.
   The page's own script (id="app") is the same as in the single-file page: it expects one
   bundle, B. This loads the website's data files for the practices in the address
   (?p=L81015,Y02578), has the topic's web.js make them into a bundle of the same shape, then
   runs the page's script. Picking practices changes the address and loads the page again, so
   every view can be bookmarked or shared, and Back works.

   WEB (from the build): { data: folder of the topic's data files, defaults: practice codes
   when the address has none, max: most practices at once, version: added to the data files'
   addresses so a new build's files are fetched, not a saved copy }.
   Only the practices in the data's "site" list (common/settings.py SITE_ICB) can be picked;
   the others are still in the comparisons.
   The site's links marked data-keep (the other dashboards) get the same practices, and if the
   site counts visitors (SITE_COUNT, site/build.py) each practice looked at is counted.
   WEB_TOPIC (the topic's web.js): { build(national, picks, get) -> bundle,
   icbName(national, code), views: { select, all(B), toView(value, B), toValue(view, B) } }. */
// A code as it's written in the data files' names (common/web_data.py file_key)
function fileKey(s) { return String(s).replace(/[^A-Za-z0-9]+/g, "_").replace(/^_+|_+$/g, ""); }

(() => {
  const params = new URLSearchParams(location.search);
  const status = (text, error) => { const n = $("pkNote"); n.textContent = text; n.classList.toggle("err", !!error); };
  const get = async path => {
    const r = await fetch(WEB.data + path + (WEB.version ? "?v=" + encodeURIComponent(WEB.version) : ""));
    if (!r.ok) throw new Error(`couldn't load ${path} (${r.status})`);
    return r.json();
  };

  // The address for some practices (and which of them to show: "all", or one code)
  function address(codes, view) {
    const u = new URL(location.href);
    u.searchParams.set("p", codes.join(","));
    if (view) u.searchParams.set("view", view); else u.searchParams.delete("view");
    u.search = u.searchParams.toString().replace(/%2C/gi, ",");   // ?p=L81015,Y02578, easier to read and share
    return u.toString();
  }
  const go = (codes, view) => location.assign(address(codes, view));

  // The practices asked for: in the address, or else the defaults. Codes that aren't in the data,
  // or can't be picked on the site, are dropped (with a note).
  function picked(N, idx) {
    const asked = (params.get("p") || "").split(/[\s,]+/).map(c => c.trim().toUpperCase()).filter(Boolean);
    const known = list => [...new Set(list)].filter(c => idx.has(c)).slice(0, WEB.max);
    let ok = known(asked);
    if (!ok.length) ok = known(WEB.defaults);   // none of them found: open on the defaults (with a note)
    const unknown = asked.filter(c => !idx.has(c));
    return { picks: ok.map(c => idx.get(c)), unknown };
  }

  /* The picker: one chip per practice (its colour on the charts, name, code, remove button), and
     a search box to add one, by name or code. */
  function picker(N, picks, site) {
    const P = N.practices;
    const codes = picks.map(i => P[i][0]);
    $("pkChips").innerHTML = picks.map((i, k) => `<li class="pk-chip"><i style="background:${colourOf(k)}"></i>`
      + `<span>${esc(P[i][1])} <span class="code">${esc(P[i][0])}</span></span>`
      + (picks.length > 1 ? `<button type="button" class="pk-x" data-k="${k}" aria-label="Remove ${esc(P[i][1])}">×</button>` : "")
      + `</li>`).join("");
    $("pkChips").querySelectorAll(".pk-x").forEach(b => b.onclick = () => {
      const left = codes.filter((_, k) => k !== +b.dataset.k);
      go(left, left.length > 1 ? "all" : null);
    });

    const input = $("pkInput"), list = $("pkList"), full = picks.length >= WEB.max;
    input.disabled = full;
    input.placeholder = full ? `Up to ${WEB.max} practices: remove one to add another` : "Add a practice: name or code";
    // Searchable text for each practice, made once
    const hay = P.map(p => (p[0] + " " + p[1]).toLowerCase());
    let hits = [], active = -1;
    function find(q) {
      const words = q.toLowerCase().split(/\s+/).filter(Boolean);
      if (!words.length) return [];
      const out = [];
      for (const i of site) {
        if (out.length >= 200) break;
        if (!picks.includes(i) && words.every(w => hay[i].includes(w))) out.push(i);
      }
      // exact code first, then codes and names that start with what was typed
      const q0 = words[0], score = i => P[i][0].toLowerCase() === q0 ? 0 : P[i][0].toLowerCase().startsWith(q0) ? 1
        : P[i][1].toLowerCase().startsWith(q0) ? 2 : 3;
      return out.sort((a, b) => score(a) - score(b) || P[a][1].localeCompare(P[b][1])).slice(0, 12);
    }
    function show() {
      list.hidden = !hits.length;
      input.setAttribute("aria-expanded", String(hits.length > 0));
      list.innerHTML = hits.map((i, k) => `<li role="option" id="pk_${k}" data-i="${i}" aria-selected="${k === active}">`
        + `<b>${esc(P[i][1])}</b> <span class="code">${esc(P[i][0])}</span>`
        + `<span class="pk-icb">${esc(WEB_TOPIC.icbName(N, i))}</span></li>`).join("");
      if (active >= 0) input.setAttribute("aria-activedescendant", "pk_" + active); else input.removeAttribute("aria-activedescendant");
      list.querySelectorAll("li").forEach(li => li.onmousedown = e => { e.preventDefault(); add(+li.dataset.i); });
    }
    const add = i => go([...codes, P[i][0]], "all");
    input.oninput = () => { hits = find(input.value); active = hits.length ? 0 : -1; show(); };
    input.onkeydown = e => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (!hits.length) return;
        e.preventDefault();
        active = (active + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length;
        show();
      } else if (e.key === "Enter" && active >= 0) { e.preventDefault(); add(hits[active]); }
      else if (e.key === "Escape") { hits = []; show(); }
    };
    input.onblur = () => { hits = []; show(); };
  }

  // Run the page's own script, with the bundle made from the web files
  function runApp(B) {
    window.__BUNDLE__ = B;
    const s = document.createElement("script");
    s.textContent = $("app").textContent;
    document.body.appendChild(s);
  }

  // Open on the view in the address, and keep the address up to date when it's changed on the page
  function views(B) {
    const v = WEB_TOPIC.views, sel = $(v.select), want = params.get("view");
    if (want) {
      const value = v.toValue(want, B);
      if (value != null && [...sel.options].some(o => o.value === String(value))) {
        sel.value = String(value);
        sel.dispatchEvent(new Event("change"));
      }
    }
    sel.addEventListener("change", () => history.replaceState(null, "", address(B.__codes, v.toView(sel.value, B))));
  }

  async function start() {
    status("Loading…");
    try {
      const N = await get("national.json");
      // only the practices the site lets you pick (all of them in data made before "site" was added)
      const site = N.site || N.practices.map((_, i) => i);
      const idx = new Map(site.map(i => [N.practices[i][0], i]));
      const { picks, unknown } = picked(N, idx);
      if (!picks.length) throw new Error("none of the practices asked for are in the data: " + unknown.join(", "));
      picker(N, picks, site);
      const codes = picks.map(i => N.practices[i][0]);
      document.querySelectorAll("a[data-keep]").forEach(a => {
        a.href = a.getAttribute("href").split("?")[0] + "?p=" + codes.join(",");
      });
      // counted as events: the page and practice code (never anything about the visitor)
      if (window.SITE_COUNT) codes.forEach(c => SITE_COUNT(`${location.pathname.split("/").pop() || "index"}/${c}`, c, true));
      const B = await WEB_TOPIC.build(N, picks, get);
      B.__codes = codes;
      const notes = [];
      if (unknown.length) notes.push(`Not found among the practices you can pick: ${unknown.join(", ")}.`);
      if (B.__note) notes.push(B.__note);
      status(notes.join(" "));
      runApp(B);
      views(B);
    } catch (e) {
      console.error(e);
      status("Sorry, the data didn't load: " + e.message + ". Try reloading the page.", true);
    }
  }
  start();
})();

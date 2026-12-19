"""
Build the website: a home page and the benchmarking pages, with practices picked on the page
Author: Rob Porteous
reads:  data/<topic>/web/   (the bundle steps with --web, or run_all.py --web)
        <topic>/dashboards/benchmarking/template.html and web.js
        common/settings.py  (SITE_TITLE, GOATCOUNTER, PRACTICES, SITE_ICB)
output: site_out/ (a folder of static files for any web host)

    python site/build.py
    python -m http.server --directory site_out 8000     # then open http://localhost:8000/

Description:
1. Each dashboard page is the same template as the single-file page, but loads its data from
   site_out/data/<topic>/ for whichever practices are in its address (?p=L81015,Y02578), which
   must be in settings.SITE_ICB (the others are only in the comparisons),
   opening on common/settings.py PRACTICES when there are none (see common/dashboard.py
   render_web_page and common/dashboard_web.js). Each gets links to the other dashboards (with
   the same practices), and a footer with its sources, the licence and a link to the privacy note.
2. The home page (index.html) says what each dashboard shows and how up to date it is, and
   finds a practice to open them on (from data/practices.json, a small list made here).
3. The privacy note (privacy.html) says what's counted, if anything (settings.GOATCOUNTER).
4. The Data page (data.html) has each topic's figures to download: a zip of a CSV and a README
   in downloads/ (made by site/downloads.py from the same data files).
The data files are hard-linked from data/<topic>/web/ rather than copied, so the build is
quick and takes no extra space; the chart library is one shared file.
"""

from __future__ import annotations

import html
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from common import settings
from common.dashboard import PAGE_HEAD, PLOTLY_FILE, SHARED, WEB_CSS, inline_plotly, render_web_page
from common.web_data import web_dir

sys.path.insert(0, str(Path(__file__).resolve().parent))
import downloads   # site/downloads.py: the Data page's files

OUT = PROJECT_ROOT / "site_out"
OGL = "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
NHS = "https://digital.nhs.uk/data-and-information/publications/statistical/"
SOURCES = {
    "patients": [("NHS England, Patients Registered at a GP Practice", NHS + "patients-registered-at-a-gp-practice")],
    "appointments": [("NHS England, Appointments in General Practice", NHS + "appointments-in-general-practice"),
                     ("NHS England, Patients Registered at a GP Practice", NHS + "patients-registered-at-a-gp-practice")],
    "workforce": [("NHS England, General Practice Workforce", NHS + "general-and-personal-medical-services"),
                  ("NHS England Organisation Data Service", "https://www.odsdatasearchandexport.nhs.uk/"),
                  ("OHID Fingertips (IMD 2025)", "https://fingertips.phe.org.uk/"),
                  ("postcodes.io (ONS Postcode Directory)", "https://postcodes.io/")],
    "qof": [("NHS England, Quality and Outcomes Framework",
             NHS + "quality-and-outcomes-framework-achievement-prevalence-and-exceptions-data")],
    "telephony": [("NHS England, Cloud Based Telephony Data in General Practice",
                   NHS + "cloud-based-telephony-data-in-general-practice"),
                  ("NHS England, Patients Registered at a GP Practice", NHS + "patients-registered-at-a-gp-practice")],
    "feedback": [("NHS England, Friends and Family Test data", "https://www.england.nhs.uk/fft/friends-and-family-test-data/")],
}
# Postcodes (workforce's local authority groups): the ONS Postcode Directory's own attribution
EXTRA_CREDITS = {"workforce": "Contains OS data © Crown copyright and database right. Contains Royal Mail data "
                              "© Royal Mail copyright and database right. Source: Office for National Statistics."}
# page file -> (topic, title, what it shows)
PAGES = {
    "patients.html": ("patients", "Patient List Benchmarking", "Patients",
                      "List size and how it has changed, and the share of patients aged under 15 and 65 and over, "
                      "with filters by sex and age group."),
    "appointments.html": ("appointments", "Appointments Benchmarking", "Appointments",
                          "Number of appointments, appointments per 1,000 patients, did-not-attend rate, same-day booking and face-to-face "
                          "share, with filters by mode, wait, staff type and slot category."),
    "workforce.html": ("workforce", "Workforce Benchmarking", "Workforce",
                       "GP, nurse, direct patient care and admin staff per 10,000 patients, patients per GP, "
                       "and the mix of roles, compared with the local authority, ICB and England."),
    "qof.html": ("qof", "QOF Benchmarking", "QOF",
                 "Quality and Outcomes Framework points by clinical area, disease prevalence, and each indicator's "
                 "achievement and personalised care adjustments, year by year."),
    "telephony.html": ("telephony", "Telephony Benchmarking", "Telephony",
                       "Calls into the practice: calls per 1,000 patients, the shares answered, answered within 2 minutes, "
                       "missed and ended in the phone menu, when calls come in, and how long callers waited."),
    "feedback.html": ("feedback", "Patient Feedback Benchmarking", "Patient feedback",
                      "Friends and Family Test results: responses per 1,000 patients, the shares positive, negative and "
                      "very good, what patients said, and how responses were collected, by month or over 3 or 12 months."),
}
e = html.escape


def link_tree(src: Path, dst: Path) -> None:
    """dst as a copy of src made of hard links (a real copy if links aren't possible)."""
    def link(s, d):
        try:
            os.link(s, d)
        except OSError:
            shutil.copy2(s, d)
    shutil.copytree(src, dst, copy_function=link)


# SECTION 1: The parts every page has

def counting() -> str:
    """Visitor counting (GoatCounter), if settings.GOATCOUNTER is set: no cookies, and only the page
    (and, on the dashboards, the practice codes looked at) is counted. SITE_COUNT(path, title, event)
    counts one thing; the page itself is counted once it has loaded."""
    code = settings.GOATCOUNTER
    if not code:
        return ""
    return f"""<script>
window.SITE_COUNT = (path, title, event) => {{
  const go = () => window.goatcounter && window.goatcounter.count && window.goatcounter.count({{ path, title, event }});
  document.readyState === "complete" ? go() : addEventListener("load", go);
}};
SITE_COUNT(location.pathname, document.title, false);
</script>
<script data-goatcounter="https://{e(code)}.goatcounter.com/count" data-goatcounter-settings='{{"no_onload": true}}'
        async src="https://gc.zgo.at/count.js"></script>
"""


def head() -> str:
    return '<link rel="icon" href="data:,">\n' + counting()


def nav(current: str | None) -> str:
    here = ' aria-current="page"'
    links = "".join(f'<a href="{page}" data-keep{here if page == current else ""}>{e(short)}</a>'
                    for page, (_, _, short, _) in PAGES.items())
    links += f'<a href="data.html"{here if current == "data.html" else ""}>Data</a>'
    return f'<nav class="sitenav" aria-label="Site"><a class="home" href="./">{e(settings.SITE_TITLE)}</a>{links}</nav>'


def footer(topics: list[str]) -> str:
    sources = list(dict.fromkeys(s for t in topics for s in SOURCES[t]))
    extra = " ".join(EXTRA_CREDITS[t] for t in topics if t in EXTRA_CREDITS)
    links = "; ".join(f'<a href="{u}" rel="noopener">{e(n)}</a>' for n, u in sources)
    return (f'<footer class="sitefoot">'
            f'<p>Sources: {links}. '
            f'Contains public sector information licensed under the <a href="{OGL}" rel="noopener">Open Government Licence v3.0</a>. '
            f'{e(extra)}</p>'
            f'<p>Figures are as NHS England publishes them; this site is not an official NHS publication. '
            f'<a href="data.html">Download the data</a> · <a href="privacy.html">Privacy</a> · <a href="./">All dashboards</a></p></footer>')


def credit(topic: str) -> str:
    """The sources and licence as plain text, for a download's README."""
    names = "; ".join(f"{n} ({u})" for n, u in SOURCES[topic])
    return (f"Sources: {names}.\nContains public sector information licensed under the Open Government Licence v3.0 "
            f"({OGL}).\n{EXTRA_CREDITS.get(topic, '')}\nFigures are as NHS England publishes them, worked out as on the "
            f"{settings.SITE_TITLE} dashboards; this is not an official NHS publication.").replace("\n\n", "\n")


def plain_page(title: str, body: str, style: str = "", script: str = "") -> str:
    """A site page that isn't a dashboard (home, privacy), in the dashboards' style."""
    css = SHARED["/*__SHARED_CSS__*/"].read_text(encoding="utf-8") + "\n" + WEB_CSS.read_text(encoding="utf-8")
    return (PAGE_HEAD + head() + f"<title>{e(title)}</title>\n<style>\n{css}\n{style}\n</style>\n"
            + body + (f"\n<script>\n{script}\n</script>\n" if script else ""))


# SECTION 2: The home page and the privacy note

def coverage(topic: str) -> dict:
    """What a topic's data covers: first and last month (or QOF year), and when NHS England published it."""
    n = json.loads((web_dir(topic) / "national.json").read_text(encoding="utf-8"))
    meta = n.get("meta", n)
    periods = meta.get("months") or meta["years"]
    return {"from": periods[0], "to": periods[-1], "published": (meta.get("dates") or {}).get("published")}


def month_name(m: str) -> str:
    """'2026-10-01' -> 'Oct 2026'; a QOF year ('2025-26') stays as it is."""
    try:
        return datetime.strptime(m[:7], "%Y-%m").strftime("%b %Y")
    except ValueError:
        return m


HOME_STYLE = """
.hero { background: var(--blue); color: #fff; border-radius: 8px; padding: 22px 22px 20px; }
.hero h1 { color: #fff; }
.hero p { margin: 6px 0 0; max-width: 75ch; color: rgba(255,255,255,.9); font-size: 15px; }
.find { padding: 14px 16px; }
.find p { margin: 4px 0 10px; color: var(--text-2); }
.dashes { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.dash { display: flex; flex-direction: column; gap: 6px; padding: 16px; text-decoration: none; color: inherit; }
.dash:hover, .dash:focus-visible { border-color: var(--blue); box-shadow: inset 0 0 0 1px var(--blue); outline: none; }
.dash h2 { color: var(--blue); }
.dash p { margin: 0; color: var(--text-2); }
.dash .when { font-size: 12px; margin-top: auto; padding-top: 6px; }
.dash .go { font-weight: 600; color: var(--blue); }
@media (max-width: 860px) { .dashes { grid-template-columns: minmax(0, 1fr); } }
"""

# The home page's practice search: picks one practice and points the dashboards at it
HOME_SCRIPT = """
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let P = [], hits = [], active = -1;
const input = $("pkInput"), list = $("pkList");
function choose(i) {
  const [code, name] = P[i];
  document.querySelectorAll("a[data-keep]").forEach(a => a.href = a.getAttribute("href").split("?")[0] + "?p=" + code);
  $("chosen").innerHTML = `Opening the dashboards on <b>${esc(name)}</b> <span class="code">${esc(code)}</span>. You can add more practices on each one.`;
  input.value = ""; hits = []; show();
}
function show() {
  list.hidden = !hits.length;
  input.setAttribute("aria-expanded", String(hits.length > 0));
  list.innerHTML = hits.map((i, k) => `<li role="option" id="pk_${k}" aria-selected="${k === active}" data-i="${i}">`
    + `<b>${esc(P[i][1])}</b> <span class="code">${esc(P[i][0])}</span><span class="pk-icb">${esc(P[i][2] ? P[i][2] + " ICB" : "")}</span></li>`).join("");
  if (active >= 0) input.setAttribute("aria-activedescendant", "pk_" + active); else input.removeAttribute("aria-activedescendant");
  list.querySelectorAll("li").forEach(li => li.onmousedown = ev => { ev.preventDefault(); choose(+li.dataset.i); });
}
input.oninput = () => {
  const words = input.value.toLowerCase().split(/\\s+/).filter(Boolean);
  hits = words.length ? P.map((p, i) => i).filter(i => words.every(w => (P[i][0] + " " + P[i][1]).toLowerCase().includes(w))) : [];
  const q = words[0] || "", score = i => P[i][0].toLowerCase() === q ? 0 : P[i][0].toLowerCase().startsWith(q) ? 1
    : P[i][1].toLowerCase().startsWith(q) ? 2 : 3;
  hits = hits.sort((a, b) => score(a) - score(b) || P[a][1].localeCompare(P[b][1])).slice(0, 12);
  active = hits.length ? 0 : -1; show();
};
input.onkeydown = ev => {
  if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && hits.length) {
    ev.preventDefault(); active = (active + (ev.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length; show();
  } else if (ev.key === "Enter" && active >= 0) { ev.preventDefault(); choose(hits[active]); }
  else if (ev.key === "Escape") { hits = []; show(); }
};
input.onblur = () => { hits = []; show(); };
fetch("data/practices.json?v=" + encodeURIComponent(VERSION)).then(r => r.json()).then(d => { P = d; input.disabled = false; })
  .catch(() => { $("chosen").textContent = "The practice list didn't load; the dashboards still work."; });
"""


def icb_name() -> str:
    """The ICB whose practices can be picked (settings.SITE_ICB), e.g. 'BNSSG ICB'."""
    n = json.loads((web_dir("appointments") / "national.json").read_text(encoding="utf-8"))
    return settings.ICB_SHORT_NAMES.get(settings.SITE_ICB, n["icbs"].get(settings.SITE_ICB, settings.SITE_ICB)) + " ICB"


def home_page(version: str) -> str:
    cards = []
    for page, (topic, _, short, about) in PAGES.items():
        c = coverage(topic)
        when = f"{month_name(c['from'])} to {month_name(c['to'])}" + (
            f" · published {datetime.strptime(c['published'], '%Y-%m-%d').strftime('%-d %b %Y')}" if c["published"] else "")
        cards.append(f'<a class="card dash" href="{page}" data-keep><h2>{e(short)}</h2><p>{e(about)}</p>'
                     f'<span class="when">{e(when)}</span><span class="go">Open {e(short if short.isupper() else short.lower())} →</span></a>')
    body = f"""<div class="wrap">
  {nav(None)}
  <header class="hero">
    <h1>{e(settings.SITE_TITLE)}</h1>
    <p>Compare any GP practice in {e(icb_name())} with the practices around it and with England as a whole,
       month by month, from NHS England's published statistics. Pick up to four practices on each dashboard.</p>
  </header>
  <section class="panel find" aria-labelledby="findH">
    <h2 id="findH">Find a practice</h2>
    <p id="chosen">Search for a practice in {e(icb_name())} by name or ODS code, or open a dashboard below to start with an example.</p>
    <div class="pk-search">
      <input id="pkInput" type="search" role="combobox" aria-labelledby="findH" aria-autocomplete="list" aria-expanded="false"
             aria-controls="pkList" autocomplete="off" spellcheck="false" placeholder="Practice name or code" disabled>
      <ul id="pkList" role="listbox" aria-label="Matching practices" hidden></ul>
    </div>
  </section>
  <section class="dashes" aria-label="Dashboards">{"".join(cards)}</section>
</div>
{footer(list(SOURCES))}"""
    return plain_page(settings.SITE_TITLE, body, HOME_STYLE, f"const VERSION = {json.dumps(version)};\n" + HOME_SCRIPT)


def privacy_page() -> str:
    if settings.GOATCOUNTER:
        counted = ("""<p>This site counts visits with <a href="https://www.goatcounter.com/">GoatCounter</a>, which doesn't
  use cookies. It counts which pages are opened and which practice codes are looked at on the dashboards, with
  the kind of browser and screen, the country, and the website you came from, so we can see how the site is
  used. It doesn't keep anything that identifies you. See
  <a href="https://www.goatcounter.com/help/privacy">GoatCounter's privacy policy</a>.</p>""")
    else:
        counted = "<p>This site doesn't count visitors.</p>"
    body = f"""<div class="wrap">
  {nav(None)}
  <section class="panel" style="padding:18px 20px;max-width:80ch">
    <h1>Privacy</h1>
    <p>This site doesn't use cookies and doesn't ask for any personal information.</p>
    {counted}
    <p>The practices you pick are kept in the page's address, so that you can bookmark or share a view;
      they're not stored anywhere else. The figures are NHS England's published statistics about GP practices,
      not about patients.</p>
  </section>
</div>
{footer(list(SOURCES))}"""
    return plain_page("Privacy · " + settings.SITE_TITLE, body, ".panel h1 { color: var(--text); } .panel p { max-width: 75ch; }")


DATA_STYLE = """
.lead { padding: 18px 20px; }
.lead p { margin: 6px 0 0; max-width: 85ch; color: var(--text-2); }
.files { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; }
.file { display: flex; flex-direction: column; gap: 6px; padding: 16px; }
.file h2 { color: var(--blue); }
.file p { margin: 0; color: var(--text-2); }
.file .when { font-size: 12px; margin-top: auto; padding-top: 6px; }
.file a.get { align-self: flex-start; font-weight: 600; color: #fff; background: var(--blue); border-radius: 6px;
  padding: 6px 12px; text-decoration: none; }
.file a.get:focus-visible { outline: 2px solid var(--blue); outline-offset: 2px; }
@media (max-width: 860px) { .files { grid-template-columns: minmax(0, 1fr); } }
"""


def data_page(files: dict) -> str:
    """The Data page: a card per topic with its download (files: topic -> downloads.write_zip's answer)."""
    cards = []
    for page, (topic, _, short, _) in PAGES.items():
        f, c = files[topic], coverage(topic)
        when = f"{month_name(c['from'])} to {month_name(c['to'])} · {f['rows']:,} rows · {f['bytes'] / 1e6:,.1f} MB zipped"
        cards.append(f'<section class="card file" aria-labelledby="h_{topic}"><h2 id="h_{topic}">{e(short)}</h2>'
                     f'<p>{e(f["about"])}</p><span class="when">{e(when)}</span>'
                     f'<a class="get" href="downloads/{topic}.zip" download>Download {e(short if short.isupper() else short.lower())} data (CSV, zipped)</a>'
                     f'<a href="{page}">Open the {e(short if short.isupper() else short.lower())} dashboard</a></section>')
    body = f"""<div class="wrap">
  {nav("data.html")}
  <section class="panel lead">
    <h1>Download the data</h1>
  </section>
  <div class="files">{"".join(cards)}</div>
</div>
{footer(list(SOURCES))}"""
    return plain_page("Data · " + settings.SITE_TITLE, body, DATA_STYLE)


def practice_list() -> list:
    """The practices the site lets you pick (settings.SITE_ICB) in any of the topics, for the
    home page's search: [code, name, ICB], from the topic with the most recent figures for it
    (workforce, then telephony, then feedback, then appointments, then patients)."""
    out = {}
    for topic in ["patients", "appointments", "feedback", "telephony", "workforce"]:
        n = json.loads((web_dir(topic) / "national.json").read_text(encoding="utf-8"))
        icbs = {k: (v[0] if isinstance(v, list) else v) for k, v in n["icbs"].items()}
        for i in n.get("site", range(len(n["practices"]))):
            p = n["practices"][i]
            out[p[0]] = [p[0], p[1], icbs.get(p[2], "") if p[2] else ""]
    return sorted(out.values())


# SECTION 3: Building the site

def main():
    missing = [t for t, *_ in PAGES.values() if not (web_dir(t) / "national.json").exists()]
    if missing:
        raise SystemExit(f"No web data for {', '.join(missing)}. Run: python run_all.py --web --force")
    if not PLOTLY_FILE.exists():
        inline_plotly('<script src="https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"></script>')
    version = datetime.now().strftime("%Y%m%d%H%M")
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "vendor").mkdir(parents=True)
    shutil.copy2(PLOTLY_FILE, OUT / "vendor" / PLOTLY_FILE.name)
    for page, (topic, title, _, _) in PAGES.items():
        folder = PROJECT_ROOT / topic / "dashboards" / "benchmarking"
        page_html = render_web_page(folder / "template.html", folder / "web.js", title, f"data/{topic}/",
                                    settings.PRACTICES, plotly_src=f"vendor/{PLOTLY_FILE.name}",
                                    head=head(), nav=nav(page), footer=footer([topic]), version=version)
        (OUT / page).write_text(page_html, encoding="utf-8")
        link_tree(web_dir(topic), OUT / "data" / topic)
        print(f"Wrote {OUT / page}")
    (OUT / "data" / "practices.json").write_text(json.dumps(practice_list(), separators=(",", ":")), encoding="utf-8")
    files = {}
    for page, (topic, _, short, _) in PAGES.items():
        n = json.loads((web_dir(topic) / "national.json").read_text(encoding="utf-8"))
        files[topic] = downloads.write_zip(topic, f"{settings.SITE_TITLE}: {short} data", n,
                                           OUT / "downloads" / f"{topic}.zip", credit(topic), icb_name())
        print(f"Wrote {OUT / 'downloads' / (topic + '.zip')} ({files[topic]['rows']:,} rows, {files[topic]['bytes'] / 1e6:,.1f} MB)")
    (OUT / "data.html").write_text(data_page(files), encoding="utf-8")
    (OUT / "index.html").write_text(home_page(version), encoding="utf-8")
    (OUT / "privacy.html").write_text(privacy_page(), encoding="utf-8")
    (OUT / ".nojekyll").write_text("")   # GitHub Pages: serve the files as they are
    size = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"The site is in {OUT} ({size / 1e6:,.0f} MB). Visitor counting: "
          + (f"GoatCounter ({settings.GOATCOUNTER})" if settings.GOATCOUNTER else "off (common/settings.py GOATCOUNTER)"))
    print("To look at it: python -m http.server --directory site_out 8000")


if __name__ == "__main__":
    main()

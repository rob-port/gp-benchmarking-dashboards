"""
Building a dashboard page: drops a data bundle into the page design (template.html) and
builds in the chart library, so the result is one HTML file that works offline.
render_web_page() builds the website's version of a page instead: the data is loaded on the
page for whichever practices are picked (see dashboard_web.js).
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import requests

from common.web import published_on

PROJECT_ROOT = Path(__file__).resolve().parent.parent
# The first lines every web page needs
PAGE_HEAD = ('<!doctype html>\n<html lang="en">\n<meta charset="utf-8">\n'
             '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">\n')
# The chart library: where it's downloaded from, and the saved copy that gets built into the page
PLOTLY_URL = "https://cdn.jsdelivr.net/npm/plotly.js-dist-min@2.35.2/plotly.min.js"
PLOTLY_FILE = PROJECT_ROOT / "vendor" / "plotly-2.35.2.min.js"
# The style and code every benchmarking page shares, and where each template wants them
SHARED = {"/*__SHARED_CSS__*/": Path(__file__).with_name("dashboard_shared.css"),
          "/*__SHARED_JS__*/": Path(__file__).with_name("dashboard_shared.js")}


def inline_plotly(html: str) -> str:
    """Put the chart library inside the page, so it works offline and on networks
    that block jsDelivr. Downloaded once to <project root>/vendor/ and reused."""
    if not PLOTLY_FILE.exists():
        print(f"Downloading the chart library to {PLOTLY_FILE} (only needed once)")
        try:
            r = requests.get(PLOTLY_URL, timeout=120)
            r.raise_for_status()
        except requests.RequestException as e:
            raise SystemExit(f"Couldn't download the chart library ({e}). Connect to the internet and try again.")
        PLOTLY_FILE.parent.mkdir(parents=True, exist_ok=True)
        PLOTLY_FILE.write_bytes(r.content)
    tag = f'<script src="{PLOTLY_URL}"></script>'
    if tag not in html:
        raise SystemExit(f"The template doesn't load Plotly from {PLOTLY_URL}, so it can't be built in.")
    js = PLOTLY_FILE.read_text(encoding="utf-8").replace("</script", "<\\/script")
    return html.replace(tag, f"<script>{js}</script>")


def data_dates(record_folder: Path, edition: str) -> dict:
    """For the page header: when NHS England published the newest edition (from the
    download folder's published.json; None if not known) and when the page was made."""
    return {"published": published_on(record_folder, edition), "built": date.today().isoformat()}


def render_page(template: Path, data_json: str, title: str) -> str:
    """The finished page: the shared style and code (dashboard_shared.css and .js, next to this
    file) go where the template says /*__SHARED_CSS__*/ and /*__SHARED_JS__*/, the data (JSON
    text) where it says /*__DATA__*/null ("</" is escaped so it can't end the page's script
    early), the page title where it says __TITLE__, and the chart library is built in."""
    html = template.read_text(encoding="utf-8")
    for mark, f in SHARED.items():
        html = html.replace(mark, f.read_text(encoding="utf-8"))
    html = html.replace("/*__DATA__*/null", data_json.replace("</", "<\\/")).replace("__TITLE__", title)
    return PAGE_HEAD + inline_plotly(html)


# The website's pages: the same template, but the data is loaded from the web data files
# (common/web_data.py) for whichever practices are picked on the page.
WEB_JS = Path(__file__).with_name("dashboard_web.js")
WEB_CSS = Path(__file__).with_name("dashboard_web.css")
PICKER = """
  <section class="picker" id="picker" aria-label="Practices">
    <div class="pk-row">
      <span class="label">Practices</span>
      <ul class="pk-chips" id="pkChips"></ul>
      <div class="pk-search">
        <input id="pkInput" type="search" role="combobox" aria-label="Add a practice" aria-autocomplete="list"
               aria-expanded="false" aria-controls="pkList" autocomplete="off" spellcheck="false">
        <ul id="pkList" role="listbox" aria-label="Matching practices" hidden></ul>
      </div>
    </div>
    <p class="pk-note" id="pkNote" role="status"></p>
  </section>
"""


def render_web_page(template: Path, topic_js: Path, title: str, data_url: str, defaults: list[str],
                    plotly_src: str = PLOTLY_URL, max_practices: int = 4, head: str = "", nav: str = "",
                    footer: str = "", version: str = "") -> str:
    """A website page: the template's own script is kept as it is, but not run straight away
    (it becomes <script type="text/plain" id="app">). dashboard_web.js then loads the data
    files from `data_url` for the practices in the page's address (or `defaults`), the topic's
    `topic_js` makes them into a bundle like the single-file page's, and the template's script
    runs on that. The chart library is loaded from `plotly_src`, not built in. At most
    `max_practices` (there are 4 practice colours in dashboard_shared.css).
    The site's own parts (site/build.py): `head` goes at the top of the page (e.g. visitor
    counting), `nav` at the top of the page's content, `footer` after it; `version` is added to
    the data files' addresses, so a new build's data isn't mixed with a browser's saved copy."""
    html = template.read_text(encoding="utf-8")
    mark = "/*__DATA__*/null"
    at = html.index(mark)
    start = html.rindex("<script>", 0, at)
    html = html[:start] + '<script type="text/plain" id="app">' + html[start + len("<script>"):]
    html = html.replace(mark, "window.__BUNDLE__")
    shared_js = SHARED["/*__SHARED_JS__*/"].read_text(encoding="utf-8")
    html = html.replace("/*__SHARED_JS__*/", "")   # loaded once, below, for the loader and the page's script
    html = html.replace("/*__SHARED_CSS__*/", SHARED["/*__SHARED_CSS__*/"].read_text(encoding="utf-8")
                        + "\n" + WEB_CSS.read_text(encoding="utf-8"))
    html = html.replace("</header>", "</header>\n" + PICKER, 1)
    if nav:
        html = html.replace('<div class="wrap">', '<div class="wrap">\n' + nav, 1)
    html = html.replace("__TITLE__", title)
    tag = f'<script src="{PLOTLY_URL}"></script>'
    if tag not in html:
        raise SystemExit(f"The template doesn't load Plotly from {PLOTLY_URL}.")
    html = html.replace(tag, footer + f'\n<script src="{plotly_src}"></script>')
    config = json.dumps({"data": data_url, "defaults": defaults, "max": max_practices, "version": version})
    loader = "\n".join([shared_js, f"const WEB = {config};", topic_js.read_text(encoding="utf-8"),
                        WEB_JS.read_text(encoding="utf-8")])
    if "</script" in loader:
        raise SystemExit("The web scripts can't contain '</script'.")
    return PAGE_HEAD + head + html + f"\n<script>\n{loader}\n</script>\n"

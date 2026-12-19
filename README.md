# NHS GP practice benchmarking

Benchmarking dashboards built from NHS England's monthly (and, for QOF, yearly) GP statistics for BrisDoc's practices, Charlotte Keel (L81015) and Broadmead (Y02578). They can be built for any practice in England. Each page is a single HTML file that works offline.

## Dashboards

| Page (in `dashboards/`) | Update script | Data used |
|---|---|---|
| `appointments_benchmark.html` | `appointments/dashboards/benchmarking/update.py` | appointments, patients |
| `patients_benchmark.html` | `patients/dashboards/benchmarking/update.py` | patients |
| `workforce_benchmark.html` | `workforce/dashboards/benchmarking/update.py` | workforce |
| `qof_benchmark.html` | `qof/dashboards/benchmarking/update.py` | QOF (see `qof/README.md`) |
| `telephony_benchmark.html` | `telephony/dashboards/benchmarking/update.py` | cloud based telephony, patients (see `telephony/README.md`) |
| `feedback_benchmark.html` | `feedback/dashboards/benchmarking/update.py` | GP Friends and Family Test, patients (see `feedback/README.md`) |

Each update script downloads any new NHS editions. If nothing is new, it stops there, which takes seconds. Otherwise it processes the data and rebuilds its page. `run_all.py` runs all six.

## Layout

```
run_all.py            runs the six benchmark update scripts (--only <dashboard> ... for some)
common/
  settings.py         defaults: practices, how far back each topic goes, local names, stale-data limits, scheduling
  pipeline.py         runs an update: lock, downloads, skip if nothing new, steps, log
  dashboard_shared.*  the colours, style and chart code every benchmark page shares (built into each page)
  ...                 helpers: months, downloading, practice names, building pages
<topic>/              appointments/, patients/, workforce/, qof/, telephony/, feedback/
  data_processing/    step1_download.py, step2_..., run in number order
  dashboards/benchmarking/   update.py, build_dashboard.py, template.html
site/                 build.py: the website; downloads.py: its Data page's files; publish.py: update and
                      publish it; schedule.py: weekly on a Mac
tests/                python -m unittest discover tests (test_metrics_against_raw.py checks the pages' figures
                      against the raw NHS files, once the data is downloaded)
vendor/               Plotly, built into each page
data/  dashboards/  logs/     made by the scripts (not in git)
```

Within each topic, data flows in four stages:

1. Step 1 downloads into `data/<topic>/raw/`.
2. The middle steps tidy it into `processed/`.
3. The last step writes a bundle into `cleaned/`.
4. `build_dashboard.py` puts the bundle into `template.html`.

## Running

```bash
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt     # Windows: .venv\Scripts\python
.venv/bin/python run_all.py
.venv/bin/python patients/dashboards/benchmarking/update.py
```

The options are the same for `run_all.py` and for each update script:

| Option | Meaning |
|---|---|
| `--practices` | ODS codes. The pages open on the first one, and the others are in the Practice drop-down. |
| `--la`, `--group-name` | Workforce only: the local comparator (a local authority name or code), and what to call the practices added together. |
| `--name` | Saves the pages in `dashboards/<name>/` instead of `dashboards/`. |
| `--force` | Rebuilds even if there's no new data. |
| `--web` | Also writes the website's data files into `data/<topic>/web/` (see `common/web_data.py`): every practice's headline figures, for the England comparison, and the filters' and role detail only for the practices in `SITE_ICB`. |

The defaults are in `common/settings.py`.

## Website

The website has the same six benchmark pages, but anyone can pick up to four practices in BNSSG ICB (`SITE_ICB` in `common/settings.py`) on the page. They're still compared with every practice in England. The picks go in the address (e.g. `appointments.html?p=L81015,Y02578&view=all`), so a view can be bookmarked or shared.

```bash
.venv/bin/python run_all.py --web --force    # the data files (data/<topic>/web/)
.venv/bin/python site/build.py               # the site, in site_out/
.venv/bin/python -m http.server --directory site_out 8000
```

Each page is the same `template.html` as the single-file page. `common/dashboard_web.js` loads the data files for the picked practices, and the topic's `web.js` turns them into the same bundle the single-file page has. `tests/test_web_data.py` checks that they match, using Node to run `web.js`. The ICB (and, for workforce, the local authority) comparison is with the first practice's area. On the workforce page, practices picked from another local authority are compared with the first one's, and the page says so.

`site_out/` also has:
- a home page, with a practice search and how up to date each dashboard is;
- a Data page (`data.html`), with each topic's figures to download (see below);
- a privacy note;
- each page's sources, with the Open Government Licence attribution.

### Sharing the data

There are two ways to get the figures:

- **Download CSV**, on every dashboard: on the website and in the single-file pages. It saves every measure over the whole period (for patients, the period chosen), for the practices shown, with the comparison group's median, quartiles and number of practices. The comparison, filters and (for workforce) the GP definition and comparator option are the ones currently chosen. Percentages are 0–100, unrounded. The code is `figuresCSV` and `addDownload` in `common/dashboard_shared.js`, and each template's `downloadOptions`.
- **The Data page**: one zip per topic in `site_out/downloads/`, each holding a CSV and a README (columns, rules for blank figures, sources and licence). `site/downloads.py` makes them from the same `data/<topic>/web/national.json` the dashboards load, so they match the site. Patients, appointments, workforce, telephony and patient feedback cover every practice in England, month by month. QOF covers the practices in `SITE_ICB`, with England's median and quartiles, because the site doesn't keep every practice's QOF figures. Together they add about 30 MB to the site.

The site's name (`SITE_TITLE`) and visitor counting (`GOATCOUNTER`) are set in `common/settings.py`. Counting is off until a GoatCounter code is set. When it's on, it counts the pages opened and the practice codes looked at, without cookies. A dashboard's first visit downloads about 5–10 MB once the host compresses the files.

### Publishing it (GitHub Pages)

The site is updated and published from this computer, not from GitHub: NHS England's website refuses downloads from GitHub's servers. `site/publish.py` does the whole update:

1. runs `run_all.py --web`, which downloads any new editions and remakes the website's data if there are any;
2. stops if nothing has changed since it last published;
3. runs the tests;
4. builds `site_out/`;
5. pushes it to the `gh-pages` branch as a single commit that replaces the last one, so the repository doesn't grow with each update.

If any step fails, including the stale-data check, nothing is published: the site keeps its last good version, and a macOS notification says so. Each run's log is in `logs/publish/`.

```bash
.venv/bin/python site/publish.py              # update and publish now
.venv/bin/python site/publish.py --dry-run    # everything except the push
.venv/bin/python site/schedule.py install     # every Friday at 07:00 (or when the Mac next wakes)
.venv/bin/python site/schedule.py status
```

To set it up:
1. Make the GitHub repository public: Pages for a private repository needs a paid plan, and the site is public anyway.
2. Make `origin` the repository's GitHub address.
3. Run `site/publish.py` once.
4. In **Settings → Pages**, publish from the `gh-pages` branch (root folder).
5. Optional: add a custom domain in **Settings → Pages**.

The first run downloads about 1.2 GB and takes about 30 minutes. When there's new data, the appointments update takes about 15 minutes and the others take a minute or two.

## Scheduling

Run each `update.py` daily or weekly with Task Scheduler or cron, from the project folder, using the project's `.venv` Python.

- **Exit codes:** 0 means updated or already up to date, 1 means a step failed, and 2 means it timed out waiting for another update.
- **Stale data fails:** if the newest edition a download can find is older than `MAX_LAG_MONTHS` in `common/settings.py` allows, the update fails with `STALE DATA` (exit code 1). That usually means NHS England has moved its pages or renamed its files. Likewise, a step stops with an error if a file's columns or the values a measure counts (e.g. `DNA`) have changed, rather than producing wrong figures.
- **Revised files:** the newest editions' pages are checked on every run, and a file NHS England has replaced (e.g. `..._V2.zip`) is downloaded again. Each page's publication date is kept in the raw folder's `published.json` and shown in the page header.
- **Logs:** each run writes a log to `logs/<dashboard>/`.
- **Running several at once:** updates queue on a lock file (`data/.update.lock`), so overlapping schedules are safe.

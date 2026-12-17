"""
Checks the website builder's own parts (site/build.py): visitor counting only when it's set up,
the links between pages, and the sources and licence on every page; and that the publishing
script (site/publish.py) skips when nothing is new and publishes nothing when a step fails.
Needs no data, and never pushes anything.

    python -m unittest tests.test_site
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
spec = importlib.util.spec_from_file_location("site_publish", ROOT / "site" / "publish.py")
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)


class SiteTests(unittest.TestCase):
    def test_counting_only_when_set_up(self):
        with mock.patch.object(build.settings, "GOATCOUNTER", None):
            self.assertEqual(build.counting(), "")
            self.assertIn("doesn't count visitors", build.privacy_page())
        with mock.patch.object(build.settings, "GOATCOUNTER", "example"):
            self.assertIn('data-goatcounter="https://example.goatcounter.com/count"', build.counting())
            self.assertIn("GoatCounter", build.privacy_page())

    def test_links_between_pages(self):
        nav = build.nav("workforce.html")
        for page in build.PAGES:
            self.assertIn(f'href="{page}" data-keep', nav)
        self.assertIn('href="workforce.html" data-keep aria-current="page"', nav)
        self.assertEqual(nav.count("aria-current"), 1)

    def test_sources_and_licence_on_every_page(self):
        for topic in build.SOURCES:
            f = build.footer([topic])
            self.assertIn("Open Government Licence v3.0", f)
            for name, url in build.SOURCES[topic]:
                self.assertIn(url, f)
        self.assertIn("Royal Mail", build.footer(["workforce"]))
        self.assertNotIn("Royal Mail", build.footer(["patients"]))

    def test_web_page_parts(self):
        folder = ROOT / "patients" / "dashboards" / "benchmarking"
        page = build.render_web_page(folder / "template.html", folder / "web.js", "T", "data/patients/", ["A1"],
                                     plotly_src="vendor/p.js", head="<!--HEAD-->", nav="<!--NAV-->",
                                     footer="<!--FOOT-->", version="v1")
        self.assertLess(page.index("<!--HEAD-->"), page.index("<!--NAV-->"))
        self.assertLess(page.index("<!--NAV-->"), page.index('id="picker"'))
        self.assertLess(page.index("<!--FOOT-->"), page.index('src="vendor/p.js"'))
        self.assertIn('"version": "v1"', page)
        self.assertIn('<script type="text/plain" id="app">', page)
        self.assertEqual(page.count("const $ ="), 1)   # the shared script once, for the loader and the page
        self.assertIn("addDownload(downloadOptions)", page)

    def test_every_page_links_to_the_data_page(self):
        self.assertIn('href="data.html"', build.nav("patients.html"))
        self.assertIn('href="data.html" aria-current="page"', build.nav("data.html"))
        self.assertIn('href="data.html"', build.footer(["qof"]))

    def test_data_page(self):
        files = {t: {"rows": 1234, "bytes": 2_500_000, "about": f"About {t}"} for t in build.SOURCES}
        cover = {"from": "2024-01-01", "to": "2026-10-01", "published": None}
        with mock.patch.object(build, "coverage", lambda t: cover):
            page = build.data_page(files)
        for t in build.SOURCES:
            self.assertIn(f'href="downloads/{t}.zip" download', page)
            self.assertIn(f"About {t}", page)
        self.assertIn("1,234 rows · 2.5 MB zipped", page)
        self.assertIn("Open Government Licence v3.0", page)

    def test_every_template_has_the_download_button(self):
        for topic in build.SOURCES:
            html = (ROOT / topic / "dashboards" / "benchmarking" / "template.html").read_text(encoding="utf-8")
            self.assertIn("addDownload(downloadOptions);", html, topic)


class DownloadTests(unittest.TestCase):
    """site/downloads.py on small made-up web data files."""
    D = build.downloads

    def table(self, topic, n):
        header, rows = self.D.TABLES[topic](n)
        return [dict(zip(header, r)) for r in rows]

    def test_patients(self):
        n = {"months": ["2026-09-01", "2026-10-01"], "practices": [["A1", "One", "Q1"], ["A2", "Two", None]],
             "icbs": {"Q1": "Somewhere"}, "rules": {"minList": 1000},
             "list": [[2000, 500], [None, 600]], "under15": [[400, 100], [None, 120]],
             "over65": [[300, 50], [None, 60]], "ageSum": [[80000, 20000], [None, 24000]]}
        rows = self.table("patients", n)
        self.assertEqual(len(rows), 3)                     # A1 has no list in October
        a = rows[0]
        self.assertEqual((a["Practice code"], a["ICB"], a["Month"], a["List size"]), ("A1", "Somewhere", "2026-09", 2000))
        self.assertEqual((a["Aged under 15 (%)"], a["Aged 65 and over (%)"], a["Average age (estimated)"]), (20.0, 15.0, 40.0))
        small = rows[1]                                    # under the minimum list: counts, but no shares
        self.assertEqual((small["ICB code"], small["Patients aged under 15"], small["Aged under 15 (%)"]), ("", 100, ""))

    def test_appointments(self):
        n = {"months": ["2026-10-01"], "practices": [["A1", "One", "Q1"], ["A2", "Two", "Q1"]], "icbs": {"Q1": "Somewhere"},
             "total": [[1500, None]], "rate": [[500.123456, None]], "dna": [[0.0412345678, None]],
             "same": [[None, None]], "f2f": [[0.6, None]]}
        rows = self.table("appointments", n)
        self.assertEqual(len(rows), 1)                     # A2 has no figures at all
        self.assertEqual(rows[0]["Appointments per 1,000 patients"], 500.12)
        self.assertEqual((rows[0]["Did not attend (%)"], rows[0]["Booked same day (%)"], rows[0]["Face-to-face (%)"]),
                         (4.1235, "", 60.0))

    def test_workforce(self):
        g = lambda *v: [list(v)]
        n = {"meta": {"months": ["2026-10-01"], "minList": 1000},
             "practices": [["A1", "One", "Q1", "E1", 20.5], ["A2", "Two", "Q1", None, None]],
             "icbs": {"Q1": ["Short", "NHS Somewhere ICB"]},
             "grids": {"pts": g(10000, 500), "gpq": g(5.0, 1.0), "trn": g(1.0, 0.0), "loc": g(None, 0.0),
                       "nurse": g(3.0, 1.0), "dpc": g(2.0, 0.0), "admin": g(10.0, 1.0),
                       "q": ["0100" + "0003"], "flag": [{"1": "admin under 2 per 10,000"}]}}
        a, b = self.table("workforce", n)
        self.assertEqual(a["ICB"], "Somewhere")
        self.assertEqual(a["Qualified GP FTE per 10,000 patients"], 5.0)
        self.assertEqual(a["Patients per qualified GP FTE"], 2000.0)
        self.assertEqual(a["Clinical FTE per 10,000 patients (all GPs, nurse, DPC)"], 11.0)   # 5 + 1 trainee + 3 + 2
        self.assertEqual((a["GP data"], a["Nurse data"], a["Sense-check flag"]), ("Provided", "Partly estimated", ""))
        self.assertEqual(b["Qualified GP FTE per 10,000 patients"], "")                        # under the minimum list
        self.assertEqual((b["Admin data"], b["Sense-check flag"]), ("No data", "admin under 2 per 10,000"))

    def test_qof(self):
        eng = {"q": [i / 100 for i in range(101)], "n": 6000}
        n = {"years": ["2025-26"], "practices": [["A1", "One", "Q1"], ["A2", "Two", "Q1"]], "icbs": {"Q1": "Somewhere"},
             "areas": {"DM": ["Diabetes mellitus", "CL", "Clinical"]},
             "indicators": {"DM012": {"area": "DM", "desc": "Foot check", "pts": [4], "who": ""}},
             "measures": {"points": {"n": [[[500, 600], None]], "eng": [eng]},
                          "ach:DM012": {"n": [[[90, 100], [45, 50]]], "eng": [eng]},
                          "points:DM": {"n": [[[30, 40], [35, 40]]], "eng": [None]}}}
        rows = self.table("qof", n)
        self.assertEqual([(r["Practice code"], r["Measure"], r["Indicator code"]) for r in rows],
                         [("A1", "QOF points", ""), ("A1", "QOF points", ""), ("A2", "QOF points", ""),
                          ("A1", "Achievement", "DM012"), ("A2", "Achievement", "DM012")])
        self.assertEqual((rows[0]["Area"], rows[1]["Area"], rows[3]["Indicator"]), ("All of QOF", "Diabetes mellitus", "Foot check"))
        self.assertEqual((rows[3]["Value (%)"], rows[3]["England median (%)"], rows[3]["Practices in England"]), (90.0, 50.0, 6000))
        self.assertEqual(rows[1]["England median (%)"], "")                                     # no England figures

    def test_zip(self):
        import zipfile
        n = {"months": ["2026-10-01"], "practices": [["A1", "Café, One", "Q1"]], "icbs": {"Q1": "Somewhere"},
             "total": [[1500]], "rate": [[500.0]], "dna": [[0.04]], "same": [[0.3]], "f2f": [[0.6]],
             "dates": {"published": "2026-11-26"}}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "downloads" / "appointments.zip"
            info = self.D.write_zip("appointments", "T: Appointments data", n, out, build.credit("appointments"), "X ICB")
            with zipfile.ZipFile(out) as z:
                self.assertEqual(sorted(z.namelist()), ["README.txt", "appointments.csv"])
                text = z.read("appointments.csv").decode("utf-8")
                readme = z.read("README.txt").decode("utf-8")
        self.assertTrue(text.startswith("﻿Practice code,"))
        self.assertIn('A1,"Café, One",Q1,Somewhere,2026-10,1500,500.0,4.0,30.0,60.0', text)
        self.assertEqual(info["rows"], 1)
        for words in ["Covers: 2026-10 to 2026-10", "published by NHS England: 2026-11-26", "Open Government Licence v3.0",
                      "Appointments in General Practice", "Face-to-face (%)"]:
            self.assertIn(words, readme)

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_dashboard_csv(self):
        """The Download CSV button's file (common/dashboard_shared.js figuresCSV), run with Node."""
        script = (ROOT / "common" / "dashboard_shared.js").read_text(encoding="utf-8") + """
const st = k => ({ who: [{ v: 0.1234 * k }, { v: null }], med: 0.2, p25: 0.1, p75: 0.3, n: 42 });
process.stdout.write(csvText(figuresCSV({ period: "Month", names: ["One (A1)", 'Two "B" (A2)'], compared: "X ICB, women",
  periods: [{ label: "2026-09", k: 1 }, { label: "2026-10", k: 2 }],
  measures: [{ label: "Share", pct: true, stats: st }, { label: "Count", stats: k => ({ ...st(k), med: null }) }] })));
"""
        out = subprocess.run(["node", "-e", script], capture_output=True, check=True).stdout.decode("utf-8").split("\r\n")
        self.assertEqual(out[0], 'Measure,Month,One (A1),"Two ""B"" (A2)",Compared with,Comparison median,'
                                 "Comparison lower quartile,Comparison upper quartile,Practices in comparison")
        self.assertEqual(out[1], 'Share (%),2026-09,12.34,,"X ICB, women",20,10,30,42')
        self.assertEqual(out[4], 'Count,2026-10,0.2468,,"X ICB, women",,0.1,0.3,42')
        self.assertEqual(len(out), 6)   # heading, 2 measures x 2 months, and the last line's end



class PublishTests(unittest.TestCase):
    """site/publish.py with every command it runs replaced by a stand-in (nothing runs or is pushed)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        self.ran, self.fails = [], set()
        def fake_run(cmd, log, cwd=None):
            self.ran.append(" ".join(cmd[1:3]))                    # e.g. "run_all.py --web"
            return 1 if any(f in " ".join(cmd) for f in self.fails) else 0
        self.patches = [mock.patch.object(publish, "run", fake_run),
                        mock.patch.object(publish, "push", lambda log: (self.ran.append("push"), 1 if "push" in self.fails else 0)[1]),
                        mock.patch.object(publish, "notify", lambda *a: None),
                        mock.patch.object(publish, "fingerprint", lambda: {"data": "new"}),
                        mock.patch.object(publish, "STATE", d / "published.json"),
                        mock.patch.object(publish, "LOG_DIR", d / "logs")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def main(self, *argv):
        with mock.patch.object(sys, "argv", ["publish.py", *argv]), redirect_stdout(StringIO()):
            return publish.main()

    def test_publishes_then_skips_when_nothing_is_new(self):
        self.assertEqual(self.main(), 0)
        self.assertIn("push", self.ran)
        self.assertEqual(json.loads(publish.STATE.read_text())["fingerprint"], {"data": "new"})
        self.ran.clear()
        self.assertEqual(self.main(), 0)
        self.assertEqual(self.ran, ["run_all.py --web"])          # updated the data, nothing else
        self.ran.clear()
        self.assertEqual(self.main("--force"), 0)                 # --force publishes anyway
        self.assertIn("push", self.ran)

    def test_nothing_is_published_when_a_step_fails(self):
        for step in ["run_all.py", "unittest", "site/build.py", "push"]:
            self.ran.clear()
            self.fails = {step}
            self.assertEqual(self.main(), 1, step)
            self.assertFalse(publish.STATE.exists(), step)
            if step != "push":
                self.assertNotIn("push", self.ran, step)

    def test_dry_run_builds_but_doesnt_push(self):
        self.assertEqual(self.main("--dry-run"), 0)
        self.assertIn("site/build.py", self.ran)
        self.assertNotIn("push", self.ran)
        self.assertFalse(publish.STATE.exists())


if __name__ == "__main__":
    unittest.main()

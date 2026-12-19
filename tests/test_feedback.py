"""
Tests for the patient feedback (GP Friends and Family Test) topic.

1. Its own parts, with small made-up files (no data needed): finding the monthly pages and the
   GP data file's link, and reading a month (counting "-" as 0, the statuses, and stopping when
   the answers change or don't add up to the file's totals).
2. The bundle's counts against the raw NHS files (needs the downloads and the bundle): for every
   practice in the latest month, and the percentages NHS England publishes for each practice.
3. The website's data against the bundle, and the page's web.js (run with Node) making the same
   bundle (needs both made from the same data, and Node for the last).

    python -m unittest tests.test_feedback
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common import settings
from common.web_data import file_key, web_dir
from feedback.data_processing import measures


def load(rel: str):
    spec = importlib.util.spec_from_file_location(Path(rel).stem + "_feedback", ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


step1 = load("feedback/data_processing/step1_download.py")
step2 = load("feedback/data_processing/step2_read_files.py")
downloads = load("site/downloads.py")
BUNDLE = ROOT / "data" / "feedback" / "cleaned" / "benchmark_bundle.json"
RAW = ROOT / "data" / "feedback" / "raw"


# SECTION 1: The parts, with made-up files

class DownloadTests(unittest.TestCase):
    def test_index_links(self):
        links = [("https://x/publication/friends-and-family-test-data-october-2026/#heading-2", "FFT GP – October 2026"),
                 ("https://x/publication/friends-and-family-test-data-october-2026/#heading-3", "FFT GP submission checker – October 2026"),
                 ("https://x/publication/friends-and-family-test-data-sept-2025/", "FFT GP - September 2025"),
                 ("https://x/publication/inpatient", "FFT inpatient – October 2026")]
        self.assertEqual(step1.index_links(links), {
            date(2026, 10, 1): "https://x/publication/friends-and-family-test-data-october-2026/",
            date(2025, 9, 1): "https://x/publication/friends-and-family-test-data-sept-2025/"})

    def test_data_link(self):
        page = [("https://x/fft-dental-data-oct-26.xlsm", "FFT dental data – October 2026"),
                ("https://x/friends-and-family-test-gp-submission-checker-october-2026.xlsm", "FFT GP submission checker – October 2026"),
                ("https://x/friends-and-family-test-general-practice-data-sept-2026.xlsm", "FFT GP data – September 2026"),
                ("https://x/fft-gp-overview.pdf", "FFT GP infographic")]
        self.assertEqual(step1.data_link(page), "https://x/friends-and-family-test-general-practice-data-sept-2026.xlsm")
        # older pages: the file name says GP, the link text may not
        self.assertEqual(step1.data_link([("https://x/fft-gp-apr-23.xlsm", "Download")]), "https://x/fft-gp-apr-23.xlsm")

    def test_published(self):
        html = 'Document first published:</dt> <dd><time datetime="2026-12-10">10 December 2026</time></dd>'
        self.assertEqual(step1.published(html), date(2026, 12, 10))


def made_up_file(folder: Path, answers=measures.ANSWERS, totals=(12, 2, 1, 0, 0, 0)) -> Path:
    """A GP FFT file in NHS England's layout, with three practices: figures (with "-" for zero),
    fewer than 5 responses, and no data."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Practices"
    ws.append([])
    ws.append(["Region Code", "ICB Code", "CCG Code", "Practice Code", "Name", "Address", "Postcode", "Practice List Size",
               "Total Responses", "Percentage Positive", "Percentage Negative", "Breakdown of Responses", *[None] * 5,
               "Mode of Collection"])
    ws.append([None] * 11 + list(answers) + ["Handwritten", "Telephone Call", "Tablet/\nKiosk", "SMS/Text Message",
                                             "Smartphone App/Online", "Other"])
    ws.append(["England", None, None, None, None, None, None, 30000, 18])
    ws.append([None] * 6 + ["Selection (excluding supressed data)", 30000, 15, 0.93, 0, *totals])
    ws.append(["Y58", "QUY", "15C", "A00001", "ONE SURGERY", "1 ROAD", "BS1 1AA", 10000, 15, 0.93, 0,
               12, 2, 1, "-", "-", "-", "-", "-", "-", 15, "-", "-"])
    ws.append(["Y58", "QUY", "15C", "A00002", "TWO SURGERY", "2 ROAD", "BS1 1AB", 9000, 3, "*", "*", *["*"] * 12])
    ws.append(["Y58", "QUY", "15C", "A00003", "THREE SURGERY", "3 ROAD", "BS1 1AC", 11000, "no data", *[""] * 14])
    f = folder / "october-2026_gp.xlsx"
    wb.save(f)
    return f


class ReadMonthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)

    def test_statuses_and_dashes(self):
        df, info = step2.read_month(made_up_file(self.tmp), date(2026, 10, 1))
        rows = df.set_index("GP_CODE")
        self.assertEqual(list(rows["STATUS"]), ["s", "*", "n"])
        one = rows.loc["A00001"]
        self.assertEqual([one[k] for k in measures.ANSWER_COLS], [12, 2, 1, 0, 0, 0])
        self.assertEqual([one[k] for k in measures.MODE_COLS], [0, 0, 0, 15, 0, 0])
        self.assertEqual((one["LIST"], one["RESPONSES"], one["ICB_CODE"]), (10000, 15, "QUY"))
        self.assertEqual(rows.loc["A00002", "RESPONSES"], 3)
        self.assertTrue(all(rows.loc["A00002", k] != rows.loc["A00002", k] for k in measures.ANSWER_COLS))   # blank
        self.assertEqual(info["totals"], dict(zip(measures.ANSWER_COLS, [12, 2, 1, 0, 0, 0])))

    def test_stops_on_new_answers(self):
        f = made_up_file(self.tmp, answers=["Very Good", "Good", "Neither", "Poor", "Very Poor", "Don't Know"])
        with self.assertRaises(SystemExit):
            step2.read_month(f, date(2026, 10, 1))


# SECTION 2: The bundle against the raw files

class AgainstRawTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BUNDLE.exists():
            raise unittest.SkipTest("needs the bundle (run feedback/dashboards/benchmarking/update.py)")
        cls.b = json.loads(BUNDLE.read_text(encoding="utf-8"))
        last = date.fromisoformat(cls.b["months"][-1])
        f = step2.files_found(last)
        if not f or f[-1][0] != last:
            raise unittest.SkipTest("the raw files and the bundle are from different data")
        wb = openpyxl.load_workbook(f[-1][1], read_only=True, data_only=True)
        rows = list(wb["Practices"].iter_rows(values_only=True))
        head = next(i for i, r in enumerate(rows) if "Practice Code" in r)
        cls.cols = {h: j for j, h in enumerate(rows[head]) if h}
        cls.raw = {str(r[3]).strip(): r for r in rows[head + 2:] if r[3] and step2.CODE.match(str(r[3]).strip())}

    def test_latest_month_every_practice(self):
        b, m = self.b, len(self.b["months"]) - 1
        C, a0 = self.cols, self.cols["Breakdown of Responses"]
        num = lambda v: 0 if v == "-" else v
        checked = 0
        for i, (code, _) in enumerate(b["practices"]):
            r = self.raw.get(code)
            if r is None:
                self.assertEqual(b["status"][m][i], "-", code)
                continue
            resp = r[C["Total Responses"]]
            if not isinstance(resp, (int, float)):
                self.assertEqual((b["status"][m][i], b["resp"][m][i]), ("n", None), code)
                continue
            self.assertEqual(b["resp"][m][i], resp, code)
            if r[C["Percentage Positive"]] == "*":
                self.assertEqual((b["status"][m][i], b["n"][m][i]), ("*", None), code)
                continue
            ans = [num(v) for v in r[a0:a0 + 6]]
            self.assertEqual(b["status"][m][i], "s", code)
            self.assertEqual([b[k][m][i] for k in ("n", "vgood", "pos", "neg")],
                             [resp, ans[0], ans[0] + ans[1], ans[3] + ans[4]], code)
            self.assertEqual(b["list"][m][i], r[C["Practice List Size"]], code)
            if resp:   # NHS England's own percentages
                self.assertAlmostEqual(b["pos"][m][i] / resp, r[C["Percentage Positive"]], 9, code)
                self.assertAlmostEqual(b["neg"][m][i] / resp, r[C["Percentage Negative"]], 9, code)
            checked += 1
        self.assertGreater(checked, 4000)

    def test_england_answers_add_up_to_the_files(self):
        # step 2 checks each month against the file's "Selection" totals; the bundle keeps them
        for m, row in enumerate(self.b["pooled"]["england"]):
            n = sum(v for v in self.b["n"][m] if v is not None)
            self.assertEqual(sum(row[:len(measures.ANSWERS)]), n, self.b["months"][m])

    def test_own_practices_detail(self):
        for k, d in self.b["detail"].items():
            i = int(k)
            for m, a in enumerate(d["answers"]):
                self.assertEqual(None if a is None else sum(a), self.b["n"][m][i])
                if d["modes"][m] is not None:
                    self.assertEqual(sum(d["modes"][m]), self.b["modes"][m][i])


# SECTION 3: The website's data

class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        n = web_dir("feedback") / "national.json"
        if not (BUNDLE.exists() and n.exists()):
            raise unittest.SkipTest("needs the bundle and the web data (run the update with --web)")
        cls.b = json.loads(BUNDLE.read_text(encoding="utf-8"))
        cls.n = json.loads(n.read_text(encoding="utf-8"))
        if cls.n["months"] != cls.b["months"] or [p[0] for p in cls.n["practices"]] != [p[0] for p in cls.b["practices"]]:
            raise unittest.SkipTest("the bundle and the web files were made from different data; run both again")

    def test_grids_and_site(self):
        for k in ["resp", "n", "vgood", "pos", "neg", "modes", "digital", "list", "status", "labels", "rules"]:
            self.assertEqual(self.n[k], self.b[k], k)
        self.assertEqual(self.n["site"], [i for i, p in enumerate(self.n["practices"]) if p[2] == settings.SITE_ICB])
        files = [f.stem for f in (web_dir("feedback") / "icb").glob("*.json")]
        self.assertEqual(files, [file_key(settings.SITE_ICB)])

    def test_download_matches_nhs_percentages(self):
        head, rows = downloads.feedback(self.n)
        col = {h: j for j, h in enumerate(head)}
        b, m = self.b, len(self.b["months"]) - 1
        mon = b["months"][m][:7]
        for row in rows:
            if row[col["Month"]] != mon or row[col["Positive (%)"]] == "":
                continue
            i = b["practices"].index([row[0], row[1]])
            self.assertAlmostEqual(row[col["Positive (%)"]], b["pos"][m][i] / b["n"][m][i] * 100, 3)
            self.assertGreaterEqual(b["n"][m][i], b["rules"]["minResponses"])

    def test_page_makes_the_same_bundle(self):
        if not shutil.which("node"):
            self.skipTest("needs Node to run the page's web.js")
        codes = [self.b["practices"][i][0] for i in self.b["choices"]]
        out = subprocess.run(["node", str(ROOT / "tests" / "web_bundle.mjs"), "feedback", *codes],
                             capture_output=True, text=True, check=True)
        page = json.loads(out.stdout)
        page.pop("__note", None)
        b = json.loads(json.dumps(self.b))
        for x in (page, b):
            x["dates"].pop("built")
        self.assertEqual(page, b)


if __name__ == "__main__":
    unittest.main()

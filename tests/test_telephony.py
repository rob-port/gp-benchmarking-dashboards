"""
Tests for the telephony topic.

1. Its own parts, with small made-up files (no data needed): finding the files on a monthly
   edition page and the historic page, and reading a month (a monthly edition's two zips, or a
   historic zip with them inside), including leaving out shared accounts and stopping on a
   time band it doesn't know.
2. The bundle's figures against the raw NHS files (needs the downloads and the bundle): for the
   practices in common/settings.py PRACTICES and one other practice in their ICB, the latest
   month's measures are worked out again here, straight from the zips.
3. The website's data against the bundle, and the page's web.js (run with Node) making the same
   bundle (needs both made from the same data, and Node for the last).

    python -m unittest tests.test_telephony
"""

from __future__ import annotations

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common import settings
from common.months import month_slug
from common.web_data import file_key, web_dir
from telephony.data_processing import measures


def load(path: str):
    spec = importlib.util.spec_from_file_location(path.replace("/", "_").removesuffix(".py"), ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


step1 = load("telephony/data_processing/step1_download.py")
step2 = load("telephony/data_processing/step2_read_zips.py")
DATA = ROOT / "data" / "telephony"
BUNDLE = DATA / "cleaned" / "benchmark_bundle.json"


# SECTION 1: made-up files

def day_time_csv(rows: list[tuple]) -> str:
    """rows: (date, practice, indicator, band, value)"""
    lines = ["Date,REGION_CODE,ICB_CODE,SUB_ICB_LOCATION_CODE,PCN_CODE,PRACTICE_CODE,Indicator,Time_Category,Value"]
    lines += [f"{d},Y58,QUY,15C,U1,{p},{k},{b},{v}" for d, p, k, b, v in rows]
    return "\n".join(lines) + "\n"


def durations_csv(rows: list[tuple]) -> str:
    """rows: (date, practice, indicator, bucket, value)"""
    lines = ["Date,REGION_CODE,ICB_CODE,SUB_ICB_LOCATION_CODE,PCN_CODE,PRACTICE_CODE,Indicator,Duration,Value"]
    lines += [f"{d},Y58,QUY,15C,U1,{p},{k},{b},{v}" for d, p, k, b, v in rows]
    return "\n".join(lines) + "\n"


def zip_bytes(files: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return buf.getvalue()


def month_files(bands=measures.BANDS) -> tuple[str, str]:
    """A month (October 2026) for practice A1 and a shared account: A1 has 10 calls in each band
    on Monday 5 October and Saturday 10 October, of which 2 ended in the menu, 6 were answered,
    1 missed and 1 a callback; every metric and bucket appears at least once."""
    dt, du = [], []
    for day in ["2026-10-05", "2026-10-10"]:
        for b in bands:
            for k, v in [("CBT001", 10), ("CBT002", 2), ("CBT003", 6), ("CBT004", 1), ("CBT005", 1), ("CBT006", 1), ("CBT007", 6)]:
                dt.append((day, "A1", k, b, v))
        dt.append((day, "Unassigned", "CBT001", bands[0], 500))
    for k, buckets in measures.BUCKETS.items():
        for b in buckets:
            du.append(("2026-10-05", "A1", k, b, 2))
    du.append(("2026-10-05", "A1", "CBT001", "TOTAL", 180))
    return day_time_csv(dt), durations_csv(du)


class DownloadTests(unittest.TestCase):
    def test_monthly_edition_links(self):
        links = [("https://files.digital.nhs.uk/1/A/Summary.xlsx", "Cloud Based Telephony Publication: Summary - October 2026 xlsx 3 MB"),
                 ("https://files.digital.nhs.uk/1/B/DT.zip", "Cloud Based Telephony By Day and Time - October 2026 zip 18 MB"),
                 ("https://files.digital.nhs.uk/1/C/Dur.zip", "Cloud Based Telephony By Durations - October 2026 zip 14 MB"),
                 ("https://files.digital.nhs.uk/1/D/Ans.zip", "Cloud Based Telephony Calls Answered Metric - October 2026 zip 8 MB"),
                 ("https://files.digital.nhs.uk/1/E/Part.xlsx", "CBT participation and submission by GP Practice - October 2026 xlsx")]
        self.assertEqual(step1.edition_links(links), {"daytime": "https://files.digital.nhs.uk/1/B/DT.zip",
                                                      "durations": "https://files.digital.nhs.uk/1/C/Dur.zip",
                                                      "participation": "https://files.digital.nhs.uk/1/E/Part.xlsx"})

    def test_historic_links_are_made_whole(self):
        got = step1.historic_links([("/binaries/x/v2-cloud-based-telephony---may-2025.zip", "Cloud Based Telephony - May 2025 [zip, size: 18.8 MB]"),
                                    ("/binaries/x/metadata.xlsx", "CBT historic practice-level data metadata [xlsx]")])
        self.assertEqual(got, {date(2025, 5, 1): "https://digital.nhs.uk/binaries/x/v2-cloud-based-telephony---may-2025.zip"})


class ReadMonthTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def monthly(self, dt: str, du: str) -> step2.Month:
        a = self.dir / "october-2026_DT.zip"
        b = self.dir / "october-2026_Dur.zip"
        a.write_bytes(zip_bytes({"Cloud Based Telephony By Day and Time - October 2026_Y58.csv": dt}))
        b.write_bytes(zip_bytes({"Cloud Based Telephony By Durations - October 2026_Y58.csv": du}))
        return step2.Month(date(2026, 10, 1), [a, b])

    def test_a_monthly_edition(self):
        wide, prof, notes = step2.read_month(self.monthly(*month_files()))
        self.assertEqual(list(wide["GP_CODE"]), ["A1"])          # the shared account is left out ...
        self.assertEqual(notes["unassigned"], 1000)              # ... and counted
        r = wide.iloc[0]
        self.assertEqual((r["CBT001"], r["CBT003"], r["CBT004"]), (180, 108, 18))   # 2 days x 9 bands
        self.assertEqual(r["WEEKDAYS"], 1)                        # the Saturday isn't a weekday
        self.assertEqual(r[measures.bucket_col("CBT003", ">300")], 2)
        self.assertEqual(r["ICB_CODE"], "QUY")
        mon = prof[(prof["WEEKDAY"] == 0) & (prof["BAND"] == "08:00-09:59")].iloc[0]
        self.assertEqual((mon["CALLS"], mon["MISSED"]), (10, 1))
        self.assertEqual(sorted(prof["WEEKDAY"].unique()), [0, 5])

    def test_a_historic_zip_holds_both(self):
        dt, du = month_files()
        inner = {"Cloud Based Telephony By Day and Time - May 2025.zip": zip_bytes({"Cloud Based Telephony By Day and Time - May 2025_Y58.csv": dt.replace("2026-10", "2025-05")}),
                 "Cloud Based Telephony By Durations - May 2025.zip": zip_bytes({"Cloud Based Telephony By Durations - May 2025_Y58.csv": du.replace("2026-10", "2025-05")})}
        f = self.dir / "may-2025_v2-cloud-based-telephony---may-2025.zip"
        f.write_bytes(zip_bytes(inner))
        wide, _, _ = step2.read_month(step2.Month(date(2025, 5, 1), [f]))
        self.assertEqual(wide.iloc[0]["CBT001"], 180)

    def test_an_unknown_time_band_stops_it(self):
        dt, du = month_files(bands=measures.BANDS[:-1] + ["18:30-20:00"])
        with self.assertRaises(SystemExit) as e:
            step2.read_month(self.monthly(dt, du))
        self.assertIn("time bands", str(e.exception))

    def test_the_monthly_files_win_over_historic(self):
        for name in ["october-2025_DT%20Day%20and%20Time.zip", "october-2025_Dur.zip", "october-2025_v2-cloud-based-telephony---october-2025.zip",
                     "september-2025_v2-cloud-based-telephony---september-2025.zip"]:
            (self.dir / name).write_bytes(b"")
        with unittest.mock.patch.object(step2, "RAW_DIR", self.dir):
            got = {m.month: [f.name for f in m.files] for m in step2.months_found(date(2025, 1, 1))}
        self.assertEqual(got[date(2025, 10, 1)], ["october-2025_DT%20Day%20and%20Time.zip", "october-2025_Dur.zip"])
        self.assertEqual(got[date(2025, 9, 1)], ["september-2025_v2-cloud-based-telephony---september-2025.zip"])


# SECTION 2: the bundle against the raw files

class AgainstRawTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not BUNDLE.exists():
            raise unittest.SkipTest("not made yet: data/telephony/cleaned/benchmark_bundle.json")
        cls.b = json.loads(BUNDLE.read_text(encoding="utf-8"))
        cls.m = len(cls.b["months"]) - 1
        slug = month_slug(date.fromisoformat(cls.b["months"][cls.m]))
        files = sorted((DATA / "raw").glob(f"{slug}_*.zip"))
        if not files:
            raise unittest.SkipTest(f"no raw files for {slug}")
        codes = [p[0] for p in cls.b["practices"]]
        cls.check = [c for c in settings.PRACTICES if c in codes]
        others = [cls.b["practices"][i][0] for i in cls.b["icb"] if cls.b["calls"][cls.m][i] is not None]
        cls.check += [c for c in others if c not in cls.check][:1]
        dt, du = [], []
        for f in files:   # a monthly edition's two zips (or a historic zip, with them inside)
            for name, data in cls.csvs(zipfile.ZipFile(f)):
                df = pd.read_csv(io.BytesIO(data), dtype=str)
                df = df[df["PRACTICE_CODE"].isin(cls.check)]
                (dt if "Time_Category" in df.columns else du).append(df)
        cls.dt, cls.du = pd.concat(dt), pd.concat(du)
        for df in (cls.dt, cls.du):
            df["Value"] = df["Value"].astype(float)

    @classmethod
    def csvs(cls, z):
        for n in z.namelist():
            if n.lower().endswith(".zip"):
                yield from cls.csvs(zipfile.ZipFile(io.BytesIO(z.read(n))))
            elif n.lower().endswith(".csv"):
                yield n, z.read(n)

    def test_measures(self):
        idx = {p[0]: i for i, p in enumerate(self.b["practices"])}
        for code in self.check:
            t = self.dt[self.dt["PRACTICE_CODE"] == code].groupby("Indicator")["Value"].sum()
            if t.get("CBT001", 0) == 0:
                continue
            row = lambda k: self.b[k][self.m][idx[code]]
            with self.subTest(code):
                self.assertEqual(row("calls"), t["CBT001"])
                for k, ind in [("answered", "CBT003"), ("missed", "CBT004"), ("ivr", "CBT002"), ("callback", "CBT005")]:
                    self.assertAlmostEqual(row(k), t.get(ind, 0) / t["CBT001"], places=7, msg=k)
                w = self.du[(self.du["PRACTICE_CODE"] == code) & (self.du["Indicator"] == "CBT003")]
                quick = w[w["Duration"].isin(["0", "1_30", "31_60", "61_90", "91_120"])]["Value"].sum()
                self.assertAlmostEqual(row("quick"), quick / w["Value"].sum(), places=7)


# SECTION 3: the website's data and page

class WebTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        n = web_dir("telephony") / "national.json"
        if not (BUNDLE.exists() and n.exists()):
            raise unittest.SkipTest("needs the bundle and the web data (run the update with --web)")
        cls.b = json.loads(BUNDLE.read_text(encoding="utf-8"))
        cls.n = json.loads(n.read_text(encoding="utf-8"))
        if cls.n["months"] != cls.b["months"] or [p[0] for p in cls.n["practices"]] != [p[0] for p in cls.b["practices"]]:
            raise unittest.SkipTest("the bundle and the web files were made from different data; run both again")

    def test_measures_and_site(self):
        for k in ["calls", "rate", "answered", "missed", "ivr", "callback", "quick", "rules", "bands", "buckets"]:
            self.assertEqual(self.n[k], self.b[k], k)
        self.assertEqual(self.n["site"], [i for i, p in enumerate(self.n["practices"]) if p[2] == settings.SITE_ICB])
        files = [f.stem for f in (web_dir("telephony") / "icb").glob("*.json")]
        self.assertEqual(files, [file_key(settings.SITE_ICB)])

    def test_page_makes_the_same_bundle(self):
        if not shutil.which("node"):
            self.skipTest("needs Node to run the page's web.js")
        codes = [self.b["practices"][i][0] for i in self.b["choices"]]
        out = subprocess.run(["node", str(ROOT / "tests" / "web_bundle.mjs"), "telephony", *codes],
                             capture_output=True, text=True, check=True)
        page = json.loads(out.stdout)
        page.pop("__note", None)
        b = json.loads(json.dumps(self.b))
        for x in (page, b):
            x["dates"].pop("built")
        self.assertEqual(page, b)


if __name__ == "__main__":
    unittest.main()

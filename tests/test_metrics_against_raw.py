"""
Checks the dashboards' figures against the NHS files they come from: for the practices in
common/settings.py PRACTICES and one other practice in their ICB, each measure is worked out
again here, straight from the raw downloads (without the pipeline's code), and compared with
the data bundle the pages are built from. Uses the latest month in each bundle.

Needs the downloaded data and the bundles (run the updates first); skipped without them.
Takes about 20 seconds.

    python -m unittest tests.test_metrics_against_raw
"""

from __future__ import annotations

import io
import json
import sys
import unittest
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common import settings
from common.months import month_slug

DATA = ROOT / "data"
APPTS_BUNDLE = DATA / "appointments" / "cleaned" / "benchmark_bundle.json"
PATIENTS_BUNDLE = DATA / "patients" / "cleaned" / "patients_benchmark_bundle.json"
WORKFORCE_BUNDLE = DATA / "workforce" / "cleaned" / "workforce_bundle.json"
QOF_BUNDLE = DATA / "qof" / "cleaned" / "qof_bundle.json"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_zipped_csv(path: Path, want=lambda n: n.lower().endswith(".csv")) -> pd.DataFrame:
    """Every matching CSV in a zip (or a plain CSV), stuck together, as text."""
    if not zipfile.is_zipfile(path):
        return pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    with zipfile.ZipFile(path) as zf:
        frames = []
        for n in zf.namelist():
            if want(n):
                raw = zf.read(n)
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("cp1252")
                frames.append(pd.read_csv(io.StringIO(text), dtype=str))
    return pd.concat(frames, ignore_index=True)


def practices_to_check(bundle: dict) -> list[str]:
    """Our practices, plus the first other ICB practice with a figure in the bundle."""
    codes = [p[0] for p in bundle["practices"]]
    ours = [c for c in settings.PRACTICES if c in codes]
    others = [codes[i] for i in bundle["icb"] if codes[i] not in ours]
    return ours + others[:1]


def patients_raw(edition: date) -> pd.DataFrame:
    """One patients edition's practice rows, with NUMBER_OF_PATIENTS as numbers."""
    f = sorted((DATA / "patients" / "raw").glob(f"{month_slug(edition)}_*quin-age*"))[0]
    d = read_zipped_csv(f)
    d.columns = [c.strip().upper() for c in d.columns]
    d = d[d["ORG_TYPE"] == "GP"].copy()
    d["N"] = pd.to_numeric(d["NUMBER_OF_PATIENTS"])
    return d


def list_sizes(d: pd.DataFrame) -> pd.Series:
    return d[(d["SEX"] == "ALL") & (d["AGE_GROUP_5"] == "ALL")].set_index("ORG_CODE")["N"]


@unittest.skipUnless(APPTS_BUNDLE.exists() and any((DATA / "appointments" / "raw").glob("*.zip")),
                     "no appointments data: run the appointments update first")
class AppointmentsAgainstRaw(unittest.TestCase):
    def test_latest_month(self):
        B = load(APPTS_BUNDLE)
        m = len(B["months"]) - 1
        month = date.fromisoformat(B["months"][m])
        # the latest month is in the zip named after it, in one file or split into regions
        zip_path = sorted((DATA / "appointments" / "raw").glob(f"{month_slug(month)}_*.zip"))[0]
        tag = f"_{month:%b}_{month:%y}.csv"
        raw = read_zipped_csv(zip_path, lambda n: "Practice_Level_Crosstab" in n and n.endswith(tag))
        raw.columns = [c.strip().upper() for c in raw.columns]
        raw["N"] = pd.to_numeric(raw["COUNT_OF_APPOINTMENTS"])
        raw["GP_CODE"] = raw["GP_CODE"].str.strip()
        wait = raw["TIME_BETWEEN_BOOK_AND_APPT"].str.replace(r"\s+", " ", regex=True).str.strip()
        lists = list_sizes(patients_raw(month))     # the list on the 1st of the month
        codes = [p[0] for p in B["practices"]]
        for code in practices_to_check(B):
            with self.subTest(practice=code):
                r = raw[raw["GP_CODE"] == code]
                total = r["N"].sum()
                expect = {"total": total,
                          "rate": total / lists[code] * 1000,
                          "dna": r.loc[r["APPT_STATUS"] == "DNA", "N"].sum() / total,
                          "same": r.loc[wait[r.index] == "Same Day", "N"].sum() / total,
                          "f2f": r.loc[r["APPT_MODE"] == "Face-to-Face", "N"].sum() / total}
                for k, v in expect.items():
                    got = B[k][m][codes.index(code)]
                    self.assertIsNotNone(got, f"{code} {k} is blank in the bundle")
                    self.assertAlmostEqual(got, v, places=4, msg=f"{code} {k}")


@unittest.skipUnless(PATIENTS_BUNDLE.exists(), "no patients bundle: run the patients update first")
class PatientsAgainstRaw(unittest.TestCase):
    def test_latest_month_and_year_on_year(self):
        B = load(PATIENTS_BUNDLE)
        m = len(B["months"]) - 1
        now, then = date.fromisoformat(B["months"][m]), date.fromisoformat(B["months"][m - 12])
        d, d0 = patients_raw(now), patients_raw(then)
        L, L0 = list_sizes(d), list_sizes(d0)
        bands = d[(d["SEX"] != "ALL") & (d["AGE_GROUP_5"] != "ALL")].copy()
        bands["FIRST_AGE"] = bands["AGE_GROUP_5"].str.extract(r"(\d+)", expand=False).astype(int)
        codes = [p[0] for p in B["practices"]]
        for code in practices_to_check(B):
            with self.subTest(practice=code):
                i, b = codes.index(code), bands[bands["ORG_CODE"] == code]
                self.assertEqual(B["list"][m][i], L[code])
                self.assertEqual(B["list"][m][i] - B["list"][m - 12][i], L[code] - L0[code])
                self.assertEqual(B["over65"][m][i], b.loc[b["FIRST_AGE"] >= 65, "N"].sum())
                self.assertEqual(B["under15"][m][i], b.loc[b["FIRST_AGE"] < 15, "N"].sum())
                self.assertEqual(b["N"].sum(), L[code], "sex x age bands should add up to the list")


@unittest.skipUnless(WORKFORCE_BUNDLE.exists(), "no workforce bundle: run the workforce update first")
class WorkforceAgainstRaw(unittest.TestCase):
    def test_latest_month(self):
        B = load(WORKFORCE_BUNDLE)
        G, m = B["grids"], len(B["meta"]["months"]) - 1
        month = date.fromisoformat(B["meta"]["months"][m])
        f = DATA / "workforce" / "raw" / "practice" / f"GPWPracticeCSV.{month:%m%Y}.zip"
        w = read_zipped_csv(f, lambda n: "Detailed" in n and n.endswith(".csv")).set_index("PRAC_CODE")
        num = lambda c: pd.to_numeric(w[c], errors="coerce")
        codes = [p[0] for p in B["practices"]]
        bundle_icb = {"practices": B["practices"], "icb": [i for i, p in enumerate(B["practices"]) if p[2]]}
        for code in practices_to_check(bundle_icb):
            with self.subTest(practice=code):
                i = codes.index(code)
                self.assertEqual(G["pts"][m][i], num("TOTAL_PATIENTS")[code])
                # the page's FTE: qualified GPs, and all GPs rebuilt from qualified + trainees + locums
                self.assertAlmostEqual(G["gpq"][m][i], num("TOTAL_GP_EXTGL_FTE")[code], places=4)
                self.assertAlmostEqual(G["gpq"][m][i] + G["trn"][m][i] + G["loc"][m][i], num("TOTAL_GP_FTE")[code], places=3)
                for key, col in [("nurse", "TOTAL_NURSES_FTE"), ("dpc", "TOTAL_DPC_FTE"), ("admin", "TOTAL_ADMIN_FTE")]:
                    self.assertAlmostEqual(G[key][m][i], num(col)[code], places=4, msg=f"{code} {key}")


@unittest.skipUnless(QOF_BUNDLE.exists(), "no QOF bundle: run the QOF update first")
class QofAgainstRaw(unittest.TestCase):
    def test_latest_year(self):
        B = load(QOF_BUNDLE)
        y, year = len(B["years"]) - 1, B["years"][-1]
        f = sorted((DATA / "qof" / "raw").glob(f"{year}_*.zip"))[0]
        a = read_zipped_csv(f, lambda n: n.upper().startswith("ACHIEVEMENT_"))
        a["V"] = pd.to_numeric(a["VALUE"])
        ind = read_zipped_csv(f, lambda n: n.upper().startswith("MAPPING_INDICATORS_"))
        prev = read_zipped_csv(f, lambda n: n.upper().startswith("PREVALENCE_"))
        reg = next(c for c in ["REGISTER", "REGISTER_SIZE"] if c in prev)
        size = next(c for c in ["PRACTICE_LIST_SIZE", "PATIENT_LIST_SIZE"] if c in prev)
        available = pd.to_numeric(ind["INDICATOR_POINT_VALUE"]).sum()
        M, codes = B["measures"], [p[0] for p in B["practices"]]
        for code in practices_to_check(B):
            with self.subTest(practice=code):
                i, r = codes.index(code), a[a["PRACTICE_CODE"] == code]
                got = lambda m: r.loc[r["MEASURE"] == m].set_index("INDICATOR_CODE")["V"]
                self.assertEqual(M["points"]["n"][y][i], [round(got("ACHIEVED_POINTS").sum(), 2), available])
                num, den, pca = got("NUMERATOR"), got("DENOMINATOR"), got("PCAS")
                for k in den.index:
                    if den[k] > 0:
                        self.assertEqual(M[f"ach:{k}"]["n"][y][i], [num[k], den[k]], k)
                    if den[k] + pca[k] > 0:
                        self.assertEqual(M[f"pca:{k}"]["n"][y][i], [pca[k], den[k] + pca[k]], k)
                p = prev[(prev["PRACTICE_CODE"] == code) & (prev["GROUP_CODE"] == "DM")]
                self.assertEqual(M["prev:DM"]["n"][y][i], [int(p[reg].iloc[0]), int(p[size].iloc[0])])
        # England: the median of points achieved, for every practice with at least the minimum list
        total = prev[prev["PATIENT_LIST_TYPE"].str.upper() == "TOTAL"].assign(L=lambda d: pd.to_numeric(d[size]))
        big = set(total.loc[total["L"] >= B["rules"]["minList"], "PRACTICE_CODE"])
        pts = a[a["MEASURE"] == "ACHIEVED_POINTS"].groupby("PRACTICE_CODE")["V"].sum()
        pts = pts.reindex(sorted(set(a["PRACTICE_CODE"]) & big)).fillna(0) / available
        self.assertEqual(M["points"]["eng"][y]["n"], len(pts))
        self.assertAlmostEqual(M["points"]["eng"][y]["q"][50], pts.median(), places=5)


if __name__ == "__main__":
    unittest.main()

"""
Checks the QOF steps' own parts with small made-up files: finding a year's zip on its
publication page, the financial years, reading files whose column names NHS England has
changed over the years, and the wording for the patients a register counts. Needs no data.

    python -m unittest tests.test_qof
"""

from __future__ import annotations

import importlib.util
import io
import sys
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load(path: str):
    spec = importlib.util.spec_from_file_location(path.replace("/", "_").removesuffix(".py"), ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


step1 = load("qof/data_processing/step1_download.py")
step2 = load("qof/data_processing/step2_read_zips.py")
step3 = load("qof/data_processing/step3_make_bundle.py")


def fake_zip(files: dict[str, str]) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text.encode("cp1252"))
    buf.seek(0)
    return zipfile.ZipFile(buf)


class DownloadTests(unittest.TestCase):
    def test_years(self):
        self.assertEqual(step1.year_name(2025), "2025-26")
        self.assertEqual(step1.year_name(2099), "2099-00")
        self.assertEqual(step1.parse_year("2019-20"), 2019)
        for bad in ["2019-21", "2019", "19-20"]:
            with self.assertRaises(Exception):
                step1.parse_year(bad)
        self.assertEqual(str(step1.year_end(2025)), "2026-03-01")

    def test_find_zip(self):
        links = [("https://x/QOF_2526_v2.xlsx", "Raw data"), ("https://x/a/QOF_2526_v2.zip", "QOF 2025-26: Raw data .csv files zip 8 MB")]
        self.assertEqual(step1.find_zip(links), "https://x/a/QOF_2526_v2.zip")
        self.assertEqual(step1.find_zip([("https://x/b/QOF2425.zip", "Something else")]), "https://x/b/QOF2425.zip")
        self.assertIsNone(step1.find_zip([("https://x/b/other.zip", "Something else")]))


class ReadTests(unittest.TestCase):
    def test_old_and_new_column_names(self):
        old = fake_zip({"PREVALENCE_1920.csv": "PRACTICE_CODE,GROUP_CODE,REGISTER,PATIENT_LIST_TYPE,PATIENT_LIST_SIZE\nA1,DM,5,17OV,90\n"})
        new = fake_zip({"PREVALENCE_2526.csv": "PRACTICE_CODE,GROUP_CODE,REGISTER_NAME,REGISTER_SIZE,PATIENT_LIST_TYPE,PRACTICE_LIST_SIZE\nA1,DM,Diabetes – register,6,17_999_X,91\n"})
        for z, year, reg in [(old, "2019-20", "5"), (new, "2025-26", "6")]:
            d = step2.read_kind(z, year, "prevalence")
            self.assertEqual(list(d.columns), ["YEAR", "PRACTICE_CODE", "GROUP_CODE", "REGISTER", "PATIENT_LIST_TYPE", "LIST_SIZE"])
            self.assertEqual(d["REGISTER"].iloc[0], reg)

    def test_regional_achievement_files_are_added_together(self):
        z = fake_zip({f"ACHIEVEMENT_{r}_2526.csv": f"REGION_ODS_CODE,PRACTICE_CODE,INDICATOR_CODE,MEASURE,VALUE\nY1,{c},DM012,NUMERATOR,3\n"
                      for r, c in [("LONDON", "A1"), ("MIDLANDS", "B2")]})
        self.assertEqual(sorted(step2.read_kind(z, "2025-26", "achievement")["PRACTICE_CODE"]), ["A1", "B2"])

    def test_a_missing_column_stops_the_step(self):
        z = fake_zip({"PREVALENCE_2526.csv": "PRACTICE_CODE,GROUP_CODE,PATIENT_LIST_TYPE,PRACTICE_LIST_SIZE\nA1,DM,TOTAL,9\n"})
        with self.assertRaises(SystemExit):
            step2.read_kind(z, "2025-26", "prevalence")


class BundleTests(unittest.TestCase):
    def test_list_types(self):
        self.assertEqual(step3.list_types("TOTAL"), "")
        self.assertEqual(step3.list_types("17OV"), "aged 17 and over")
        self.assertEqual(step3.list_types("06_999_X"), "aged 6 and over")
        self.assertEqual(step3.list_types("30_74"), "aged 30 to 74")

    def test_newest_name_prefers_mixed_case(self):
        import pandas as pd
        self.assertEqual(step3.newest_name(pd.Series(["Old Name", "Newer Name", "NEWEST NAME"])), "Newer Name")
        self.assertEqual(step3.newest_name(pd.Series(["ONLY CAPITALS"])), "ONLY CAPITALS")


if __name__ == "__main__":
    unittest.main()

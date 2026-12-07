"""
Tests for choosing which practices the workforce benchmarking is about: the settings that
workforce/data_processing/subjects.py fills in. (The update scripts' steps are tested in
test_updates.py.) Run from the project root:

    python -m unittest discover tests
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "workforce" / "data_processing"))

import config as C
import subjects


class SubjectsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        pm = pd.DataFrame([
            ["2026-09-01", "A1", "OLD NAME", "P1", "OLD PCN", "Q1", "NHS Old ICB"],
            ["2026-10-01", "A1", "ST ANNE'S GP SURGERY", "P1", "MY TOWN PCN", "Q1", "NHS Somewhere and Elsewhere ICB"],
            ["2026-10-01", "B2", "THE MEDICAL CENTRE", "P1", "MY TOWN PCN", "Q1", "NHS Somewhere and Elsewhere ICB"],
            ["2026-10-01", "C3", "FAR AWAY SURGERY", "P9", "FAR PCN", "Q9", "NHS Far ICB"],
        ], columns=["MONTH", "PRAC_CODE", "PRAC_NAME", "PCN_CODE", "PCN_NAME", "ICB_CODE", "ICB_NAME"])
        pm.to_csv(d / "practice_month.csv.gz", index=False)
        pd.DataFrame({"POSTCODE": ["X1 1AA", "X2 2BB"], "LA_CODE": ["E06000023", "E08000035"],
                      "LA_NAME": ["Bristol, City of", "Leeds"]}).to_csv(d / "la.csv", index=False)
        self.patches = [mock.patch.object(subjects, "PRACTICE_MONTH", d / "practice_month.csv.gz"),
                        mock.patch.object(subjects, "POSTCODE_LA", d / "la.csv"),
                        mock.patch.object(subjects, "practice_las", lambda: pd.Series({"A1": "Leeds", "B2": "Leeds"}))]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def test_two_practices_unnamed(self):
        subjects.choose(["a1", "B2"])
        self.assertEqual(C.PRACTICES, {"A1": "St Anne's GP Surgery", "B2": "The Medical Centre"})
        self.assertEqual((C.HOME_ICB, C.HOME_PCN, C.LOCAL_LA, C.COMBINED), ("Q1", "P1", "Leeds", "COMBINED"))
        self.assertEqual(C.SUBJECT_NAMES["COMBINED"], "Both selected practices")
        self.assertEqual(C.LABELS, {"local": "Leeds", "localArea": "the Leeds local authority area",
                                    "icb": "Somewhere and Elsewhere", "icbFull": "NHS Somewhere and Elsewhere ICB",
                                    "pcn": "My Town PCN", "practices": "Selected practices",
                                    "practicesOf": "the selected practices", "combined": "Both selected practices",
                                    "allOf": "Both selected practices"})

    def test_named_group_and_la_by_code(self):
        subjects.choose(["A1", "B2", "C3"], la="e06000023", group_name="My Town")
        self.assertEqual(C.COMBINED, "MYTOWN")
        self.assertEqual(C.LOCAL_LA, "Bristol, City of")
        self.assertEqual({k: C.LABELS[k] for k in ("local", "localArea", "combined", "allOf", "practicesOf")},
                         {"local": "Bristol", "localArea": "Bristol City Council's area", "combined": "My Town (3 practices)",
                          "allOf": "All 3 My Town practices", "practicesOf": "My Town's practices"})

    def test_one_practice_has_no_combined_figure(self):
        subjects.choose(["C3"], la="LEEDS")
        self.assertIsNone(C.COMBINED)
        self.assertEqual(C.SUBJECT_NAMES, {"C3": "Far Away Surgery"})
        self.assertEqual((C.HOME_ICB, C.LABELS["icb"], C.LOCAL_LA), ("Q9", "Far", "Leeds"))
        self.assertEqual({C.LABELS[k] for k in ("practices", "practicesOf", "combined", "allOf")}, {"Far Away Surgery"})

    def test_practices_in_another_icb_get_a_note(self):
        with redirect_stdout(StringIO()) as out:
            subjects.choose(["A1", "C3"])
        self.assertIn("C3 not in NHS Somewhere and Elsewhere ICB", out.getvalue())

    def test_unknown_practice_or_la(self):
        with self.assertRaises(SystemExit) as e:
            subjects.choose(["A1", "ZZ9"])
        self.assertIn("ZZ9", str(e.exception))
        with self.assertRaises(SystemExit) as e:
            subjects.choose(["A1"], la="Bristol")
        self.assertIn("Did you mean: Bristol, City of", str(e.exception))

    def test_area_short_name(self):
        self.assertEqual(subjects.area_short_name("Herefordshire, County of"), "Herefordshire")
        self.assertEqual(subjects.area_short_name("Bournemouth, Christchurch and Poole"), "Bournemouth, Christchurch and Poole")


if __name__ == "__main__":
    unittest.main()

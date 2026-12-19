"""
Tests for reading the workforce file into the practice table (workforce/data_processing/
step3_load.py tidy_month, then practice_table.py): a staff figure NHS England left blank stays
blank, never 0, while a real 0 stays 0. Needs no data. Run from the project root:

    python -m unittest tests.test_workforce
"""

from __future__ import annotations

import io
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "workforce" / "data_processing"))

import config as C
import practice_table as PT
import step3_load


def nhs_file(rows: dict) -> pd.DataFrame:
    """A small NHS England practice-level file: one row per practice, {code: {column: value}},
    as text with "" for blank cells, as it's read from the CSV."""
    out = []
    for code, cells in rows.items():
        row = {"PRAC_CODE": code, "PRAC_NAME": f"Practice {code}", "PCN_CODE": "P1", "PCN_NAME": "PCN",
               "SUB_ICB_CODE": "S1", "SUB_ICB_NAME": "Sub", "ICB_CODE": "Q1", "ICB_NAME": "NHS Somewhere ICB",
               "REGION_CODE": "R1", "REGION_NAME": "Region", "TOTAL_PATIENTS": "10000",
               "GP_SOURCE": "Fully provided", "NURSE_SOURCE": "Fully provided", "DPC_SOURCE": "Fully provided",
               "ADMIN_SOURCE": "Fully provided"}
        for stem in C.HEADLINE_FTE:
            row[f"TOTAL_{stem}_FTE"] = "1.5"
        row.update(cells)
        out.append(row)
    return pd.DataFrame(out, dtype=object)


def processed(rows: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Step 3's practice and staff tables for that file, saved and read back as step 4 reads them.
    (tidy_month's check that the roles add up to the totals is skipped: these files have only totals.)"""
    with mock.patch("builtins.print"), mock.patch.object(step3_load, "check_adds_up", lambda *a: None):
        tables = step3_load.tidy_month(nhs_file(rows), date(2026, 11, 1))
    return tuple(pd.read_csv(io.StringIO(t.to_csv(index=False)), dtype={"PRAC_CODE": str}) for t in tables)


class BlankIsNotZero(unittest.TestCase):
    def table(self, rows: dict) -> pd.DataFrame:
        prac, staff = processed(rows)
        none = {k: pd.Series(dtype=object) for k in ("postcode", "la", "imd")}
        with mock.patch.object(PT, "lookups", lambda: {**none, "weighting": pd.Series(1.0, index=list(rows))}):
            return PT.practice_table(prac, staff, "2026-11-01")

    def test_blank_stays_blank_and_zero_stays_zero(self):
        t = self.table({
            "A1": {"TOTAL_NURSES_FTE": "2.5"},
            # fully estimated: NHS England leaves the practice's figure blank
            "B2": {"NURSE_SOURCE": "Fully estimated - no data provided", "TOTAL_NURSES_FTE": "",
                   "ADMIN_SOURCE": "Fully estimated - no data provided", "TOTAL_ADMIN_FTE": ""},
            # a real 0 (fully provided), and "No data provided", which NHS England writes as 0
            "C3": {"TOTAL_GP_EXTGL_FTE": "0", "DPC_SOURCE": "No data provided", "TOTAL_DPC_FTE": "0"},
        })
        self.assertEqual(t.at["A1", "FTE_NURSES"], 2.5)
        self.assertTrue(pd.isna(t.at["B2", "FTE_NURSES"]), "a blank nurse figure became a number")
        self.assertTrue(pd.isna(t.at["B2", "FTE_ADMIN"]))
        self.assertTrue(pd.isna(t.at["B2", "FTE_CLINICAL"]), "the clinical total needs every group")
        self.assertTrue(pd.isna(t.at["B2", "nurse_fte_per_10k"]))
        self.assertEqual(t.at["B2", "FTE_GP_EXTGL"], 1.5)                # its other groups are kept
        self.assertEqual(t.at["C3", "FTE_GP_EXTGL"], 0.0)                # a real 0 stays 0
        self.assertTrue(pd.isna(t.at["C3", "FTE_DPC"]))                  # "No data provided" is blank

    def test_older_processed_files_still_work(self):
        """practice_month files made before the BLANK_ columns: as before (0 unless 'No data')."""
        prac, staff = processed({"A1": {"TOTAL_NURSES_FTE": ""}})
        prac = prac.drop(columns=[c for c in prac if c.startswith("BLANK_")])
        none = {k: pd.Series(dtype=object) for k in ("postcode", "la", "imd")}
        with mock.patch.object(PT, "lookups", lambda: {**none, "weighting": pd.Series(1.0, index=["A1"])}):
            t = PT.practice_table(prac, staff, "2026-11-01")
        self.assertEqual(t.at["A1", "FTE_NURSES"], 0.0)


if __name__ == "__main__":
    unittest.main()

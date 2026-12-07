"""
Step 2 of 3: read the downloaded zips into three tidy datasets
Author: Rob Porteous
Date: 4/11/2026
reads:  data/appointments/raw/*.zip                    (from step1_download.py)
output: data/appointments/processed/
          all_practices_summary.csv        one row per practice per month for all of England:
                                           totals, DNAs, same day, face-to-face, unknowns, PCN, ICB, region
          all_practices_breakdown.csv.gz   every practice per month by mode x booking wait x
                                           status x staff type x slot category, so benchmarks
                                           can be filtered

Description:
1. Reads every zip in the raw folder, newest publication first.
2. Reads each Practice_Level_Crosstab_*.csv inside it (about a million rows a month).
3. Each zip covers 3 months. Where months overlap between publications, the newest
   publication is kept (later publications can revise earlier months). Months before
   common/settings.py APPOINTMENTS_SINCE are left out.
4. Saves the three files. Takes about 15 minutes; no internet needed.

Next: step3_make_bundle.py
"""

# SECTION 1: Set-up
# Libraries, folders, how to recognise the data files inside each zip, and which columns
# go into each output file.

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "appointments" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "appointments" / "processed"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import parse_month_slug

sys.path.insert(0, str(SCRIPT_DIR))
import measures   # the measures' definitions: measures.py, next to this script

CSV_NAME_PATTERN = re.compile(r"Practice_Level_Crosstab.*\.csv$", re.I)  # the data files inside the zip

# One "practice-month": the unit everything is counted by
KEYS = ["GP_CODE", "APPOINTMENT_MONTH"]
# The things the benchmark page can filter on (NATIONAL_CATEGORY is the slot category)
DIMS = list(measures.DIMS)   # APPT_MODE, TIME_BETWEEN_BOOK_AND_APPT, APPT_STATUS, HCP_TYPE, NATIONAL_CATEGORY
# Practice details taken from the data files, and from Mapping.csv
DETAILS = ["GP_NAME", "SUB_ICB_LOCATION_CODE", "SUB_ICB_LOCATION_NAME"]
MAPPING = ["PCN_CODE", "PCN_NAME", "ICB_CODE", "ICB_NAME", "REGION_CODE", "REGION_NAME"]
# The counts in the summary file
COUNT_COLS = (["TOTAL"] + [m["count"] for m in measures.SHARES.values()]
              + [m["unknownCount"] for m in measures.SHARES.values()])   # TOTAL, DNA ... UNKNOWN_MODE

# Columns (in order) for each output file
SUMMARY_COLS = ["APPOINTMENT_MONTH", "GP_CODE", "GP_NAME", "PCN_CODE", "PCN_NAME",
                "SUB_ICB_LOCATION_CODE", "SUB_ICB_LOCATION_NAME", *MAPPING[2:], *COUNT_COLS, "PUBLICATION"]
BREAKDOWN_COLS = ["APPOINTMENT_MONTH", "GP_CODE", *DIMS, "COUNT_OF_APPOINTMENTS"]


# SECTION 2: Finding the zips
# Step 1 names each zip after its publication, e.g. "september-2026_Practice_Level_...zip".

def publication_month(zip_path: Path) -> date | None:
    """'september-2026_Practice_Level_Crosstab_Sep_26.zip' -> 1 September 2026."""
    return parse_month_slug(zip_path.name.split("_", 1)[0])


# The first month kept (common/settings.py APPOINTMENTS_SINCE): older months in the raw folder's
# zips (e.g. from a longer history once downloaded) are left out
SINCE = pd.Timestamp(settings.APPOINTMENTS_SINCE + "-01")


def zips_newest_first() -> list[tuple[date, Path]]:
    """The zips to read, newest first: any that end before SINCE are left out."""
    found = []
    for p in RAW_DIR.glob("*.zip"):
        pub = publication_month(p)
        if pub is None:
            print(f"Note: skipping {p.name} (its name doesn't start with the publication month)")
        elif pd.Timestamp(pub) >= SINCE:
            found.append((pub, p))
    if not found:
        raise SystemExit(f"No zips in {RAW_DIR}. Run step1_download.py first.")
    return sorted(found, reverse=True)


# SECTION 3: Reading one zip
# Every row is one combination (practice x month x staff type x mode x category x wait x
# status) with a count of appointments. The file is read in batches of 200,000 rows to
# save memory. Each batch is tidied once, and from it we keep:
#   - every row for the specified practice(s)
#   - a breakdown for every practice-month by mode x wait x status x staff type x slot category
#   - each practice's details (name, sub-ICB), plus PCN / ICB / region from Mapping.csv

# Counts that weren't numbers (e.g. "*" if NHS England ever suppresses small numbers): they're
# counted as 0, and reported at the end of each zip so it's never silent
not_numbers: dict[str, int] = {}


# The files for August to November 2022 have no appointment status: every appointment in them
# is given the status "Unknown", so the DNA rate is left out for those months (measures.RULES
# maxUnknown) and the status filter has nothing to filter
NO_STATUS = "Unknown"


def clean(chunk: pd.DataFrame) -> pd.DataFrame:
    """Tidy one batch of rows: capital column names,
    trimmed practice codes, single spaces in labels (the source has "8  to 14 Days"),
    real dates instead of "01AUG2026" (or "01-Dec-22" in some 2022-23 files), and counts as
    numbers (anything else is counted as 0 and noted in not_numbers)."""
    chunk.columns = [c.strip().upper() for c in chunk.columns]
    if "APPT_STATUS" not in chunk:
        chunk["APPT_STATUS"] = NO_STATUS
    missing = [c for c in ["GP_CODE", "APPOINTMENT_MONTH_START_DATE", "COUNT_OF_APPOINTMENTS", *DIMS] if c not in chunk]
    if missing:
        raise SystemExit(f"Columns missing from the practice-level file: {missing} (it has {list(chunk.columns)}). "
                         "NHS England may have changed the file layout.")
    chunk["GP_CODE"] = chunk["GP_CODE"].str.strip().str.upper()
    for c in DIMS:
        chunk[c] = chunk[c].str.replace(r"\s+", " ", regex=True).str.strip()
    written = chunk.pop("APPOINTMENT_MONTH_START_DATE").str.strip()
    month = pd.to_datetime(written, format="%d%b%Y", errors="coerce")
    month = month.fillna(pd.to_datetime(written, format="%d-%b-%y", errors="coerce"))
    if month.isna().any():
        raise SystemExit(f"Dates not understood: {sorted(written[month.isna()].unique())[:5]}. "
                         "NHS England may have changed how it writes them.")
    chunk["APPOINTMENT_MONTH"] = month
    raw = chunk["COUNT_OF_APPOINTMENTS"].str.strip()
    n = pd.to_numeric(raw, errors="coerce")
    for v, k in raw[n.isna()].fillna("(blank)").value_counts().items():
        not_numbers[v] = not_numbers.get(v, 0) + int(k)
    chunk["COUNT_OF_APPOINTMENTS"] = n.fillna(0).astype("int64")
    return chunk


# Mapping function to get PCN, ICB and region for each practice
def read_mapping(zf: zipfile.ZipFile) -> pd.DataFrame:
    """Practice -> PCN, ICB and region lookup from the Mapping.csv in the zip (if present)."""
    for name in zf.namelist():
        if Path(name).name.lower() == "mapping.csv":
            with zf.open(name) as fh:
                m = pd.read_csv(io.TextIOWrapper(fh, encoding="utf-8-sig"), dtype=str)
            m.columns = [c.strip().upper() for c in m.columns]
            m = m[["GP_CODE"] + [c for c in MAPPING if c in m.columns]].copy()
            m["GP_CODE"] = m["GP_CODE"].str.strip().str.upper()
            return m.drop_duplicates("GP_CODE")
    return pd.DataFrame(columns=["GP_CODE"])


def read_zip(zip_path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read every data file in the zip (one per month; from Sep 2026 the newest month is
    split into two regional files). Returns the breakdown and the details."""
    parts, details = [], []
    with zipfile.ZipFile(zip_path) as zf:
        mapping = read_mapping(zf)
        for name in zf.namelist():
            if not CSV_NAME_PATTERN.search(Path(name).name):
                continue
            found: dict[str, set] = {d: set() for d in DIMS}   # the values in this file, to check
            with zf.open(name) as fh:   # (the header, to see whether the file has a status)
                has_status = "APPT_STATUS" in fh.readline().decode("utf-8-sig").upper()
            if not has_status:
                print(f"    note: {name} has no appointment status, so its DNA rate is left out")
            with zf.open(name) as fh:
                for chunk in pd.read_csv(io.TextIOWrapper(fh, encoding="utf-8-sig"),
                                         dtype=str, chunksize=200_000):
                    chunk = clean(chunk)
                    for d in DIMS:
                        found[d].update(chunk[d].dropna().unique())
                    parts.append(chunk.groupby(KEYS + DIMS, as_index=False, dropna=False)
                                 ["COUNT_OF_APPOINTMENTS"].sum())
                    details.append(chunk[KEYS + [c for c in DETAILS if c in chunk]].drop_duplicates(KEYS))
            measures.check_values(found, f"{zip_path.name} / {name}", skip=set() if has_status else {"APPT_STATUS"})
    if not_numbers:
        print(f"    note: {sum(not_numbers.values()):,} counts weren't numbers and were counted as 0: "
              + ", ".join(f"'{v}' x{k:,}" for v, k in not_numbers.items()))
        not_numbers.clear()
    if not parts:
        raise SystemExit(f"No Practice_Level_Crosstab CSV files inside {zip_path.name}. "
                         "Delete it from the raw folder and run step 1 again, or check the NHS page.")
    # A practice-month can be split across two batches, so add up / remove repeats again
    breakdown = (pd.concat(parts, ignore_index=True)
                 .groupby(KEYS + DIMS, as_index=False, dropna=False)["COUNT_OF_APPOINTMENTS"].sum())
    details = (pd.concat(details, ignore_index=True).drop_duplicates(KEYS)
               .merge(mapping, on="GP_CODE", how="left"))
    return breakdown, details


# SECTION 4: Summarising (for England level) and "newest wins"
# The summary is worked out from the breakdown, and one rule decides which publication
# each practice-month comes from: zips are read newest first, so the first time we see
# a practice-month is the newest version.

def summarise(breakdown: pd.DataFrame, details: pd.DataFrame) -> pd.DataFrame:
    """One row per practice-month: total, then for each share measure in measures.SHARES the
    appointments it counts (DNA, SAME_DAY, F2F) and the unknowns (UNKNOWN_STATUS ...), so
    poorly recorded practices can be left out of benchmarks."""
    n = breakdown["COUNT_OF_APPOINTMENTS"]
    counts = {"TOTAL": n}
    for m in measures.SHARES.values():
        values = breakdown[m["dim"]]
        counts[m["count"]] = n.where(values == m["value"], 0)
        counts[m["unknownCount"]] = n.where(values.isin(m["unknown"]), 0)
    counts = pd.DataFrame(counts)
    summary = pd.concat([breakdown[KEYS], counts], axis=1).groupby(KEYS, as_index=False).sum()
    return summary.merge(details, on=KEYS, how="left")


def practice_months(df: pd.DataFrame) -> pd.Series:
    """A label for each row's practice-month, e.g. "L81015|2026-08"."""
    return df["GP_CODE"].astype(str) + "|" + df["APPOINTMENT_MONTH"].dt.strftime("%Y-%m")


# SECTION 5: The main job
# Read each zip (Section 3), keep only the practice-months not already taken from a newer
# one (Section 4), then save the three files.

def run() -> None:
    # 5a. Make the folder, and empty lists to collect each publication's results in
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_all, breakdown_all = [], []
    seen: set[str] = set()            # practice-months already taken from a newer publication

    # 5b. Read each zip, newest first, keeping what's new
    for pub, zip_path in zips_newest_first():
        print(f"Publication {pub:%B %Y} ({zip_path.name})")
        breakdown, details = read_zip(zip_path)
        breakdown = breakdown[breakdown["APPOINTMENT_MONTH"] >= SINCE]
        details = details[details["APPOINTMENT_MONTH"] >= SINCE]
        new = set(practice_months(details)) - seen
        seen.update(new)
        keep = lambda df: df[practice_months(df).isin(new)]
        label = pub.isoformat()
        summary_all.append(keep(summarise(breakdown, details)).assign(PUBLICATION=label))
        bd = keep(breakdown)
        bd = bd[bd["COUNT_OF_APPOINTMENTS"] > 0].astype({c: "category" for c in ["GP_CODE", *DIMS]})
        breakdown_all.append(bd.astype({"COUNT_OF_APPOINTMENTS": "int32"}))

    # 5c. Join each publication's results, with the columns in a fixed order
    def combine(frames: list[pd.DataFrame], cols: list[str], sort: list[str]) -> pd.DataFrame:
        df = pd.concat(frames, ignore_index=True)
        return df[[c for c in cols if c in df.columns]].sort_values(sort)

    # 5d. Save the two every-practice files
    everyone = combine(summary_all, SUMMARY_COLS, ["APPOINTMENT_MONTH", "GP_CODE"])
    out_all = OUT_DIR / "all_practices_summary.csv"
    everyone.to_csv(out_all, index=False, date_format="%Y-%m-%d")
    print(f"Saved a summary of {everyone.GP_CODE.nunique():,} practices to {out_all}")

    bd = combine(breakdown_all, BREAKDOWN_COLS, ["APPOINTMENT_MONTH"])
    out_bd = OUT_DIR / "all_practices_breakdown.csv.gz"
    print(f"Saving {len(bd):,} breakdown rows (takes a minute) ...")
    bd.to_csv(out_bd, index=False, date_format="%Y-%m-%d")
    print(f"Saved the breakdown by mode, wait, status, staff type and slot category to {out_bd}")

    print("\nNext: run step3_make_bundle.py")


# SECTION 6: Command-line options

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.parse_args()
    run()


if __name__ == "__main__":
    main()

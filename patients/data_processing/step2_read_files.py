"""
Step 2: read the downloaded files into tidy datasets
Author: Rob Porteous
Date: 4/11/2026
reads:  data/patients/raw/*.zip and *.csv           (from step1_download.py)
        data/patients/raw/mapping/*                 (from step1_download.py)
output: data/patients/processed/
          practice_lookup.csv            every practice's latest name, PCN and ICB, from the
                                         mapping files (used by every patients and appointments
                                         page that names practices)
          all_practices_list_size.csv    every practice in England, per month: total registered
                                         patients and postcode (used by the appointments
                                         benchmark), and patients under 15, aged 65 and over,
                                         the age total for an average age, and counts by sex
                                         x broad age group (used by the patients benchmark)

Description:
1. Reads every file in the raw folder (a zip with a CSV inside, or a plain CSV).
2. Keeps only practice rows (ORG_TYPE "GP"), as a one-line summary per practice.
3. Dates each snapshot by its edition month (the 1st of that month), not by the date written
   in the file: some editions write it day-first (01/04/2026) or as 01Apr2024, which once
   produced a fake spike in January 2026.
4. Reads every mapping file and keeps each practice's latest name, PCN and ICB.
5. Saves the files. No internet needed.

Next: step3_make_benchmark_bundle.py
"""

# SECTION 1: Set-up
# Libraries, folders, and which columns go into each output file.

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
RAW_DIR = PROJECT_ROOT / "data" / "patients" / "raw"
MAP_DIR = RAW_DIR / "mapping"
OUT_DIR = PROJECT_ROOT / "data" / "patients" / "processed"
LOOKUP_CSV = OUT_DIR / "practice_lookup.csv"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common.months import month_slug, parse_extract_dates, parse_month_slug

# Columns (in order) for each output file
# The broad age groups for the patients benchmark's filters: (name, first age, last age)
BROAD_AGES = [("0_14", 0, 14), ("15_24", 15, 24), ("25_44", 25, 44), ("45_64", 45, 64), ("65_PLUS", 65, 999)]
SEXES = ["FEMALE", "MALE"]
LOOKUP_COLS = ["GP_CODE", "GP_NAME", "PCN_CODE", "PCN_NAME", "ICB_CODE", "ICB_NAME", "EDITION"]
LIST_COLS = (["EXTRACT_DATE", "GP_CODE", "POSTCODE", "LIST_SIZE", "EDITION", "UNDER_15", "AGED_65_PLUS", "AGE_SUM"]
             + [f"{s}_{g}" for s in SEXES for g, _, _ in BROAD_AGES]        # e.g. FEMALE_25_44
             + [f"AGE_SUM_{s}" for s in SEXES])


# SECTION 2: Finding the files
# Step 1 names each file after its edition, e.g. "october-2026_gp-reg-pat-prac-quin-age.zip".

def edition_month(path: Path) -> date | None:
    """'october-2026_gp-reg-pat-prac-quin-age.zip' -> 1 October 2026."""
    return parse_month_slug(path.name.split("_", 1)[0])


def files_newest_first() -> list[tuple[date, Path]]:
    found = []
    for p in RAW_DIR.iterdir():
        if p.suffix.lower() not in (".zip", ".csv"):
            continue
        edition = edition_month(p)
        if edition is None:
            print(f"Note: skipping {p.name} (its name doesn't start with the edition month)")
        else:
            found.append((edition, p))
    if not found:
        raise SystemExit(f"No files in {RAW_DIR}. Run step1_download.py first.")
    return sorted(found, reverse=True)


# SECTION 3: Reading one file
# Each file has rows for regions, ICBs, sub-ICBs, PCNs and practices; practice rows have
# ORG_TYPE "GP". From each we keep every practice's rows.

def keep_rows(fh) -> pd.DataFrame:
    """Every practice's rows."""
    df = pd.read_csv(io.TextIOWrapper(fh, encoding="utf-8-sig"), dtype=str)
    df.columns = [c.strip().upper() for c in df.columns]
    if "ORG_CODE" not in df.columns:
        raise SystemExit(f"Unexpected columns (no ORG_CODE): {list(df.columns)}. The NHS may have changed the file layout.")
    missing = [c for c in ["ORG_TYPE", "SEX", "AGE_GROUP_5", "NUMBER_OF_PATIENTS", "EXTRACT_DATE"] if c not in df.columns]
    if missing:
        # without ORG_TYPE, ICB, PCN and region rows would be taken for practices
        raise SystemExit(f"Columns missing: {missing} (the file has {list(df.columns)}). "
                         "NHS England may have changed the file layout.")
    is_gp = df["ORG_TYPE"].str.strip().str.upper() == "GP"
    if not is_gp.any():
        raise SystemExit(f"No practice rows (ORG_TYPE 'GP'); ORG_TYPE values: {sorted(df['ORG_TYPE'].dropna().unique())}")
    return df[is_gp]


def read_file(path: Path) -> pd.DataFrame:
    """Read the age-group CSV (inside a zip, or plain): every practice's rows."""
    parts = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".csv"):
                    with zf.open(name) as fh:
                        parts.append(keep_rows(fh))
    else:
        with open(path, "rb") as fh:
            parts.append(keep_rows(fh))
    parts = [f for f in parts if not f.empty]
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()


# SECTION 4: Tidying
# Dates from the edition month, clean postcodes and age bands, counts as numbers.

def snapshot_date(df: pd.DataFrame, edition: date, quiet: bool = False) -> pd.Series:
    """Every row gets the 1st of the edition's month. Says so if the file disagrees."""
    expected = pd.Timestamp(edition)
    s = df["EXTRACT_DATE"].str.strip()
    written = parse_extract_dates(s)
    if not quiet and (written.isna().any() or (written.dropna() != expected).any()):
        seen = ", ".join(sorted(set(s.astype(str))))
        print(f"    note: file date '{seen}' doesn't match the edition; using {expected:%d %b %Y}")
    return pd.Series(expected, index=df.index)


def age_order(band: str) -> int:
    """Sort key: 0_4 -> 0, 5_9 -> 5, 95+ -> 95, ALL -> 999."""
    m = re.match(r"(\d+)", str(band))
    return int(m.group(1)) if m else 999


def clean_postcode(pc) -> str | None:
    """'bs50ua' or 'BS5  0UA' -> 'BS5 0UA'."""
    if not isinstance(pc, str) or not pc.strip():
        return None
    pc = re.sub(r"\s+", "", pc).upper()
    return pc[:-3] + " " + pc[-3:] if len(pc) > 3 else pc


def summarise_practices(df: pd.DataFrame, label: str, edition: date) -> pd.DataFrame:
    """Every practice's total list size and postcode for this edition, plus (from the sex x
    age band rows) how many are under 15 and 65 and over, and the total of everyone's age
    for working out an average. Ages are estimated as the middle of each 5-year band
    (0-4 counts as 2.5, 5-9 as 7.5 ... and 95+ as 97.5)."""
    sex, band = df["SEX"].str.strip().str.upper(), df["AGE_GROUP_5"].str.strip().str.upper()
    n = pd.to_numeric(df["NUMBER_OF_PATIENTS"])
    code = df["ORG_CODE"].str.strip().str.upper()

    # The ALL / ALL rows: list size and postcode
    total = (sex == "ALL") & (band == "ALL")
    if total.sum() != code.nunique():
        raise SystemExit(f"{label}: {code.nunique():,} practices but {total.sum():,} 'ALL / ALL' list-size rows. "
                         "NHS England may have changed how totals are written.")
    out = pd.DataFrame({
        "EXTRACT_DATE": snapshot_date(df[total], edition, quiet=True),
        "GP_CODE": code[total],
        "POSTCODE": df.loc[total, "POSTCODE"].map(clean_postcode) if "POSTCODE" in df else None,
        "LIST_SIZE": n[total],
        "EDITION": label,
    })

    # The sex x age band rows, added up per practice (they always add up to the list size:
    # checked for all 385,670 practice-months, Oct 2021 to Oct 2026)
    in_band = (sex != "ALL") & (band != "ALL")
    first_age = band.map(age_order)                         # "65_69" -> 65, "95+" -> 95
    cols = {"GP_CODE": code,
            "UNDER_15": n.where(first_age < 15, 0), "AGED_65_PLUS": n.where(first_age >= 65, 0),
            "AGE_SUM": n * (first_age + 2.5)}
    # ...and by sex x broad age group, with an age total per sex (for the benchmark's filters)
    for s in SEXES:
        for g, lo, hi in BROAD_AGES:
            cols[f"{s}_{g}"] = n.where((sex == s) & (first_age >= lo) & (first_age <= hi), 0)
        cols[f"AGE_SUM_{s}"] = (n * (first_age + 2.5)).where(sex == s, 0)
    bands = pd.DataFrame(cols)[in_band].groupby("GP_CODE").sum()
    return out.merge(bands, left_on="GP_CODE", right_index=True, how="left")


# SECTION 5: The practice lookup
# Each edition's mapping file names every practice and gives its PCN and ICB. Editions
# before July 2022 have STPs and CCGs instead of ICBs, so a practice's ICB comes from the
# latest edition that has one.

def read_csv_any(path: Path) -> pd.DataFrame:
    """A plain CSV, or the CSV inside a zip, with capital column names."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            name = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            with zf.open(name) as fh:
                df = pd.read_csv(io.TextIOWrapper(fh, encoding="utf-8-sig"), dtype=str)
    else:
        df = pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    df.columns = [c.strip().upper() for c in df.columns]
    return df


def practice_lookup() -> pd.DataFrame:
    """Every practice's latest name and PCN, and its latest ICB."""
    frames = []
    for p in sorted(MAP_DIR.glob("*")) if MAP_DIR.exists() else []:
        edition = edition_month(p)
        if edition is None or p.suffix.lower() not in (".zip", ".csv"):
            continue
        m = read_csv_any(p)
        if "PRACTICE_CODE" not in m.columns:
            print(f"Note: skipping {p.name} (no PRACTICE_CODE column)")
            continue
        m = m.rename(columns={"PRACTICE_CODE": "GP_CODE", "PRACTICE_NAME": "GP_NAME"})
        m = m.reindex(columns=LOOKUP_COLS[:-1])
        m["GP_CODE"] = m["GP_CODE"].str.strip().str.upper()
        m["EDITION"] = pd.Timestamp(edition)
        frames.append(m)
    if not frames:
        raise SystemExit(f"No mapping files in {MAP_DIR}. Run step1_download.py first.")
    m = pd.concat(frames, ignore_index=True).sort_values("EDITION")
    latest = m.groupby("GP_CODE").last()             # .last() skips blanks, so the ICB is
    out = latest.reset_index()                        # the latest edition that had one
    out["EDITION"] = m.groupby("GP_CODE")["EDITION"].max().reindex(out["GP_CODE"]).dt.strftime("%Y-%m-%d").values
    return out[LOOKUP_COLS].sort_values("GP_CODE")


# SECTION 6: The main job
# Read each file, tidy it, then save the two datasets (one snapshot per practice and month).

def run() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    totals_all = []
    for edition, path in files_newest_first():
        label = month_slug(edition)   # e.g. "october-2026"
        print(f"Edition {label} ({path.name})")
        everyone_rows = read_file(path)
        if not everyone_rows.empty:
            totals_all.append(summarise_practices(everyone_rows, label, edition))

    # Every practice: one row per practice and date (list size, postcode and the age summary)
    everyone = (pd.concat(totals_all, ignore_index=True).sort_values("EDITION")
                .drop_duplicates(["GP_CODE", "EXTRACT_DATE"], keep="last")
                .sort_values(["EXTRACT_DATE", "GP_CODE"]))
    out_all = OUT_DIR / "all_practices_list_size.csv"
    everyone[LIST_COLS].to_csv(out_all, index=False, date_format="%Y-%m-%d")
    print(f"Saved list sizes for {everyone.GP_CODE.nunique():,} practices to {out_all}")

    # Every practice's name, PCN and ICB
    lookup = practice_lookup()
    lookup.to_csv(LOOKUP_CSV, index=False)
    print(f"Saved names, PCNs and ICBs for {len(lookup):,} practices to {LOOKUP_CSV}")

    print("\nNext: run step3_make_benchmark_bundle.py")


# SECTION 7: Command-line options

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.parse_args()
    run()


if __name__ == "__main__":
    main()

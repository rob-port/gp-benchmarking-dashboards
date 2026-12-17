"""
Step 2: read the yearly QOF zips into tidy files, with the same column names every year
Author: Rob Porteous
Date: 17/12/2026
reads:  data/qof/raw/<year>_*.zip   (from step1_download.py)
output: data/qof/processed/achievement.csv.gz   one row per year, practice and indicator:
                                                 ACHIEVED_POINTS, NUMERATOR, DENOMINATOR, PCAS, REGISTER
        data/qof/processed/prevalence.csv.gz    one row per year, practice and condition (GROUP_CODE):
                                                 REGISTER, PATIENT_LIST_TYPE, LIST_SIZE
        data/qof/processed/indicators.csv       each year's indicators: points available, clinical
                                                 area (group), domain, description
        data/qof/processed/practices.csv        each year's practices: name and ICB

Description:
1. Every zip holds an achievement file (one per NHS region from 2022-23), a prevalence file, an
   indicator list and a practice list with each practice's ICB (its STP before 2021-22, which
   has the same codes, e.g. QUY for Bristol, North Somerset and South Gloucestershire).
2. NHS England has renamed some columns over the years (e.g. REGISTER -> REGISTER_SIZE,
   PATIENT_LIST_SIZE -> PRACTICE_LIST_SIZE). COLUMNS lists the names used for each one, as
   Bennett Institute's QOF pipeline does (https://github.com/bennettoxford/qof, MIT licence).
   A file without one of them stops this step with an error, rather than giving wrong figures.
3. Indicator descriptions are only in the files from 2024-25. Earlier years use the newest
   description given for the same indicator code (blank if the code was retired before then).
Takes about a minute.

Next: step3_make_bundle.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import io
import re
import sys
import zipfile
from pathlib import Path

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "qof" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "qof" / "processed"

sys.path.insert(0, str(PROJECT_ROOT))
from common import settings

# Each file: the start of its name in the zip, and {our column name: the names NHS England has used}
FILES = {
    "achievement": ("ACHIEVEMENT_", {
        "PRACTICE_CODE": ["PRACTICE_CODE"], "INDICATOR_CODE": ["INDICATOR_CODE"],
        "MEASURE": ["MEASURE"], "VALUE": ["VALUE"]}),
    "prevalence": ("PREVALENCE_", {
        "PRACTICE_CODE": ["PRACTICE_CODE"], "GROUP_CODE": ["GROUP_CODE"],
        "REGISTER": ["REGISTER", "REGISTER_SIZE"], "PATIENT_LIST_TYPE": ["PATIENT_LIST_TYPE"],
        "LIST_SIZE": ["PRACTICE_LIST_SIZE", "PATIENT_LIST_SIZE"]}),
    "indicators": ("MAPPING_INDICATORS_", {
        "INDICATOR_CODE": ["INDICATOR_CODE"], "DESCRIPTION": ["INDICATOR_DESCRIPTION", None],
        "POINTS": ["INDICATOR_POINT_VALUE"], "GROUP_CODE": ["GROUP_CODE"],
        "GROUP_DESCRIPTION": ["GROUP_DESCRIPTION"], "DOMAIN_CODE": ["DOMAIN_CODE"],
        "DOMAIN_DESCRIPTION": ["DOMAIN_DESCRIPTION"], "PATIENT_LIST_TYPE": ["PATIENT_LIST_TYPE"]}),
    "practices": ("MAPPING_NHS_GEOGRAPHIES_", {
        "PRACTICE_CODE": ["PRACTICE_CODE"], "PRACTICE_NAME": ["PRACTICE_NAME"],
        "ICB_CODE": ["ICB_ODS_CODE", "STP_ODS_CODE"], "ICB_NAME": ["ICB_NAME", "STP_NAME"]}),
}
# The achievement file's MEASURE values (each becomes a column)
MEASURES = ["ACHIEVED_POINTS", "NUMERATOR", "DENOMINATOR", "PCAS", "REGISTER"]
# MEASURE values the dashboard doesn't use (anything else stops this step with an error)
UNUSED_MEASURES = {"NEWLY_DIAGNOSED"}   # depression: newly diagnosed patients, from 2023-24


# SECTION 2: Reading one year

def read_csv(z: zipfile.ZipFile, name: str) -> pd.DataFrame:
    """A CSV from a zip, as text columns. Some files are UTF-8 and some Windows-1252 (e.g. a dash in a name)."""
    raw = z.read(name)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False, na_values=[""])
    df.columns = [c.strip().upper() for c in df.columns]
    return df


def read_kind(z: zipfile.ZipFile, year: str, kind: str) -> pd.DataFrame:
    """One kind of file for a year (several achievement files are added together), with our column names."""
    prefix, columns = FILES[kind]
    names = [n for n in z.namelist() if Path(n).name.upper().startswith(prefix)]
    if not names:
        raise SystemExit(f"{year}: no {prefix}*.csv in {z.filename}. Has NHS England changed the file names?")
    parts = []
    for n in names:
        df = read_csv(z, n)
        out = {}
        for col, aliases in columns.items():
            found = next((a for a in aliases if a in df.columns), None)
            if found is None and None not in aliases:
                raise SystemExit(f"{year}: {Path(n).name} has none of the columns {aliases} (it has {list(df.columns)})")
            out[col] = df[found].str.strip() if found else pd.Series(pd.NA, index=df.index, dtype="object")
        parts.append(pd.DataFrame(out))
    df = pd.concat(parts, ignore_index=True)
    df.insert(0, "YEAR", year)
    return df


def read_year(path: Path, year: str) -> dict[str, pd.DataFrame]:
    with zipfile.ZipFile(path) as z:
        got = {kind: read_kind(z, year, kind) for kind in FILES}
    a = got["achievement"]
    a["MEASURE"] = a["MEASURE"].str.upper()
    unknown = set(a["MEASURE"]) - set(MEASURES) - UNUSED_MEASURES
    if unknown:
        raise SystemExit(f"{year}: unexpected achievement measures {sorted(unknown)} (expected {MEASURES})")
    a = a[a["MEASURE"].isin(MEASURES)].copy()
    a["VALUE"] = pd.to_numeric(a["VALUE"], errors="raise")
    wide = a.pivot_table(index=["YEAR", "PRACTICE_CODE", "INDICATOR_CODE"], columns="MEASURE", values="VALUE",
                         aggfunc="sum").reindex(columns=MEASURES).reset_index()
    wide.columns.name = None
    got["achievement"] = wide
    p = got["prevalence"]
    for c in ["REGISTER", "LIST_SIZE"]:
        p[c] = pd.to_numeric(p[c], errors="raise")
    got["indicators"]["POINTS"] = pd.to_numeric(got["indicators"]["POINTS"], errors="raise")
    for df in got.values():
        for c in ["PRACTICE_CODE", "INDICATOR_CODE", "GROUP_CODE", "ICB_CODE"]:
            if c in df:
                df[c] = df[c].str.upper()
    print(f"  {year}: {wide['PRACTICE_CODE'].nunique():,} practices, {wide['INDICATOR_CODE'].nunique()} indicators, "
          f"{p['GROUP_CODE'].nunique()} registers")
    return got


# SECTION 3: All years

def zips() -> list[tuple[str, Path]]:
    """(year, zip) for each year from settings.QOF_SINCE, oldest first."""
    out = []
    for path in sorted(RAW_DIR.glob("*.zip")):
        m = re.match(r"(\d{4}-\d{2})_", path.name)
        if m and m.group(1) >= settings.QOF_SINCE:
            out.append((m.group(1), path))
    return out


def main():
    found = zips()
    if not found:
        raise SystemExit(f"No QOF zips in {RAW_DIR}. Run step1_download.py first.")
    print(f"Reading {len(found)} years from {RAW_DIR}")
    years = [read_year(path, year) for year, path in found]
    out = {kind: pd.concat([y[kind] for y in years], ignore_index=True) for kind in FILES}

    # Descriptions: each code's newest one, for the years without them
    ind = out["indicators"]
    newest = ind.dropna(subset=["DESCRIPTION"]).sort_values("YEAR").groupby("INDICATOR_CODE")["DESCRIPTION"].last()
    ind["DESCRIPTION"] = ind["DESCRIPTION"].fillna(ind["INDICATOR_CODE"].map(newest))
    # Indicators with figures but not in that year's list would have no points or clinical area
    a = out["achievement"]
    listed = set(zip(ind["YEAR"], ind["INDICATOR_CODE"]))
    extra = a[[(y, c) not in listed for y, c in zip(a["YEAR"], a["INDICATOR_CODE"])]]
    if len(extra):
        print("Note: left out indicators that aren't in their year's indicator list: "
              + ", ".join(sorted({f"{c} ({y})" for y, c in zip(extra['YEAR'], extra['INDICATOR_CODE'])})))
        out["achievement"] = a.drop(extra.index)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for kind, df in out.items():
        path = OUT_DIR / (f"{kind}.csv.gz" if kind in ("achievement", "prevalence") else f"{kind}.csv")
        df.to_csv(path, index=False)
        print(f"Saved {len(df):,} rows to {path}")
    print("Next: run step3_make_bundle.py")


if __name__ == "__main__":
    main()

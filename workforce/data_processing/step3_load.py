"""
Step 3: read the monthly workforce files into tidy, long-format tables
Author: Rob Porteous
Date: 26/11/2026
inputs: --keep-zeros (keep the role rows that are 0; off by default to keep the file small)
        --practices <codes> (the practices whose figures are printed at the end; see subjects.py)
reads:  data/workforce/raw/practice/*   practice-level zips from step 1, or the "Detailed" CSV
                                        saved straight from the zip
        data/workforce/raw/pcn/*.zip    PCN-level individual records from step 1
output: data/workforce/processed/
          practice_month.csv.gz   one row per practice per month: geography, registered
                                  patients (total and by sex x age band) and the four
                                  data-quality flags (raw wording, plus a simple level)
          staff_long.csv.gz       one row per practice x month x staff group x role x
                                  measure (HC or FTE). LEVEL says what the row is:
                                    total       the staff group total (TOTAL_GP, TOTAL_NURSES ...)
                                    definition  one of the overlapping GP definitions (EXTGL ...)
                                    role        a role; roles add up to their group's total
          pcn_staff.csv.gz        PCN-employed staff (mostly ARRS roles), FTE and headcount
                                  per PCN x month x staff group x role

Description:
The NHS file is wide: 811 columns per practice. This script turns it into a long table so
that months, roles and measures can be filtered and added up the same way, and so that
other sources (e.g. One Care's own figures) can be added later in the same shape.
1. Finds one file per month (the month comes from the file name).
2. Reads the "Detailed" practice CSV (UTF-8 with a BOM).
3. Keeps each role's TOTAL_<ROLE>_<HC|FTE> column (not the sex, age or country breakdowns)
   and labels it with its staff group, role name and category from workforce/role_mapping.xlsx
   (read by config.py).
4. Checks the roles' FTE adds up to their totals and says so if it doesn't. (Headcount
   doesn't add up across roles - one person can hold two - so never sum HC over roles.)
5. Blank staff figures (a practice that sent no data for a staff group) are left out, never
   turned into zeros; the quality flag in practice_month says why they're missing.

Use from other scripts:
    from step3_load import load_processed
    practices, staff, pcn = load_processed()

Next: step4_make_bundle.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import config as C
import subjects

SCRIPT_DIR = Path(__file__).resolve().parent
WORKFORCE_DIR = SCRIPT_DIR.parent
DATA_DIR = WORKFORCE_DIR.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
RAW_PRACTICE = DATA_DIR / "raw" / "practice"
RAW_PCN = DATA_DIR / "raw" / "pcn"
PROCESSED = DATA_DIR / "processed"

sys.path.insert(0, str(WORKFORCE_DIR.parent))   # so the shared helpers in common/ can be imported
from common.months import MONTH_NAMES
GEOG_COLS = ["PRAC_CODE", "PRAC_NAME", "PCN_CODE", "PCN_NAME", "SUB_ICB_CODE", "SUB_ICB_NAME",
             "ICB_CODE", "ICB_NAME", "REGION_CODE", "REGION_NAME"]
SOURCE_COLS = [g["source"] for g in C.STAFF_GROUPS.values()]
STAFF_COL = re.compile(r"^TOTAL_(?P<stem>.+)_(?P<measure>HC|FTE)$")
# Breakdown columns that also start TOTAL_ and end _HC/_FTE but aren't roles
NOT_A_ROLE = re.compile(r"_(HC|FTE)_|_COQ_|^TOTAL_(MALE|FEMALE|UNKNOWN_GENDER|PATIENTS)")

# The PCN file's staff groups, matched to ours
PCN_GROUPS = {"Other GPs": "GP", "Other Nurses": "Nurse", "Other Direct Patient Care staff": "DPC",
              "Other Admin/Non-clinical staff": "Admin", "Directors": "Admin"}


# SECTION 2: Finding the files and their months

def month_from_name(name: str) -> date | None:
    """'GPWPracticeCSV.102026.zip' or '... October 2026 Practice Level ...' -> 1 Oct 2026."""
    m = re.search(r"CSV\.(\d{2})(\d{4})", name, re.I)
    if m:
        return date(int(m.group(2)), int(m.group(1)), 1)
    m = re.search(r"(" + "|".join(MONTH_NAMES) + r")\s+(\d{4})", name, re.I)
    if m:
        return date(int(m.group(2)), MONTH_NAMES[m.group(1).lower()], 1)
    return None


def files_by_month(folder: Path, suffixes=(".zip", ".csv")) -> dict[date, Path]:
    """One file per month. If a month has a zip and a CSV, the zip (as published) wins."""
    found: dict[date, Path] = {}
    if not folder.exists():
        return found
    for p in sorted(folder.iterdir()):
        if p.suffix.lower() not in suffixes:
            continue
        m = month_from_name(p.name)
        if m is None:
            print(f"Note: skipping {p.name} (can't tell its month from the name)")
            continue
        if m in found and found[m].suffix.lower() == ".zip":
            continue
        found[m] = p
    return dict(sorted(found.items()))


def open_csv(path: Path, want: re.Pattern) -> pd.DataFrame:
    """Read a CSV, or the CSV inside a zip whose name matches `want`."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".csv") and want.search(n)]
            if len(names) != 1:
                raise SystemExit(f"Expected one matching CSV in {path.name}, found {names}")
            raw = zf.read(names[0])
    else:
        raw = path.read_bytes()
    # Recent files are UTF-8 with a BOM; some older ones are Windows-1252 (e.g. an en dash as 0x96)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    return pd.read_csv(io.StringIO(text), low_memory=False)


# SECTION 3: Turning one month's practice file into tidy tables

def role_lookup(stem: str) -> tuple[str, str, str, str]:
    """stem -> (staff group, role name, category, level)."""
    for group, g in C.STAFF_GROUPS.items():
        if stem == g["total"]:
            return group, f"All {group.lower()} staff" if group != "GP" else C.GP_DEFINITIONS["GP"], "Total", "total"
    if stem in C.GP_DEFINITIONS:
        return "GP", C.GP_DEFINITIONS[stem], "GP definition", "definition"
    if stem in C.ROLES:
        group, name, cat = C.ROLES[stem]
        return group, name, cat, "role"
    # A role the config doesn't know yet (the NHS adds roles now and then): guess its group
    for group, g in C.STAFF_GROUPS.items():
        if stem.startswith(g["prefix"]):
            return group, stem, "Not yet grouped", "role"
    return "Unknown", stem, "Not yet grouped", "role"


def tidy_month(wide: pd.DataFrame, month: date, keep_zeros: bool = False) -> tuple[pd.DataFrame, pd.DataFrame]:
    wide = wide.copy()
    wide.columns = [c.strip().upper() for c in wide.columns]
    wide["PRAC_CODE"] = wide["PRAC_CODE"].astype(str).str.strip().str.upper()
    if wide["PRAC_CODE"].duplicated().any():
        raise SystemExit(f"{month:%b %Y}: some practices appear more than once")

    # 3a. The practice table
    patient_cols = [c for c in wide.columns if c == "TOTAL_PATIENTS" or "_PATIENTS_" in c
                    or c in ("TOTAL_MALE", "TOTAL_FEMALE", "TOTAL_UNKNOWN_GENDER")]
    prac = wide[[c for c in GEOG_COLS if c in wide.columns] + patient_cols +
                [c for c in SOURCE_COLS if c in wide.columns]].copy()
    # The data-quality flags decide which practices are compared, so a missing flag column or
    # new wording stops the run rather than quietly dropping practices
    missing = [c for c in ["PRAC_CODE", "ICB_CODE", "TOTAL_PATIENTS", *SOURCE_COLS] if c not in wide.columns]
    if missing:
        raise SystemExit(f"{month:%b %Y}: columns missing: {missing}. NHS England may have changed the file layout.")
    for c in SOURCE_COLS:
        raw = prac[c].astype("string").str.replace("–", "-", regex=False).str.strip()
        prac[c] = raw
        prac[c.replace("_SOURCE", "_QUALITY")] = raw.map(C.SOURCE_LEVELS).fillna("unknown")
        unknown = raw[raw.notna() & ~raw.isin(list(C.SOURCE_LEVELS))].unique()
        if len(unknown):
            raise SystemExit(f"{month:%b %Y} {c} has wording not in config.SOURCE_LEVELS: {list(unknown)}. "
                             "Add it to SOURCE_LEVELS in workforce/data_processing/config.py.")
    # Which headline totals NHS England left blank (no figure), so practice_table keeps them blank
    # rather than 0: the staff table below leaves out blanks and zeros alike
    for stem in C.HEADLINE_FTE:
        col = f"TOTAL_{stem}_FTE"
        if col in wide.columns:
            prac[f"BLANK_{stem}_FTE"] = pd.to_numeric(wide[col].astype("string").str.strip(), errors="coerce").isna()
    prac.insert(0, "MONTH", month.isoformat())

    # 3b. The staff table (role-level columns only)
    staff_cols = [c for c in wide.columns if STAFF_COL.match(c) and not NOT_A_ROLE.search(c)]
    long = wide[["PRAC_CODE"] + staff_cols].melt(id_vars="PRAC_CODE", var_name="COL", value_name="VALUE")
    text = long["VALUE"].astype("string").str.strip()
    long["VALUE"] = pd.to_numeric(text, errors="coerce")
    odd = text[long["VALUE"].isna() & text.notna() & text.ne("")]
    if len(odd):   # e.g. "*" if NHS England ever suppresses small numbers: left out, like blanks
        print(f"Note: {month:%b %Y}: {len(odd):,} staff figures weren't numbers and were left out "
              f"(values: {sorted(odd.unique())[:10]})")
    long = long[long["VALUE"].notna()]                     # blank = no data, never zero
    if not keep_zeros:
        long = long[long["VALUE"] != 0]
    parts = long["COL"].str.extract(STAFF_COL)
    long["MEASURE"] = parts["measure"]
    long["ROLE_STEM"] = parts["stem"]
    info = {s: role_lookup(s) for s in long["ROLE_STEM"].unique()}
    long["STAFF_GROUP"] = long["ROLE_STEM"].map(lambda s: info[s][0])
    long["ROLE"] = long["ROLE_STEM"].map(lambda s: info[s][1])
    long["CATEGORY"] = long["ROLE_STEM"].map(lambda s: info[s][2])
    long["LEVEL"] = long["ROLE_STEM"].map(lambda s: info[s][3])
    new = sorted({s for s, i in info.items() if i[2] == "Not yet grouped"})
    if new:
        print(f"Note: {month:%b %Y} has roles not in role_mapping.xlsx yet (labelled 'Not yet grouped'): {new}")
    long.insert(0, "MONTH", month.isoformat())
    long = long[["MONTH", "PRAC_CODE", "STAFF_GROUP", "LEVEL", "CATEGORY", "ROLE_STEM", "ROLE", "MEASURE", "VALUE"]]

    check_adds_up(wide, month)
    return prac.reset_index(drop=True), long.reset_index(drop=True)


def check_adds_up(wide: pd.DataFrame, month: date) -> None:
    """FTE: roles should add up to their group total, and GP roles to TOTAL_GP and TOTAL_GP_EXTGL.
    Headcount isn't checked: it isn't additive, because one person can hold two roles (the
    totals count each person once), so never add HC across roles."""
    def col(stem, m):
        c = f"TOTAL_{stem}_{m}"
        return wide[c] if c in wide.columns else 0

    for m in ("FTE",):
        tests = []
        for group, g in C.STAFF_GROUPS.items():
            stems = [s for s in (STAFF_COL.match(c).group("stem") for c in wide.columns
                                 if STAFF_COL.match(c) and not NOT_A_ROLE.search(c) and c.endswith(f"_{m}"))
                     if s.startswith(g["prefix"]) and s not in C.GP_DEFINITIONS]
            tests.append((f"{group} roles = TOTAL_{g['total']}", stems, g["total"]))
        extgl = ["GP_SEN_PTNR", "GP_PTNR_PROV", "GP_SAL_BY_PRAC", "GP_SAL_BY_OTH", "GP_RET"]
        tests.append(("partners + salaried + retainers = TOTAL_GP_EXTGL", extgl, "GP_EXTGL"))
        for label, stems, total in tests:
            tot = pd.to_numeric(col(total, m), errors="coerce")
            parts = sum(pd.to_numeric(col(s, m), errors="coerce").fillna(0) for s in stems)
            off = ((parts - tot).abs() > 0.01) & tot.notna()
            if off.any():
                print(f"Note: {month:%b %Y} {m}: {label} doesn't hold for {int(off.sum())} practices")


# SECTION 4: PCN-level staff

def read_pcn_month(path: Path, month: date) -> pd.DataFrame:
    d = open_csv(path, re.compile(r"Individual", re.I))
    d.columns = [c.strip().upper() for c in d.columns]
    d["STAFF_GROUP_NHS"] = d["STAFF_GROUP"]
    d["STAFF_GROUP"] = d["STAFF_GROUP_NHS"].map(PCN_GROUPS).fillna("Unknown")
    cats = [pcn_role_category(g, r) for g, r in zip(d["STAFF_GROUP_NHS"], d["DETAILED_STAFF_ROLE"])]
    d["DPC_CATEGORY"] = np.where(d["STAFF_GROUP"] == "DPC", cats, "")
    new = sorted(d.loc[(d["STAFF_GROUP"] == "DPC") & (d["DPC_CATEGORY"] == "Not yet grouped"), "DETAILED_STAFF_ROLE"].unique())
    if new:
        print(f"Note: {month:%b %Y} PCN file has roles not in role_mapping.xlsx (labelled 'Not yet grouped'): {new}")
    keys = ["PCN_CODE", "PCN_NAME", "ICB_CODE", "ICB_NAME", "DATA_SOURCE", "STAFF_GROUP", "STAFF_GROUP_NHS",
            "STAFF_ROLE", "DETAILED_STAFF_ROLE", "DPC_CATEGORY"]
    keys = [k for k in keys if k in d.columns]
    out = (d.groupby(keys, dropna=False)
             .agg(FTE=("FTE", "sum"), HC=("UNIQUE_IDENTIFIER", "nunique")).reset_index())
    out.insert(0, "MONTH", month.isoformat())
    return out


# The PCN file uses role names, not column stems. Each direct patient care role name is given a
# category in the "PCN roles" sheet of workforce/role_mapping.xlsx (exact match on the NHS
# staff group and role name), so the
# PCN's staff can be added to the practices' in the same categories.

def pcn_role_category(nhs_group, role) -> str:
    return C.PCN_DPC_CATEGORIES.get((str(nhs_group).strip(), str(role).strip()), "Not yet grouped")


# SECTION 5: Loading everything

def build(keep_zeros: bool = False) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    files = files_by_month(RAW_PRACTICE)
    if not files:
        raise SystemExit(f"No practice-level files in {RAW_PRACTICE}. Run step1_download.py first.")
    pracs, staff = [], []
    for month, path in files.items():
        p, s = tidy_month(open_csv(path, re.compile(r"Detailed", re.I)), month, keep_zeros)
        print(f"  {month:%b %Y}: {len(p):,} practices, {p['TOTAL_PATIENTS'].sum():,.0f} patients  ({path.name})")
        pracs.append(p)
        staff.append(s)
    pcn = []
    for month, path in files_by_month(RAW_PCN, (".zip",)).items():
        pcn.append(read_pcn_month(path, month))
    pcn = pd.concat(pcn, ignore_index=True) if pcn else pd.DataFrame()
    if pcn.empty:
        print("Note: no PCN-level files found, so there's no PCN-employed staff table")
    else:
        print(f"  PCN-level staff: {pcn['MONTH'].nunique()} months, {pcn['PCN_CODE'].nunique():,} PCNs")
    return pd.concat(pracs, ignore_index=True), pd.concat(staff, ignore_index=True), pcn


def load_processed() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Read this step's saved tables (run step 3 first)."""
    f = {n: PROCESSED / f"{n}.csv.gz" for n in ("practice_month", "staff_long", "pcn_staff")}
    if not f["practice_month"].exists():
        raise SystemExit(f"Couldn't find {f['practice_month']}. Run step3_load.py first.")
    prac = pd.read_csv(f["practice_month"], dtype={"PRAC_CODE": str})
    staff = pd.read_csv(f["staff_long"], dtype={"PRAC_CODE": str})
    pcn = pd.read_csv(f["pcn_staff"]) if f["pcn_staff"].exists() else pd.DataFrame()
    return prac, staff, pcn


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--keep-zeros", action="store_true", help="keep role rows that are 0")
    subjects.add_arguments(p)
    a = p.parse_args()
    prac, staff, pcn = build(a.keep_zeros)
    PROCESSED.mkdir(parents=True, exist_ok=True)
    prac.to_csv(PROCESSED / "practice_month.csv.gz", index=False)
    staff.to_csv(PROCESSED / "staff_long.csv.gz", index=False)
    if not pcn.empty:
        pcn.to_csv(PROCESSED / "pcn_staff.csv.gz", index=False)
    print(f"Saved {len(prac):,} practice-months and {len(staff):,} staff rows to {PROCESSED}")

    # Quick sense check: our practices' headline figures in the latest month
    subjects.choose_from(a)
    latest = prac["MONTH"].max()
    s = staff[(staff["MONTH"] == latest) & (staff["MEASURE"] == "FTE") & staff["PRAC_CODE"].isin(C.PRACTICES)
              & staff["ROLE_STEM"].isin(["GP_EXTGL", "NURSES", "DPC", "ADMIN"])]
    print(f"\n{latest[:7]} FTE for our practices:")
    print(s.pivot_table(index="PRAC_CODE", columns="ROLE_STEM", values="VALUE").round(1).to_string())
    print("Next: run workforce/data_processing/step4_make_bundle.py")


if __name__ == "__main__":
    main()

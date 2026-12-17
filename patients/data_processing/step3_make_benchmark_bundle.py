"""
Step 3: make the "dashboard ready" data bundle for the patients benchmarking dashboard
Author: Rob Porteous
Date: 4/11/2026
inputs: --practice <practice_code> --choices <practice codes for the page's drop-down>
reads:  data/patients/processed/all_practices_list_size.csv       (from step2_read_files.py)
        data/patients/processed/practice_lookup.csv               (each practice's name and ICB; step 2)
output: data/patients/cleaned/patients_benchmark_bundle.json
        with --web instead: data/patients/web/ (national.json, and icb/<SITE_ICB>.json for the filters)

Description:
Everything the patients benchmarking page needs to compare one practice's registered list
with every practice in England and every practice in its ICB, month by month:
    change in list size (number and %), % aged 65 and over, % aged under 15,
    average age (estimated from the 5-year age bands)
1. Lines up every practice's monthly list size, patients under 15, patients 65 and over,
   and age total, as month x practice grids of whole numbers (so the page's percentages
   are exact).
2. Takes each practice's name and ICB from step 2's practice lookup (made from the
   publication's mapping files) and finds the ICB group and the practices for the drop-down.
3. Adds, for the ICB's practices only, the counts by sex x broad age group that make the
   page's "Which patients" filters work.
4. Saves it all as one bundle (JSON). The page works out the changes over whatever
   period is chosen, the shares, medians and ranks.
With --web, writes the website's data instead (see common/web_data.py): the same grids for
every practice (for the England comparison), each practice's ICB, and the filters' breakdown
for the practices in settings.SITE_ICB, the only ones the site lets you pick.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up
# Libraries, folders, which practices the page is about, and the one fairness rule.

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
LIST_SIZES = PROJECT_ROOT / "data" / "patients" / "processed" / "all_practices_list_size.csv"
LOOKUP_CSV = PROJECT_ROOT / "data" / "patients" / "processed" / "practice_lookup.csv"
OUT_DIR = PROJECT_ROOT / "data" / "patients" / "cleaned"
RAW_DIR = PROJECT_ROOT / "data" / "patients" / "raw"   # published.json: publication dates (step 1)

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.dashboard import data_dates
from common.months import month_slug
from common.practices import dropdown_choices, nice_name, short_icb
from common.web_data import WebWriter, file_key, site_practices

# The practice the page opens on, and the practices in the page's Practice drop-down (same
# ICB), unless given with --practice and --choices. Set in common/settings.py.
DEFAULT_PRACTICE = settings.PRACTICES[0]
PRACTICE_CHOICES = settings.PRACTICES

# Practice-months with fewer registered patients than this are left out of the comparisons
# (for a change, the list must be at least this big at both ends of the period)
MIN_LIST = 1_000

COUNT_COLS = ["LIST_SIZE", "UNDER_15", "AGED_65_PLUS", "AGE_SUM"]
# The filters' breakdown (from step 2), in this order: sex x broad age group, then age total per sex
FILTER_SEXES = ["Female", "Male"]
FILTER_AGES = ["0–14", "15–24", "25–44", "45–64", "65+"]
FILTER_COLS = ([f"{s}_{g}" for s in ["FEMALE", "MALE"] for g in ["0_14", "15_24", "25_44", "45_64", "65_PLUS"]]
               + ["AGE_SUM_FEMALE", "AGE_SUM_MALE"])


# SECTION 2: Making the bundle

def num(v):
    """A count for the page: whole numbers as ints (the age totals can end in .5)."""
    return int(v) if float(v).is_integer() else float(v)


def load():
    """3a-3b. Every practice's monthly figures, the months they cover, the practices in code
    order (the page refers to practices by these numbers) and each one's name and latest ICB,
    from the mapping files. Practices without an ICB (e.g. closed before ICBs started in July
    2022) are only in the England group."""
    L = pd.read_csv(LIST_SIZES, dtype={"GP_CODE": str})
    L["GP_CODE"] = L["GP_CODE"].str.upper()
    L["MONTH"] = pd.to_datetime(L["EXTRACT_DATE"]).dt.strftime("%Y-%m-%d")
    months = [d.strftime("%Y-%m-%d") for d in pd.date_range(L["MONTH"].min(), L["MONTH"].max(), freq="MS")]
    codes = sorted(L["GP_CODE"].unique())
    idx = {c: i for i, c in enumerate(codes)}
    a = pd.read_csv(LOOKUP_CSV, dtype=str, usecols=["GP_CODE", "GP_NAME", "ICB_CODE", "ICB_NAME"])
    a = a.assign(GP_CODE=a["GP_CODE"].str.upper()).set_index("GP_CODE")
    a["GP_NAME"] = a["GP_NAME"].fillna(pd.Series(a.index, index=a.index))
    return L, months, codes, idx, a


def grids(L, months, codes) -> dict:
    """3c. Month x practice grids of the counts (blank where a practice has no figure that month):
    list size, patients under 15, patients 65 and over, and the age total for the average age."""
    def grid(col):
        w = L.pivot_table(index="MONTH", columns="GP_CODE", values=col, aggfunc="first").reindex(index=months, columns=codes)
        return [[None if pd.isna(v) else num(v) for v in row] for row in w.to_numpy()]
    return {"list": grid("LIST_SIZE"), "under15": grid("UNDER_15"), "over65": grid("AGED_65_PLUS"), "ageSum": grid("AGE_SUM")}


def filter_rows(L, wanted: set[str], months) -> dict[str, list]:
    """3d. The breakdown for the page's sex and age group filters, for the given practices. For
    each practice, one entry per month (None if no figures that month): [10 counts (female
    0-14 ... female 65+, male 0-14 ... male 65+), female age total, male age total]"""
    local = L[L["GP_CODE"].isin(wanted)]
    found = {(c, m): [num(v) for v in vals]
             for c, m, vals in zip(local["GP_CODE"], local["MONTH"], local[FILTER_COLS].to_numpy().tolist())}
    return {c: [found.get((c, m)) for m in months] for c in sorted(set(local["GP_CODE"]))}


def build_bundle(practice: str, wanted: list[str] = PRACTICE_CHOICES) -> dict:
    L, months, codes, idx, a = load()
    if practice not in idx:
        raise SystemExit(f"{practice} isn't in {LIST_SIZES}")
    if practice not in a.index or pd.isna(a.loc[practice, "ICB_CODE"]):
        raise SystemExit(f"{practice} has no ICB in {LOOKUP_CSV}. Check the code, or run step 1 and 2 again.")
    not_mapped = sum(c not in a.index or pd.isna(a.loc[c, "ICB_CODE"]) for c in codes)
    if not_mapped:
        print(f"Note: {not_mapped:,} practices have no ICB in the mapping files, so they're only in the England group")
    my_icb = a.loc[practice, "ICB_CODE"]
    icb = [idx[c] for c in codes if c in a.index and a.loc[c, "ICB_CODE"] == my_icb]
    choices = dropdown_choices(practice, wanted, idx, icb)

    # 3d. The filters' breakdown, for the ICB's practices only (every practice in England
    # would make the page far too big)
    rows = filter_rows(L, {codes[i] for i in icb}, months)
    cube = {"sexes": FILTER_SEXES, "ages": FILTER_AGES,
            "data": {str(i): rows.get(codes[i], [None] * len(months)) for i in icb}}

    print(f"Benchmarks: {len(codes):,} practices in England, {len(icb)} in the ICB; {months[0][:7]} to {months[-1][:7]}")
    return {
        "cube": cube,
        "practice": {"code": practice, "name": nice_name(a.loc[practice, "GP_NAME"]), "icbName": short_icb(a.loc[practice, "ICB_NAME"])},
        "months": months,
        "practices": [[c, nice_name(a.loc[c, "GP_NAME"]) if c in a.index else c] for c in codes],
        "self": idx[practice],
        "choices": choices,
        "icb": icb,
        # whole numbers: list size, patients under 15, patients 65 and over; and the age total
        # for the average age (it can end in .5, since each band's middle age does)
        **grids(L, months, codes),
        "rules": {"minList": MIN_LIST},
        # when the newest edition was published by NHS England, and when this bundle was made
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    }


def write_web() -> None:
    """The website's data (see common/web_data.py):
    national.json   months; practices as [code, name, ICB code or None]; icbs {code: short name};
                    site (the numbers of the practices that can be picked); the four grids, for
                    every practice; the rules; the dates; the filters' sexes and age groups
    icb/<code>.json for settings.SITE_ICB only: the filters' breakdown for each of its practices,
                    {practice number: rows}
    """
    L, months, codes, idx, a = load()
    icb_of = {c: (a.loc[c, "ICB_CODE"] if c in a.index and pd.notna(a.loc[c, "ICB_CODE"]) else None) for c in codes}
    icbs = {k: short_icb(n) for k, n in a.dropna(subset=["ICB_CODE"]).groupby("ICB_CODE")["ICB_NAME"].first().items()
            if k in set(icb_of.values())}
    site = site_practices(codes, icb_of)
    w = WebWriter("patients")
    w.write("national.json", {
        "months": months,
        "practices": [[c, nice_name(a.loc[c, "GP_NAME"]) if c in a.index else c, icb_of[c]] for c in codes],
        "icbs": icbs,
        "site": site,
        **grids(L, months, codes),
        "rules": {"minList": MIN_LIST},
        "filters": {"sexes": FILTER_SEXES, "ages": FILTER_AGES},
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    })
    rows = filter_rows(L, {codes[i] for i in site}, months)
    w.write(f"icb/{file_key(settings.SITE_ICB)}.json",
            {"data": {str(i): rows.get(codes[i], [None] * len(months)) for i in site}})
    print(f"Web data: {len(codes):,} practices in {len(icbs)} ICBs, {len(site)} to pick from in {settings.SITE_ICB}; "
          f"{months[0][:7]} to {months[-1][:7]}")
    w.finish()


# SECTION 3: Command line and saving the bundle

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practice", default=DEFAULT_PRACTICE, help=f"practice code the page opens on (default {DEFAULT_PRACTICE})")
    p.add_argument("--choices", nargs="+", metavar="CODE", default=PRACTICE_CHOICES,
                   help=f"practices for the page's drop-down, in the same ICB (default {' '.join(PRACTICE_CHOICES)})")
    p.add_argument("--web", action="store_true", help="write the website's data files (data/patients/web/) instead of the bundle")
    a = p.parse_args()
    for f, step in [(LIST_SIZES, "patients/data_processing/step2_read_files.py"),
                    (LOOKUP_CSV, "patients/data_processing/step2_read_files.py")]:
        if not f.exists():
            raise SystemExit(f"Couldn't find {f}. Run {step} first.")
    if a.web:
        return write_web()

    bundle = build_bundle(a.practice.strip().upper(), [c.strip().upper() for c in a.choices])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "patients_benchmark_bundle.json"
    out.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {out} ({out.stat().st_size / 1e6:.1f} MB)")
    print("Next: run patients/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

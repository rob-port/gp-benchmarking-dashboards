"""
Step 3: make the "dashboard ready" data bundle for the QOF benchmarking dashboard
Author: Rob Porteous
Date: 17/12/2026
inputs: --practice <practice_code> --choices <practice codes for the page's drop-down>
reads:  data/qof/processed/*   (from step2_read_zips.py)
output: data/qof/cleaned/qof_bundle.json
        with --web instead: data/qof/web/national.json (for settings.SITE_ICB)

Description:
Works out, year by year, how one ICB's practices compare with each other and with every
practice in England on:
    QOF points achieved, as a share of the points available (all of QOF, and each clinical area)
    prevalence: patients on each disease register, as a share of the patients it counts
    each indicator's achievement: patients who met it, as a share of those it applies to
    each indicator's personalised care adjustments (PCAs): patients taken out of it, as a share
    of those it would otherwise apply to
1. Each figure is kept as [numerator, denominator] for the ICB's practices, so the page can
   show the counts and work out the ICB comparison itself.
2. The England comparison is worked out here instead, so the page doesn't need every practice
   in England: for each measure and year, England's percentiles (0 to 100), and for each of the
   ICB's practices how many other practices in England have a lower and a higher figure.
3. A practice is left out of a year (for every measure) if its list is under MIN_LIST patients.
Takes about half a minute. The web data (--web) is the same bundle for settings.SITE_ICB, with
each practice's ICB, for the website's practice picker.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "qof" / "processed"
OUT = PROJECT_ROOT / "data" / "qof" / "cleaned" / "qof_bundle.json"
RAW_DIR = PROJECT_ROOT / "data" / "qof" / "raw"   # published.json: publication dates (step 1)

sys.path.insert(0, str(PROJECT_ROOT))
from common import settings
from common.dashboard import data_dates
from common.practices import dropdown_choices, nice_name, short_icb
from common.web_data import WebWriter

DEFAULT_PRACTICE = settings.PRACTICES[0]
PRACTICE_CHOICES = settings.PRACTICES
# The fairness rule: practices with fewer patients than this are left out of the comparisons
MIN_LIST = 1_000
PERCENTILES = np.linspace(0, 1, 101)


# SECTION 2: Reading the tidy files

def load():
    a = pd.read_csv(PROCESSED_DIR / "achievement.csv.gz", dtype={"PRACTICE_CODE": str, "INDICATOR_CODE": str})
    p = pd.read_csv(PROCESSED_DIR / "prevalence.csv.gz", dtype={"PRACTICE_CODE": str, "GROUP_CODE": str})
    ind = pd.read_csv(PROCESSED_DIR / "indicators.csv", dtype=str, keep_default_na=False, na_values=[""])
    ind["POINTS"] = pd.to_numeric(ind["POINTS"])
    prac = pd.read_csv(PROCESSED_DIR / "practices.csv", dtype=str, keep_default_na=False, na_values=[""])
    return a, p, ind, prac


def newest_name(names: pd.Series) -> str:
    """The newest of a list of names (oldest first), preferring one that isn't in capitals
    (NHS England's 2025-26 files are all in capitals)."""
    names = names.dropna()
    mixed = [n for n in names if not n.isupper()]
    return (mixed or list(names) or [""])[-1]


def list_types(t: str) -> str:
    """'17OV' / '17_999_X' -> 'aged 17 and over'; '30_74' -> 'aged 30 to 74'; 'TOTAL' -> ''."""
    if not isinstance(t, str) or t.upper() == "TOTAL":
        return ""
    m = re.fullmatch(r"0*(\d+)(?:OV|_999_X)", t.upper())
    if m:
        return f"aged {int(m.group(1))} and over"
    m = re.fullmatch(r"0*(\d+)_0*(\d+)(?:_X)?", t.upper())
    if m:
        return f"aged {int(m.group(1))} to {int(m.group(2))}"
    return t


# SECTION 3: The measures, for every practice in England

def measures(a, p, ind, years, codes):
    """{key: (num grid, den grid)}, each a years x practices array (NaN = no figure), for every
    measure, with the fairness rule applied. Keys: 'points', 'points:<area>', 'prev:<group>',
    'ach:<indicator>', 'pca:<indicator>'."""
    yi = {y: k for k, y in enumerate(years)}
    ci = {c: k for k, c in enumerate(codes)}
    shape = (len(years), len(codes))

    # Each practice-year's list size (all patients), for the fairness rule
    total = p[p["PATIENT_LIST_TYPE"].str.upper() == "TOTAL"].groupby(["YEAR", "PRACTICE_CODE"])["LIST_SIZE"].max()
    lists = np.full(shape, np.nan)
    for (y, c), v in total.items():
        lists[yi[y], ci[c]] = v
    ok = lists >= MIN_LIST
    present = np.zeros(shape, dtype=bool)   # in that year's achievement file
    for y, c in a[["YEAR", "PRACTICE_CODE"]].drop_duplicates().itertuples(index=False):
        present[yi[y], ci[c]] = True

    def grid(df, col, key_col):
        """{key: years x practices array} from rows of YEAR, PRACTICE_CODE, key_col, col."""
        out = {}
        for k, g in df.groupby(key_col):
            arr = np.full(shape, np.nan)
            arr[g["YEAR"].map(yi).to_numpy(), g["PRACTICE_CODE"].map(ci).to_numpy()] = g[col].to_numpy(dtype=float)
            out[k] = arr
        return out

    out = {}
    # Points: achieved over available. A practice in the year with no points row has 0 points.
    a = a.merge(ind[["YEAR", "INDICATOR_CODE", "GROUP_CODE", "POINTS"]], on=["YEAR", "INDICATOR_CODE"], how="left")
    avail = ind.groupby("YEAR")["POINTS"].sum()
    avail_area = ind.groupby(["GROUP_CODE", "YEAR"])["POINTS"].sum()
    pts = a.groupby(["YEAR", "PRACTICE_CODE"])["ACHIEVED_POINTS"].sum().reset_index()
    got = grid(pts.assign(K="all"), "ACHIEVED_POINTS", "K")["all"]
    den = np.array([avail.get(y, 0) for y in years], dtype=float)[:, None] * np.ones(shape)
    out["points"] = (np.where(present, np.nan_to_num(got), np.nan), den)
    pts = a.groupby(["GROUP_CODE", "YEAR", "PRACTICE_CODE"])["ACHIEVED_POINTS"].sum().reset_index()
    for area, arr in grid(pts, "ACHIEVED_POINTS", "GROUP_CODE").items():
        den = np.array([avail_area.get((area, y), 0) for y in years], dtype=float)[:, None] * np.ones(shape)
        if den.max() > 0:
            out[f"points:{area}"] = (np.where(present, np.nan_to_num(arr), np.nan), den)
    # Prevalence: register over the list it counts
    regs, sizes = grid(p, "REGISTER", "GROUP_CODE"), grid(p, "LIST_SIZE", "GROUP_CODE")
    for g in regs:
        out[f"prev:{g}"] = (regs[g], sizes[g])
    # Achievement and PCAs, for indicators with a denominator
    with_den = a.dropna(subset=["DENOMINATOR"])
    nums, dens = grid(with_den, "NUMERATOR", "INDICATOR_CODE"), grid(with_den, "DENOMINATOR", "INDICATOR_CODE")
    pcas = grid(with_den.fillna({"PCAS": 0}), "PCAS", "INDICATOR_CODE")
    for k in nums:
        out[f"ach:{k}"] = (nums[k], dens[k])
        out[f"pca:{k}"] = (pcas[k], dens[k] + pcas[k])

    # The fairness rule, and no figure without a denominator
    for k, (n, d) in out.items():
        keep = ok & (d > 0) & ~np.isnan(n)
        out[k] = (np.where(keep, n, np.nan), np.where(keep, d, np.nan))
    return out


def england(n, d, years, local):
    """For one measure: England's percentiles each year (None if no practice has a figure), and
    for the practices in `local` (numbers), how many other practices have a lower and a higher figure."""
    v = n / d
    eng, pos = [], []
    for y in range(len(years)):
        row = v[y]
        vals = np.sort(row[~np.isnan(row)])
        eng.append(None if not len(vals) else
                   {"q": [round(float(x), 6) for x in np.quantile(vals, PERCENTILES)], "n": int(len(vals))})
        here = []
        for i in local:
            x = row[i]
            here.append(None if np.isnan(x) else
                        [int(np.searchsorted(vals, x, "left")), int(len(vals) - np.searchsorted(vals, x, "right"))])
        pos.append(here)
    return eng, pos


# SECTION 4: The bundle

def build_bundle(icb_code: str | None = None, practice: str | None = None, wanted: list[str] = ()) -> dict:
    """The bundle for one ICB: its own practice and drop-down choices, or (for the website) just
    the ICB, every practice in it to pick from."""
    a, p, ind, prac = load()
    years = sorted(a["YEAR"].unique())
    codes = sorted(set(a["PRACTICE_CODE"]))
    latest = prac.sort_values("YEAR").groupby("PRACTICE_CODE").last()
    if practice:
        if practice not in latest.index:
            raise SystemExit(f"{practice} isn't in the QOF data")
        icb_code = latest.at[practice, "ICB_CODE"]
    local = [c for c in codes if c in latest.index and latest.at[c, "ICB_CODE"] == icb_code]
    if not local:
        raise SystemExit(f"No practices in ICB {icb_code} in the QOF data")
    li = [codes.index(c) for c in local]
    icb_name = short_icb(newest_name(prac[prac["ICB_CODE"] == icb_code].sort_values("YEAR")["ICB_NAME"]))
    names = {c: nice_name(newest_name(g["PRACTICE_NAME"])) for c, g in prac[prac["PRACTICE_CODE"].isin(local)]
             .sort_values("YEAR").groupby("PRACTICE_CODE")}

    M = measures(a, p, ind, years, codes)
    out = {}
    for k, (n, d) in M.items():
        if np.isnan(n).all():
            continue
        eng, pos = england(n, d, years, li)
        out[k] = {"n": [[None if np.isnan(n[y, i]) else [num(n[y, i]), num(d[y, i])] for i in li] for y in range(len(years))],
                  "eng": eng, "pos": pos}

    # The clinical areas and indicators, described as in their newest year
    ind = ind.sort_values("YEAR")
    areas = {g: [newest_name(r["GROUP_DESCRIPTION"]), r["DOMAIN_CODE"].iloc[-1], newest_name(r["DOMAIN_DESCRIPTION"])]
             for g, r in ind.groupby("GROUP_CODE")}
    yi = {y: k for k, y in enumerate(years)}
    indicators = {}
    for code, r in ind.groupby("INDICATOR_CODE"):
        if f"ach:{code}" not in out:
            continue
        pts = [None] * len(years)
        for y, v in zip(r["YEAR"], r["POINTS"]):
            pts[yi[y]] = num(v)
        indicators[code] = {"area": r["GROUP_CODE"].iloc[-1], "desc": newest_name(r["DESCRIPTION"]), "pts": pts,
                            "who": list_types(r["PATIENT_LIST_TYPE"].iloc[-1])}
    prev = p.sort_values("YEAR").groupby("GROUP_CODE")["PATIENT_LIST_TYPE"].last()
    registers = {g: list_types(t) for g, t in prev.items() if f"prev:{g}" in out}

    if practice:
        idx = {c: k for k, c in enumerate(local)}
        choices = dropdown_choices(practice, wanted, idx, list(range(len(local))))
    else:
        choices = [0]
    me = local[choices[0]]
    print(f"QOF: {len(codes):,} practices in England, {len(local)} in {icb_code}; {years[0]} to {years[-1]}; "
          f"{len(out)} measures")
    return {
        "practice": {"code": me, "name": names[me], "icbName": icb_name},
        "years": years,
        "practices": [[c, names[c]] for c in local],
        "self": choices[0],
        "choices": choices,
        "icb": list(range(len(local))),
        "areas": areas,
        "indicators": indicators,
        "registers": registers,
        "measures": out,
        "rules": {"minList": MIN_LIST},
        "dates": data_dates(RAW_DIR, years[-1]),
    }


def num(x):
    """A whole number as int, anything else rounded to 2 places (points can be fractions)."""
    x = float(x)
    return int(x) if x.is_integer() else round(x, 2)


def write_web() -> None:
    """The website's data (see common/web_data.py): national.json, the bundle for
    settings.SITE_ICB, with practices as [code, name, ICB code], icbs {code: name} and site
    (every practice in it can be picked)."""
    b = build_bundle(settings.SITE_ICB)
    b["practices"] = [[c, n, settings.SITE_ICB] for c, n in b["practices"]]
    b["icbs"] = {settings.SITE_ICB: b["practice"]["icbName"]}
    b["site"] = b["icb"]
    for k in ("practice", "self", "choices"):
        del b[k]
    w = WebWriter("qof")
    w.write("national.json", b)
    w.finish()


# SECTION 5: Command line and saving the bundle

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practice", default=DEFAULT_PRACTICE, help=f"practice code the page opens on (default {DEFAULT_PRACTICE})")
    p.add_argument("--choices", nargs="+", metavar="CODE", default=PRACTICE_CHOICES,
                   help=f"practices for the page's drop-down, in the same ICB (default {' '.join(PRACTICE_CHOICES)})")
    p.add_argument("--web", action="store_true", help="write the website's data files (data/qof/web/) instead of the bundle")
    a = p.parse_args()
    if not (PROCESSED_DIR / "achievement.csv.gz").exists():
        raise SystemExit(f"Couldn't find the files in {PROCESSED_DIR}. Run step2_read_zips.py first.")
    if a.web:
        return write_web()
    bundle = build_bundle(practice=a.practice.strip().upper(), wanted=[c.strip().upper() for c in a.choices])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")
    print("Next: run qof/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

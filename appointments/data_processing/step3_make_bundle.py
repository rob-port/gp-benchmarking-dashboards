"""
Step 3 of 3: make the "dashboard ready" data bundle for the benchmarking dashboard
Author: Rob Porteous
Date: 4/11/2026
inputs: --practice <practice_code> --choices <practice codes for the page's drop-down>
reads:  data/appointments/processed/all_practices_summary.csv        (from step2_read_zips.py)
        data/appointments/processed/all_practices_breakdown.csv.gz   (from step2_read_zips.py)
        data/patients/processed/all_practices_list_size.csv          (from patients/data_processing/step2_read_files.py)
output: data/appointments/cleaned/benchmark_bundle.json
        with --web instead: data/appointments/web/ (national.json, and icb/<SITE_ICB>.json for the filters)

Description:
Works out everything the benchmarking page shows, for how one practice compares with
every practice in England and every practice in its ICB, month by month:
    appointments, appointments per 1,000 registered patients, DNA rate,
    share booked on the same day, share face-to-face
1. Gives every practice-month a list size, and works out the five measures, leaving out
   practice-months that break the fairness rules (Section 1).
2. Finds the ICB group and the practices for the page's Practice drop-down.
3. Adds the mode x wait x status x staff x slot category breakdown for the ICB, for the page's filters.
4. Saves it all as one bundle (JSON), ready for ../dashboards/benchmarking/build_dashboard.py.
Takes about a minute.
With --web, writes the website's data instead (see common/web_data.py): the same measures for
every practice (for the England comparison), each practice's ICB, and the filters' breakdown
for the practices in settings.SITE_ICB, the only ones the site lets you pick.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up
# Libraries, folders, which practices the page is about, the fairness rules for the
# comparisons, and the order the filter values are shown in on the page.

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "appointments" / "processed"
OUT_DIR = PROJECT_ROOT / "data" / "appointments" / "cleaned"
RAW_DIR = PROJECT_ROOT / "data" / "appointments" / "raw"   # published.json: publication dates (step 1)
LIST_SIZES = PROJECT_ROOT / "data" / "patients" / "processed" / "all_practices_list_size.csv"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.dashboard import data_dates
from common.months import month_slug
from common.practices import dropdown_choices, nice_name, short_icb
from common.web_data import WebWriter, file_key, site_practices

sys.path.insert(0, str(SCRIPT_DIR))
import measures   # the measures' definitions: measures.py, next to this script

# The practice the page opens on, and the practices you can choose between in the page's
# Practice drop-down, unless given with --practice and --choices (set in common/settings.py).
# The choices must be in the same ICB as the first practice, so the filters work for them.
DEFAULT_PRACTICE = settings.PRACTICES[0]
PRACTICE_CHOICES = settings.PRACTICES

# The measures, the fairness rules and the filters' values are defined once, in measures.py
# (next to this script); the bundle carries them to the page.
RULES = measures.RULES
MIN_LIST, MIN_APPTS, RATE_RANGE, MAX_UNKNOWN = (RULES[k] for k in ["minList", "minAppts", "rateRange", "maxUnknown"])
FILTER_DIMS = measures.DIMS   # filter dimensions, with their values in display order (any other value goes last)
COUNT_COLS = (["TOTAL"] + [m["count"] for m in measures.SHARES.values()]
              + [m["unknownCount"] for m in measures.SHARES.values()])


# SECTION 2: Reading the breakdown
# The mode x wait x status x staff x slot category breakdown that makes the page's filters work.

def read_breakdown(breakdown_csv: Path, codes: list[str], months: list[str]) -> dict:
    """Appointments by mode x wait x status x staff type x slot category for the given practices,
    packed for the page: each cell is one combination, numbered across the five
    dimensions, and each practice-month is a flat list [cell, count, cell, count, ...]."""
    # Read the 35-million-row file a million rows at a time, keeping only the practices we need
    want = set(codes)
    parts = []
    for chunk in pd.read_csv(breakdown_csv, dtype=str, chunksize=1_000_000):
        parts.append(chunk[chunk["GP_CODE"].str.upper().isin(want)])
    bd = pd.concat(parts, ignore_index=True)
    bd["GP_CODE"] = bd["GP_CODE"].str.upper()
    bd["N"] = pd.to_numeric(bd["COUNT_OF_APPOINTMENTS"]).astype(int)
    bd["MONTH"] = pd.to_datetime(bd["APPOINTMENT_MONTH"]).dt.strftime("%Y-%m-%d")

    # Number every combination: with 5 modes x 8 waits x 3 statuses x 3 staff types x 19 slot
    # categories there are 6,840, so e.g. "Face-to-face, Same day, DNA, GP, Clinical Triage" is one
    # number. Keeps the page small.
    dims, cell = [], 0
    for k, order in FILTER_DIMS.items():
        found = list(bd[k].dropna().unique())
        values = [v for v in order if v in found] + sorted(v for v in found if v not in order)
        dims.append({"key": k, "values": values})
        cell = cell * len(values) + bd[k].map({v: i for i, v in enumerate(values)})
    bd["CELL"] = cell
    # For each practice: one list per month of [combination, count, combination, count, ...],
    # in combination order so the bundle comes out the same every time
    packed = {}
    for code, g in bd.sort_values("CELL").groupby("GP_CODE"):
        by_month = {m: [int(x) for pair in zip(r["CELL"], r["N"]) for x in pair] for m, r in g.groupby("MONTH")}
        packed[code] = [by_month.get(m, []) for m in months]
    return {"dims": dims, "data": packed}


class AllBreakdown:
    """The same breakdown as read_breakdown(), for the website: for the practices in `only`,
    numbered by their place in `codes` (every practice in England). The combination numbers use
    every value found among those practices. Kept as compact arrays; rows_for() packs one
    practice when it's needed."""

    def __init__(self, breakdown_csv: Path, codes: list[str], months: list[str], only: set[str]):
        code_pos = {c: i for i, c in enumerate(codes) if c in only}
        month_pos = {m: i for i, m in enumerate(months)}
        seen = {k: {} for k in FILTER_DIMS}   # each dimension's values, numbered as first found
        parts = []
        for chunk in pd.read_csv(breakdown_csv, dtype=str, chunksize=2_000_000):
            gp = chunk["GP_CODE"].str.upper().map(code_pos)
            month = pd.to_datetime(chunk["APPOINTMENT_MONTH"]).dt.strftime("%Y-%m-%d").map(month_pos)
            keep = gp.notna() & month.notna()
            part = {"gp": gp[keep].astype(np.int32), "month": month[keep].astype(np.int16),
                    "n": pd.to_numeric(chunk.loc[keep, "COUNT_OF_APPOINTMENTS"]).astype(np.int32)}
            for k, found in seen.items():
                col = chunk.loc[keep, k]
                for v in col.dropna().unique():
                    found.setdefault(v, len(found))
                part[k] = col.map(found).astype(np.int16)   # a blank value would fail here, as in read_breakdown
            parts.append(pd.DataFrame(part))
        bd = pd.concat(parts, ignore_index=True)
        del parts

        # Number the combinations as read_breakdown() does: each dimension's values in display order
        self.dims, cell = [], np.zeros(len(bd), dtype=np.int64)
        for k, order in FILTER_DIMS.items():
            found = seen[k]
            values = [v for v in order if v in found] + sorted(v for v in found if v not in order)
            pos = np.empty(len(found), dtype=np.int64)
            for v, i in found.items():
                pos[i] = values.index(v)
            self.dims.append({"key": k, "values": values})
            cell = cell * len(values) + pos[bd[k].to_numpy()]
        # Sorted by practice, month, combination: each practice-month is one run of rows
        order = np.lexsort((cell, bd["month"].to_numpy(), bd["gp"].to_numpy()))
        self.gp, self.month = bd["gp"].to_numpy()[order], bd["month"].to_numpy()[order]
        self.cell, self.n = cell[order], bd["n"].to_numpy()[order].astype(np.int64)
        self.n_months = len(months)
        self.found = set(np.unique(self.gp).tolist())   # practices with any breakdown

    def rows_for(self, i: int) -> list[list[int]]:
        """Practice number i: one list per month of [combination, count, combination, count, ...]."""
        a, b = np.searchsorted(self.gp, i, "left"), np.searchsorted(self.gp, i, "right")
        out = [[] for _ in range(self.n_months)]
        if a == b:
            return out
        m, c, n = self.month[a:b], self.cell[a:b], self.n[a:b]
        cuts = np.flatnonzero(np.diff(m)) + 1
        for start, end in zip(np.r_[0, cuts], np.r_[cuts, len(m)]):
            out[int(m[start])] = np.column_stack([c[start:end], n[start:end]]).ravel().tolist()
        return out


# SECTION 3: Working out the benchmarks
# Everything the page shows is calculated here and bundled up. The page itself only
# works out medians, ranks and the filtered figures.

def prepare(summary_csv: Path, lists_csv: Path | None):
    """4a-4c. Every practice-month with its list size and the five measures."""
    # 4a. Read the every-practice summary and list every month it covers
    s = pd.read_csv(summary_csv, dtype={"GP_CODE": str})
    s["GP_CODE"] = s["GP_CODE"].str.upper()
    s["MONTH"] = pd.to_datetime(s["APPOINTMENT_MONTH"]).dt.strftime("%Y-%m-%d")
    months = [d.strftime("%Y-%m-%d") for d in pd.date_range(s["MONTH"].min(), s["MONTH"].max(), freq="MS")]
    s[COUNT_COLS] = s[COUNT_COLS].apply(pd.to_numeric, errors="coerce").fillna(0)

    # 4b. List size for each practice-month (ours included): that month's snapshot,
    # or the nearest one within 2 months
    s["LIST"] = np.nan
    if lists_csv:
        L = pd.read_csv(lists_csv, dtype={"GP_CODE": str})
        L["T"] = pd.to_datetime(L["EXTRACT_DATE"]).dt.to_period("M").dt.to_timestamp()
        L = L.dropna(subset=["LIST_SIZE"]).sort_values("T")
        s["T"] = pd.to_datetime(s["MONTH"])
        s = pd.merge_asof(s.sort_values("T"), L[["T", "GP_CODE", "LIST_SIZE"]], on="T", by="GP_CODE",
                          direction="nearest", tolerance=pd.Timedelta(days=62))
        s["LIST"] = s["LIST_SIZE"]
    else:
        print(f"Note: {LIST_SIZES.name} not found, so 'appointments per 1,000 patients' is left out "
              "(run patients/data_processing/step2_read_files.py)")

    # 4c. The five measures for every practice-month. A figure is left blank (so the practice
    # is left out of that month's comparison) when it breaks the fairness rules in Section 1.
    ok = s["TOTAL"] >= MIN_APPTS
    s["total"] = s["TOTAL"].where(ok)
    rate = s["TOTAL"] / s["LIST"] * 1000
    s["rate"] = rate.where(ok & (s["LIST"] >= MIN_LIST) & rate.between(*RATE_RANGE))
    for k, m in measures.SHARES.items():   # dna, same, f2f
        s[k] = (s[m["count"]] / s["TOTAL"]).where(ok & (s[m["unknownCount"]] / s["TOTAL"] <= MAX_UNKNOWN))
    return s, months


def grid(s, months, codes, col):
    """A column as a grid for the page: one row per month, one column per practice."""
    return s.pivot_table(index="MONTH", columns="GP_CODE", values=col, aggfunc="first").reindex(
        index=months, columns=codes)


def for_page(w, nd):
    return [[None if pd.isna(v) else round(float(v), nd) for v in row] for row in w.to_numpy()]


def measure_grids(s, months, codes) -> dict:
    """The five measures as grids: the appointments as whole numbers, and the others with enough
    decimal places that rounding again for display (to a whole number, or a percentage to 1
    place) gives the same answer as rounding the exact figure."""
    total = [[None if pd.isna(v) else int(v) for v in row] for row in grid(s, months, codes, "total").to_numpy()]
    return {"total": total, "rate": for_page(grid(s, months, codes, "rate"), 5), "dna": for_page(grid(s, months, codes, "dna"), 8),
            "same": for_page(grid(s, months, codes, "same"), 8), "f2f": for_page(grid(s, months, codes, "f2f"), 8)}


def share_defs() -> dict:
    """What each share counts, for the page's filters (measures.py)."""
    return {k: {"dim": m["dim"], "value": m["value"], "unknown": m["unknown"]} for k, m in measures.SHARES.items()}


def build_bundle(summary_csv: Path, lists_csv: Path | None, breakdown_csv: Path | None,
                 practice: str, wanted: list[str] = PRACTICE_CHOICES) -> dict:
    s, months = prepare(summary_csv, lists_csv)
    if practice not in set(s["GP_CODE"]):
        raise SystemExit(f"{practice} isn't in {summary_csv}")

    # 4d. One entry per practice, described by its latest month, numbered 0, 1, 2 ... in code
    # order (the page refers to practices by these numbers). Then the ICB group (every
    # practice whose latest month is in our ICB) and the practices for the drop-down.
    latest = s.sort_values("MONTH").groupby("GP_CODE").last()
    codes = sorted(latest.index)
    idx = {c: i for i, c in enumerate(codes)}
    my_icb = latest.loc[practice, "ICB_CODE"]
    icb = [idx[c] for c in codes if latest.loc[c, "ICB_CODE"] == my_icb]
    # The practices for the drop-down: the page's own practice first, then the other choices
    # that are in the same ICB (any that aren't are skipped, with a note)
    choices = dropdown_choices(practice, wanted, idx, icb)

    # 4f. Breakdown for filtering: only the practices in our ICB (every practice in
    # England would make the page far too big), with their list sizes
    cube = None
    if breakdown_csv:
        local = sorted(set(icb) | {idx[practice]})
        packed = read_breakdown(breakdown_csv, [codes[i] for i in local], months)
        lists = grid(s, months, codes, "LIST")
        cube = {"dims": packed["dims"], "data": {}, "list": {}}
        for i in local:
            c = codes[i]
            if c in packed["data"]:
                cube["data"][str(i)] = packed["data"][c]
                cube["list"][str(i)] = [None if pd.isna(v) else float(v) for v in lists[c]]
        print(f"Filters: breakdown for {len(cube['data'])} practices in the ICB")
    else:
        print("Note: all_practices_breakdown.csv.gz not found, so the mode / wait / status / staff filters "
              "are left out (run step2_read_zips.py)")

    # 4g. Bundle everything up for the page
    me_row = latest.loc[practice]
    print(f"Benchmarks: {len(codes):,} practices in England, {len(icb)} in the ICB; "
          f"{months[0][:7]} to {months[-1][:7]}")
    return {
        "cube": cube,
        "practice": {"code": practice, "name": nice_name(me_row["GP_NAME"]), "icbName": short_icb(me_row["ICB_NAME"])},
        "months": months,
        "practices": [[c, nice_name(latest.loc[c, "GP_NAME"])] for c in codes],
        "self": idx[practice],
        "choices": choices,
        "icb": icb,
        **measure_grids(s, months, codes),
        "rules": RULES,
        "defs": share_defs(),
        # when the newest month was published by NHS England, and when this bundle was made
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    }


def write_web(summary_csv: Path, lists_csv: Path | None, breakdown_csv: Path | None) -> None:
    """The website's data (see common/web_data.py):
    national.json   months; practices as [code, name, ICB code]; icbs {code: short name}; site
                    (the numbers of the practices that can be picked); the five measures' grids,
                    for every practice; rules; defs; dims (the filters' values, or None without
                    the breakdown); dates
    icb/<code>.json for settings.SITE_ICB only, each of its practices: data {practice number: one
                    list per month of [combination, count, ...]} and list {practice number: list
                    size per month}
    Each practice is in the ICB of its latest month, as on the single pages."""
    s, months = prepare(summary_csv, lists_csv)
    latest = s.sort_values("MONTH").groupby("GP_CODE").last()
    codes = sorted(latest.index)
    icb_of = latest["ICB_CODE"].to_dict()
    # one name per ICB, as spelt in its newest month (the spelling can change over time)
    icbs = {k: short_icb(n) for k, n in latest.sort_values("MONTH").groupby("ICB_CODE")["ICB_NAME"].last().items()}
    site = site_practices(codes, icb_of)
    bd = None
    if breakdown_csv:
        print(f"Reading the breakdown for the {len(site)} practices in {settings.SITE_ICB}")
        bd = AllBreakdown(breakdown_csv, codes, months, {codes[i] for i in site})
    else:
        print("Note: all_practices_breakdown.csv.gz not found, so the web data has no filters (run step2_read_zips.py)")

    w = WebWriter("appointments")
    w.write("national.json", {
        "months": months,
        "practices": [[c, nice_name(latest.loc[c, "GP_NAME"]), icb_of[c]] for c in codes],
        "icbs": icbs,
        "site": site,
        **measure_grids(s, months, codes),
        "rules": RULES,
        "defs": share_defs(),
        "dims": bd.dims if bd else None,
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    })
    if bd:
        lists = grid(s, months, codes, "LIST")
        members = [i for i in site if i in bd.found]
        w.write(f"icb/{file_key(settings.SITE_ICB)}.json", {
            "data": {str(i): bd.rows_for(i) for i in members},
            "list": {str(i): [None if pd.isna(v) else float(v) for v in lists[codes[i]]] for i in members}})
    print(f"Web data: {len(codes):,} practices in {len(icbs)} ICBs, {len(site)} to pick from in {settings.SITE_ICB}; "
          f"{months[0][:7]} to {months[-1][:7]}")
    w.finish()


# SECTION 4: Command line and saving the bundle

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practice", default=DEFAULT_PRACTICE, help=f"practice code the page opens on (default {DEFAULT_PRACTICE})")
    p.add_argument("--choices", nargs="+", metavar="CODE", default=PRACTICE_CHOICES,
                   help=f"practices for the page's drop-down, in the same ICB (default {' '.join(PRACTICE_CHOICES)})")
    p.add_argument("--web", action="store_true", help="write the website's data files (data/appointments/web/) instead of the bundle")
    a = p.parse_args()

    summary = PROCESSED_DIR / "all_practices_summary.csv"
    breakdown = PROCESSED_DIR / "all_practices_breakdown.csv.gz"
    if not summary.exists():
        raise SystemExit(f"Couldn't find {summary}. Run step2_read_zips.py first.")
    if a.web:
        return write_web(summary, LIST_SIZES if LIST_SIZES.exists() else None, breakdown if breakdown.exists() else None)
    print(f"Summary from {summary}")
    bundle = build_bundle(summary, LIST_SIZES if LIST_SIZES.exists() else None,
                          breakdown if breakdown.exists() else None, a.practice.strip().upper(),
                          [c.strip().upper() for c in a.choices])

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "benchmark_bundle.json"
    out.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {out} ({out.stat().st_size / 1e6:.1f} MB)")
    print("Next: run appointments/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

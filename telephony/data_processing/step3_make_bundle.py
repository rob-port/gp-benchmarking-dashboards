"""
Step 3 of 3: make the "dashboard ready" data bundle for the telephony benchmarking page
Author: Rob Porteous
Date: 19/12/2026
inputs: --practice <practice_code> --choices <practice codes for the page's drop-down>
reads:  data/telephony/processed/telephony_monthly.csv         (from step2_read_zips.py)
        data/telephony/processed/telephony_profile.csv.gz      (from step2_read_zips.py)
        data/telephony/processed/telephony_participation.csv   (from step2_read_zips.py; optional)
        data/patients/processed/all_practices_list_size.csv    (from patients/data_processing/step2_read_files.py)
        data/patients/processed/practice_lookup.csv            (the same: each practice's name and ICB)
output: data/telephony/cleaned/benchmark_bundle.json
        with --web instead: data/telephony/web/ (national.json, and icb/<SITE_ICB>.json)

Description:
Works out everything the telephony page shows, month by month, for how a practice compares
with every practice in England and every practice in its ICB:
    inbound calls, calls per 1,000 registered patients, and the shares answered, missed, ended
    in the automated menu, callback requested, and answered within 2 minutes (measures.py)
1. Gives every practice-month a list size and works out the measures, leaving out
   practice-months that break the fairness rules (measures.RULES).
2. Adds up the wait and call-length buckets for England and each ICB (practices that meet the
   rules), for the page's "how long callers waited" chart.
3. For the page's own practices: calls by day of the week and time of day, their own buckets,
   and, from the participation list, why a practice has no figures (not taking part, or its
   calls are on a phone account shared with other practices).
4. Saves it all as one bundle (JSON), ready for ../dashboards/benchmarking/build_dashboard.py.
With --web, writes the website's data instead (see common/web_data.py): the measures for every
practice, and the detail in step 3 for the practices in settings.SITE_ICB.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up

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
PROCESSED_DIR = PROJECT_ROOT / "data" / "telephony" / "processed"
OUT_DIR = PROJECT_ROOT / "data" / "telephony" / "cleaned"
RAW_DIR = PROJECT_ROOT / "data" / "telephony" / "raw"   # published.json: publication dates (step 1)
MONTHLY = PROCESSED_DIR / "telephony_monthly.csv"
PROFILE = PROCESSED_DIR / "telephony_profile.csv.gz"
PARTICIPATION = PROCESSED_DIR / "telephony_participation.csv"
LIST_SIZES = PROJECT_ROOT / "data" / "patients" / "processed" / "all_practices_list_size.csv"
LOOKUP = PROJECT_ROOT / "data" / "patients" / "processed" / "practice_lookup.csv"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.dashboard import data_dates
from common.months import month_slug
from common.practices import dropdown_choices, nice_name, short_icb
from common.web_data import WebWriter, file_key, site_practices

# the measures' definitions: measures.py, next to this script (by its full name, as appointments
# has a measures.py too)
from telephony.data_processing import measures

DEFAULT_PRACTICE = settings.PRACTICES[0]
PRACTICE_CHOICES = settings.PRACTICES
RULES = measures.RULES
MEASURES = ["calls", "rate", "answered", "missed", "ivr", "callback", "quick"]
# The buckets, in the order the bundle keeps them: answered waits, missed waits, call lengths
BUCKET_GROUPS = {"answeredWait": "CBT003", "missedWait": "CBT004", "length": "CBT007"}
BUCKET_ORDER = [measures.bucket_col(k, b) for k in BUCKET_GROUPS.values() for b in measures.BUCKETS[k]]
WEEKDAYS = 7
CELLS = WEEKDAYS * len(measures.BANDS)


# SECTION 2: Every practice-month and its measures

def practices_table(m: pd.DataFrame, part: pd.DataFrame | None) -> pd.DataFrame:
    """Every practice with telephony data or on the participation list: code, name, ICB code and
    ICB name. Names and ICBs from the patients practice lookup (the newest), else from the
    telephony files."""
    codes = set(m["GP_CODE"]) | (set(part["GP_CODE"]) if part is not None else set())
    latest = m.sort_values("MONTH").groupby("GP_CODE").last()
    look = pd.read_csv(LOOKUP, dtype=str).set_index("GP_CODE") if LOOKUP.exists() else pd.DataFrame()
    pnames = part.set_index("GP_CODE") if part is not None else pd.DataFrame()
    rows = []
    for c in sorted(codes):
        if c in look.index:
            name, icb, icb_name = look.at[c, "GP_NAME"], look.at[c, "ICB_CODE"], look.at[c, "ICB_NAME"]
        else:
            name = pnames.at[c, "GP_NAME"] if c in pnames.index else c
            icb = latest.at[c, "ICB_CODE"] if c in latest.index else (pnames.at[c, "ICB_CODE"] if c in pnames.index else None)
            icb_name = None
        rows.append([c, nice_name(name), icb if isinstance(icb, str) else None, icb_name])
    t = pd.DataFrame(rows, columns=["GP_CODE", "GP_NAME", "ICB_CODE", "ICB_NAME"])
    # ICB names for codes the lookup didn't have: any practice's name for that ICB
    names = t.dropna(subset=["ICB_NAME"]).groupby("ICB_CODE")["ICB_NAME"].first()
    t["ICB_NAME"] = t["ICB_NAME"].fillna(t["ICB_CODE"].map(names))
    return t


def prepare():
    """Every practice-month with its list size and measures; the months; the practices."""
    m = pd.read_csv(MONTHLY, dtype={"GP_CODE": str, "ICB_CODE": str, "SUB_ICB_LOCATION_CODE": str, "PCN_CODE": str})
    months = [d.strftime("%Y-%m-%d") for d in pd.date_range(m["MONTH"].min(), m["MONTH"].max(), freq="MS")]
    part = pd.read_csv(PARTICIPATION, dtype=str) if PARTICIPATION.exists() else None
    if part is not None:
        for k in ["AGREED", "INCLUDED", "UNALLOCATED"]:
            part[k] = part[k].str.lower().eq("true")

    # list sizes: that month's snapshot, or the nearest within 2 months
    m["LIST"] = np.nan
    if LIST_SIZES.exists():
        L = pd.read_csv(LIST_SIZES, dtype={"GP_CODE": str}, usecols=["EXTRACT_DATE", "GP_CODE", "LIST_SIZE"])
        L["T"] = pd.to_datetime(L["EXTRACT_DATE"]).dt.to_period("M").dt.to_timestamp()
        L = L.dropna(subset=["LIST_SIZE"]).sort_values("T")
        m["T"] = pd.to_datetime(m["MONTH"])
        m = pd.merge_asof(m.sort_values("T"), L[["T", "GP_CODE", "LIST_SIZE"]], on="T", by="GP_CODE",
                          direction="nearest", tolerance=pd.Timedelta(days=62))
        m["LIST"] = m["LIST_SIZE"]
    else:
        print(f"Note: {LIST_SIZES.name} not found, so 'calls per 1,000 patients' is left out "
              "(run patients/data_processing/step2_read_files.py)")

    # the measures, blank where a practice-month breaks the rules
    calls = m["CBT001"]
    ok = (calls >= RULES["minCalls"]) & (m["WEEKDAYS"] >= RULES["minDays"])
    m["OK"] = ok
    m["calls"] = calls.where(ok)
    rate = calls / m["LIST"] * 1000
    m["rate"] = rate.where(ok & (m["LIST"] >= RULES["minList"]) & rate.between(*RULES["rateRange"]))
    outcomes = m["CBT002"] + m["CBT003"] + m["CBT004"] + m["CBT005"]
    whole = ok & ((outcomes - calls).abs() <= RULES["maxGap"] * calls)
    for k, ind in measures.SHARES.items():
        m[k] = (m[ind] / calls).where(whole)
    answered = m[[measures.bucket_col("CBT003", b) for b in measures.WAITS]].sum(axis=1)
    quick = m[[measures.bucket_col("CBT003", b) for b in measures.QUICK]].sum(axis=1)
    m["quick"] = (quick / answered).where(ok & (answered >= RULES["minAnswered"])
                                          & ((answered - m["CBT003"]).abs() <= RULES["maxGap"] * m["CBT003"]))
    return m, months, practices_table(m, part), part


def grid(m, months, codes, col):
    return m.pivot_table(index="MONTH", columns="GP_CODE", values=col, aggfunc="first").reindex(index=months, columns=codes)


def measure_grids(m, months, codes) -> dict:
    """The measures as month x practice grids: calls as whole numbers, the rest with enough
    decimal places that rounding again for display gives the same answer as the exact figure."""
    out = {}
    for k in MEASURES:
        g = grid(m, months, codes, k).to_numpy()
        nd = 4 if k == "rate" else 8
        out[k] = [[None if pd.isna(v) else (int(v) if k == "calls" else round(float(v), nd)) for v in row] for row in g]
    return out


# SECTION 3: The detail: buckets, the comparison groups' buckets, the profile, why there's no data

def pooled(m, months, icb_of: dict) -> dict:
    """The buckets added up over the practice-months that meet the rules: for England, and for each
    ICB (by each practice's ICB on the page). One list per month, in BUCKET_ORDER."""
    ok = m[m["OK"]].copy()
    ok["ICB"] = ok["GP_CODE"].map(icb_of)
    def per_month(df):
        s = df.groupby("MONTH")[BUCKET_ORDER].sum().reindex(months)
        return [None if r.isna().all() else [int(v) for v in r] for _, r in s.iterrows()]
    return {"england": per_month(ok), "icbs": {k: per_month(g) for k, g in ok.groupby("ICB")}}


def own_buckets(m, months, code: str) -> list:
    """One practice's buckets, one list per month (None for a month with no data)."""
    r = m[m["GP_CODE"] == code].set_index("MONTH")[BUCKET_ORDER].reindex(months)
    return [None if row.isna().all() else [int(v) for v in row] for _, row in r.iterrows()]


def profiles(codes: set[str], months: list[str]) -> dict:
    """{code: one list per month of [calls in each weekday x band cell ..., missed calls in each ...]}
    (weekday 0 = Monday, the bands in measures.BANDS order; None for a month with no data)."""
    band = {b: i for i, b in enumerate(measures.BANDS)}
    month_pos = {mo: i for i, mo in enumerate(months)}
    parts = []
    for chunk in pd.read_csv(PROFILE, dtype={"GP_CODE": str}, chunksize=2_000_000):
        parts.append(chunk[chunk["GP_CODE"].isin(codes)])
    p = pd.concat(parts)
    out = {c: [None] * len(months) for c in codes}
    for (code, mo), g in p.groupby(["GP_CODE", "MONTH"]):
        cells = np.zeros(2 * CELLS, dtype=np.int64)
        idx = g["WEEKDAY"].to_numpy() * len(measures.BANDS) + g["BAND"].map(band).to_numpy()
        np.add.at(cells, idx, g["CALLS"].to_numpy().astype(np.int64))
        np.add.at(cells, idx + CELLS, g["MISSED"].to_numpy().astype(np.int64))
        out[code][month_pos[mo]] = cells.tolist()
    return out


def status(code: str, part: pd.DataFrame | None, names: dict) -> dict | None:
    """Why a practice may have no figures, from the newest participation list:
    {month, agreed, included, shared: [codes of the practices on its phone account]}."""
    if part is None:
        return None
    r = part[part["GP_CODE"] == code]
    if r.empty:
        return {"month": part["MONTH"].iloc[0], "listed": False}
    r = r.iloc[0]
    account = [c.strip() for c in str(r["ACCOUNT"]).split(",") if c.strip() and c.strip() != code]
    return {"month": r["MONTH"], "listed": True, "agreed": bool(r["AGREED"]), "included": bool(r["INCLUDED"]),
            "shared": account if r["UNALLOCATED"] else []}


def detail(m, months, codes_wanted: list[str], part, names) -> dict:
    """The detail for some practices: {code: {buckets, profile, status}}."""
    prof = profiles(set(codes_wanted), months)
    return {c: {"buckets": own_buckets(m, months, c), "profile": prof[c], "status": status(c, part, names)}
            for c in codes_wanted}


def bucket_defs() -> dict:
    return {k: measures.BUCKETS[ind] for k, ind in BUCKET_GROUPS.items()}


# SECTION 4: The bundle, and the website's files

def build_bundle(practice: str, wanted: list[str] = PRACTICE_CHOICES) -> dict:
    m, months, P, part = prepare()
    codes = list(P["GP_CODE"])
    if practice not in codes:
        raise SystemExit(f"{practice} has no telephony data and isn't on NHS England's participation list")
    idx = {c: i for i, c in enumerate(codes)}
    icb_of = dict(zip(P["GP_CODE"], P["ICB_CODE"]))
    my_icb = icb_of[practice]
    icb = [i for i, c in enumerate(codes) if icb_of[c] == my_icb]
    choices = dropdown_choices(practice, wanted, idx, icb)
    names = dict(zip(P["GP_CODE"], P["GP_NAME"]))
    pool = pooled(m, months, icb_of)
    me = P.iloc[idx[practice]]
    print(f"Benchmarks: {len(codes):,} practices in England, {len(icb)} in the ICB; {months[0][:7]} to {months[-1][:7]}")
    return {
        "practice": {"code": practice, "name": me["GP_NAME"], "icbName": short_icb(me["ICB_NAME"])},
        "months": months,
        "practices": [[c, names[c]] for c in codes],
        "self": idx[practice],
        "choices": choices,
        "icb": icb,
        **measure_grids(m, months, codes),
        "pooled": {"england": pool["england"], "icb": pool["icbs"].get(my_icb, [None] * len(months))},
        "detail": {str(idx[c]): d for c, d in detail(m, months, [codes[i] for i in choices], part, names).items()},
        "bands": measures.BANDS,
        "buckets": bucket_defs(),
        "rules": RULES,
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    }


def write_web() -> None:
    """The website's data (see common/web_data.py):
    national.json   months; practices as [code, name, ICB code]; icbs {code: short name}; site; the
                    measures' grids for every practice; pooled {england, icbs: {code: ...}}; bands;
                    buckets; rules; dates
    icb/<code>.json for settings.SITE_ICB only: detail {practice number: {buckets, profile, status}}"""
    m, months, P, part = prepare()
    codes = list(P["GP_CODE"])
    icb_of = dict(zip(P["GP_CODE"], P["ICB_CODE"]))
    names = dict(zip(P["GP_CODE"], P["GP_NAME"]))
    icbs = {k: short_icb(n) for k, n in P.dropna(subset=["ICB_CODE"]).groupby("ICB_CODE")["ICB_NAME"].first().items()}
    site = site_practices(codes, icb_of)
    w = WebWriter("telephony")
    w.write("national.json", {
        "months": months,
        "practices": [[c, names[c], icb_of[c]] for c in codes],
        "icbs": icbs,
        "site": site,
        **measure_grids(m, months, codes),
        "pooled": pooled(m, months, icb_of),
        "bands": measures.BANDS,
        "buckets": bucket_defs(),
        "rules": RULES,
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    })
    d = detail(m, months, [codes[i] for i in site], part, names)
    w.write(f"icb/{file_key(settings.SITE_ICB)}.json", {"detail": {str(i): d[codes[i]] for i in site}})
    print(f"Web data: {len(codes):,} practices in {len(icbs)} ICBs, {len(site)} to pick from in {settings.SITE_ICB}; "
          f"{months[0][:7]} to {months[-1][:7]}")
    w.finish()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practice", default=DEFAULT_PRACTICE, help=f"practice code the page opens on (default {DEFAULT_PRACTICE})")
    p.add_argument("--choices", nargs="+", metavar="CODE", default=PRACTICE_CHOICES,
                   help=f"practices for the page's drop-down, in the same ICB (default {' '.join(PRACTICE_CHOICES)})")
    p.add_argument("--web", action="store_true", help="write the website's data files (data/telephony/web/) instead of the bundle")
    a = p.parse_args()
    for f in (MONTHLY, PROFILE):
        if not f.exists():
            raise SystemExit(f"Couldn't find {f}. Run step2_read_zips.py first.")
    if a.web:
        return write_web()
    bundle = build_bundle(a.practice.strip().upper(), [c.strip().upper() for c in a.choices])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "benchmark_bundle.json"
    out.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {out} ({out.stat().st_size / 1e6:.1f} MB)")
    print("Next: run telephony/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

"""
Step 3 of 3: make the "dashboard ready" data bundle for the patient feedback page
Author: Rob Porteous
Date: 19/12/2026
inputs: --practice <practice_code> --choices <practice codes for the page's drop-down>
reads:  data/feedback/processed/feedback_monthly.csv     (from step2_read_files.py)
        data/patients/processed/practice_lookup.csv      (from patients/data_processing/step2_read_files.py:
                                                          each practice's name and ICB; optional)
output: data/feedback/cleaned/benchmark_bundle.json
        with --web instead: data/feedback/web/ (national.json, and icb/<SITE_ICB>.json)

Description:
The page shows each measure for the latest month, or the last 3 or 12 months added together
(one practice's month is often under 100 responses), so the bundle holds counts, not measures:
the page adds the months up and works the measures out (measures.py says how).
1. Month x practice grids of counts: responses, responses with an answer breakdown, very good,
   positive, negative, the collection methods that can be used, and those by text or online,
   and the list size; and each practice-month's status (figures, under 5 responses, no data).
2. The answers and collection methods added up for England and each ICB, month by month.
3. For the page's own practices: their answers and collection methods, month by month.
4. Saves it all as one bundle (JSON), ready for ../dashboards/benchmarking/build_dashboard.py.
With --web, writes the website's data instead (see common/web_data.py): the grids for every
practice, and the detail in step 3 for the practices in settings.SITE_ICB.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "feedback" / "processed"
OUT_DIR = PROJECT_ROOT / "data" / "feedback" / "cleaned"
RAW_DIR = PROJECT_ROOT / "data" / "feedback" / "raw"   # published.json: publication dates (step 1)
MONTHLY = PROCESSED_DIR / "feedback_monthly.csv"
LOOKUP = PROJECT_ROOT / "data" / "patients" / "processed" / "practice_lookup.csv"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.dashboard import data_dates
from common.months import month_slug
from common.practices import dropdown_choices, nice_name, short_icb
from common.web_data import WebWriter, file_key, site_practices

# the measures' definitions: measures.py, next to this script (by its full name, as other
# topics have a measures.py too)
from feedback.data_processing import measures

DEFAULT_PRACTICE = settings.PRACTICES[0]
PRACTICE_CHOICES = settings.PRACTICES
RULES = measures.RULES
# The count grids (see prepare(); None where a practice-month has no figures)
GRIDS = ["resp", "n", "vgood", "pos", "neg", "modes", "digital", "list"]
STATUS_NONE = "-"   # not in that month's file


# SECTION 2: Every practice-month's counts

def prepare():
    """Every practice-month with its counts; the months; the practices."""
    m = pd.read_csv(MONTHLY, dtype={"GP_CODE": str, "ICB_CODE": str, "STATUS": str})
    months = [d.strftime("%Y-%m-%d") for d in pd.date_range(m["MONTH"].min(), m["MONTH"].max(), freq="MS")]
    ok = m["STATUS"] == measures.SUBMITTED
    m["resp"] = m["RESPONSES"].where(m["STATUS"] != measures.NO_DATA)
    m["n"] = m[measures.ANSWER_COLS].sum(axis=1, min_count=len(measures.ANSWER_COLS)).where(ok)
    m["vgood"] = m["VGOOD"].where(ok)
    m["pos"] = m[measures.POSITIVE].sum(axis=1).where(m["n"].notna())
    m["neg"] = m[measures.NEGATIVE].sum(axis=1).where(m["n"].notna())
    modes = m[measures.MODE_COLS].sum(axis=1, min_count=len(measures.MODE_COLS))
    usable = ok & modes.notna() & ((modes - m["RESPONSES"]).abs() <= RULES["maxModeGap"] * m["RESPONSES"])
    m["MODES_OK"] = usable
    m["modes"] = modes.where(usable)
    m["digital"] = m[measures.DIGITAL].sum(axis=1).where(usable)
    m["list"] = m["LIST"]
    return m, months, practices_table(m)


def practices_table(m: pd.DataFrame) -> pd.DataFrame:
    """Every practice in the files: code, name, ICB code and ICB name. Names and ICBs from the
    patients practice lookup, else from the newest FFT file the practice is in."""
    latest = m.sort_values("MONTH").groupby("GP_CODE").last()
    look = pd.read_csv(LOOKUP, dtype=str).set_index("GP_CODE") if LOOKUP.exists() else pd.DataFrame()
    rows = []
    for c, r in latest.iterrows():
        if c in look.index:
            rows.append([c, nice_name(look.at[c, "GP_NAME"]), look.at[c, "ICB_CODE"], look.at[c, "ICB_NAME"]])
        else:
            rows.append([c, nice_name(r["GP_NAME"]), r["ICB_CODE"] if isinstance(r["ICB_CODE"], str) else None, None])
    t = pd.DataFrame(rows, columns=["GP_CODE", "GP_NAME", "ICB_CODE", "ICB_NAME"]).sort_values("GP_CODE", ignore_index=True)
    names = t.dropna(subset=["ICB_NAME"]).groupby("ICB_CODE")["ICB_NAME"].first()
    t["ICB_NAME"] = t["ICB_NAME"].fillna(t["ICB_CODE"].map(names))
    return t


def grid(m, months, codes, col):
    return m.pivot_table(index="MONTH", columns="GP_CODE", values=col, aggfunc="first").reindex(index=months, columns=codes)


def count_grids(m, months, codes) -> dict:
    """The counts as month x practice grids of whole numbers (None where there are no figures)."""
    out = {}
    for k in GRIDS:
        g = grid(m, months, codes, k).to_numpy()
        out[k] = [[None if pd.isna(v) else int(v) for v in row] for row in g]
    st = m.pivot_table(index="MONTH", columns="GP_CODE", values="STATUS", aggfunc="first").reindex(index=months, columns=codes)
    out["status"] = ["".join(STATUS_NONE if pd.isna(v) else v for v in row) for row in st.to_numpy()]
    return out


# SECTION 3: The answers and collection methods: the comparison groups' and the page's practices'

def sums(df, months, cols) -> list:
    s = df.groupby("MONTH")[cols].sum().reindex(months)
    return [None if r.isna().all() else [int(v) for v in r] for _, r in s.iterrows()]


def pooled(m, months, icb_of: dict) -> dict:
    """The answers (practices with figures) and collection methods (months whose methods can be
    used) added up, for England and each ICB (by each practice's ICB on the page): one list per
    month of [the answers ..., the collection methods ...]."""
    ok = m[m["n"].notna()].copy()
    ok["ICB"] = ok["GP_CODE"].map(icb_of)
    ok[measures.MODE_COLS] = ok[measures.MODE_COLS].where(ok["MODES_OK"], 0, axis=0)
    cols = measures.ANSWER_COLS + measures.MODE_COLS
    return {"england": sums(ok, months, cols), "icbs": {k: sums(g, months, cols) for k, g in ok.groupby("ICB")}}


def detail(m, months, codes_wanted: list[str]) -> dict:
    """{code: {answers: one list per month (None if no figures), modes: the same (None if they
    can't be used)}}."""
    out = {}
    for c in codes_wanted:
        r = m[m["GP_CODE"] == c].set_index("MONTH").reindex(months)
        out[c] = {
            "answers": [None if pd.isna(x["n"]) else [int(x[k]) for k in measures.ANSWER_COLS] for _, x in r.iterrows()],
            "modes": [[int(x[k]) for k in measures.MODE_COLS] if x["MODES_OK"] == True else None for _, x in r.iterrows()],
        }
    return out


def labels() -> dict:
    return {"answers": measures.ANSWERS, "modes": measures.MODES,
            "digital": [measures.MODE_COLS.index(k) for k in measures.DIGITAL]}


# SECTION 4: The bundle, and the website's files

def build_bundle(practice: str, wanted: list[str] = PRACTICE_CHOICES) -> dict:
    m, months, P = prepare()
    codes = list(P["GP_CODE"])
    if practice not in codes:
        raise SystemExit(f"{practice} isn't in NHS England's GP FFT files")
    idx = {c: i for i, c in enumerate(codes)}
    icb_of = dict(zip(P["GP_CODE"], P["ICB_CODE"]))
    my_icb = icb_of[practice]
    icb = [i for i, c in enumerate(codes) if icb_of[c] == my_icb]
    choices = dropdown_choices(practice, wanted, idx, icb)
    pool = pooled(m, months, icb_of)
    me = P.iloc[idx[practice]]
    print(f"Benchmarks: {len(codes):,} practices in England, {len(icb)} in the ICB; {months[0][:7]} to {months[-1][:7]}")
    return {
        "practice": {"code": practice, "name": me["GP_NAME"], "icbName": short_icb(me["ICB_NAME"] if isinstance(me["ICB_NAME"], str) else "")},
        "months": months,
        "practices": [[c, n] for c, n in zip(P["GP_CODE"], P["GP_NAME"])],
        "self": idx[practice],
        "choices": choices,
        "icb": icb,
        **count_grids(m, months, codes),
        "pooled": {"england": pool["england"], "icb": pool["icbs"].get(my_icb, [None] * len(months))},
        "detail": {str(idx[c]): d for c, d in detail(m, months, [codes[i] for i in choices]).items()},
        "labels": labels(),
        "rules": RULES,
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    }


def write_web() -> None:
    """The website's data (see common/web_data.py):
    national.json   months; practices as [code, name, ICB code]; icbs {code: short name}; site; the
                    count grids and status for every practice; pooled {england, icbs: {code: ...}};
                    labels; rules; dates
    icb/<code>.json for settings.SITE_ICB only: detail {practice number: {answers, modes}}"""
    m, months, P = prepare()
    codes = list(P["GP_CODE"])
    icb_of = dict(zip(P["GP_CODE"], P["ICB_CODE"]))
    icbs = {k: short_icb(n) for k, n in P.dropna(subset=["ICB_CODE", "ICB_NAME"]).groupby("ICB_CODE")["ICB_NAME"].first().items()}
    site = site_practices(codes, icb_of)
    w = WebWriter("feedback")
    w.write("national.json", {
        "months": months,
        "practices": [[c, n, icb_of[c]] for c, n in zip(P["GP_CODE"], P["GP_NAME"])],
        "icbs": icbs,
        "site": site,
        **count_grids(m, months, codes),
        "pooled": pooled(m, months, icb_of),
        "labels": labels(),
        "rules": RULES,
        "dates": data_dates(RAW_DIR, month_slug(pd.Timestamp(months[-1]).date())),
    })
    d = detail(m, months, [codes[i] for i in site])
    w.write(f"icb/{file_key(settings.SITE_ICB)}.json", {"detail": {str(i): d[codes[i]] for i in site}})
    print(f"Web data: {len(codes):,} practices in {len(icbs)} ICBs, {len(site)} to pick from in {settings.SITE_ICB}; "
          f"{months[0][:7]} to {months[-1][:7]}")
    w.finish()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practice", default=DEFAULT_PRACTICE, help=f"practice code the page opens on (default {DEFAULT_PRACTICE})")
    p.add_argument("--choices", nargs="+", metavar="CODE", default=PRACTICE_CHOICES,
                   help=f"practices for the page's drop-down, in the same ICB (default {' '.join(PRACTICE_CHOICES)})")
    p.add_argument("--web", action="store_true", help="write the website's data files (data/feedback/web/) instead of the bundle")
    a = p.parse_args()
    if not MONTHLY.exists():
        raise SystemExit(f"Couldn't find {MONTHLY}. Run step2_read_files.py first.")
    if a.web:
        return write_web()
    bundle = build_bundle(a.practice.strip().upper(), [c.strip().upper() for c in a.choices])
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / "benchmark_bundle.json"
    out.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {out} ({out.stat().st_size / 1e6:.1f} MB)")
    print("Next: run feedback/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

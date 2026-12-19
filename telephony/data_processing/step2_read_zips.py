"""
Step 2 of 3: read the downloaded telephony files into tidy datasets
Author: Rob Porteous
Date: 19/12/2026
reads:  data/telephony/raw/   (from step1_download.py)
output: data/telephony/processed/
          telephony_monthly.csv        one row per practice per month for all of England: each
                                       metric's calls, the weekdays with calls, the ICB / sub-ICB /
                                       PCN codes, and the wait and call-length buckets
          telephony_profile.csv.gz     calls and missed calls per practice, month, day of the week
                                       (0 = Monday) and time band
          telephony_participation.csv  the newest participation list: whether each practice agreed
                                       to take part, was included, or shares a phone account

Description:
1. For each month, finds its Day and Time and Durations files: two zips from a monthly
   edition, or both inside one historic zip.
2. Reads each region's CSV (daily counts). Calls NHS England couldn't give to one practice
   ("Unassigned": a phone account shared by several practices) are left out, and counted.
3. Adds the days up to months, and to days of the week x time bands for the profile.
4. Stops if a metric, time band or bucket that measures.py counts is missing, or there's one
   it doesn't know (NHS England has changed the files, and a figure would quietly be wrong).
Takes about 10 minutes; no internet needed.

Next: step3_make_bundle.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import io
import sys
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "telephony" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "telephony" / "processed"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import month_slug, parse_month_slug

# the measures' definitions: measures.py, next to this script (by its full name, as appointments
# has a measures.py too)
from telephony.data_processing import measures

UNASSIGNED = "UNASSIGNED"
CODES = ["ICB_CODE", "SUB_ICB_LOCATION_CODE", "PCN_CODE"]
MONTHLY_COLS = (["MONTH", "GP_CODE", *CODES, *measures.INDICATORS, "WEEKDAYS", *measures.BUCKET_COLS, "SOURCE"])


# SECTION 2: Finding each month's files

class Month:
    """One month's two sets of CSVs (Day and Time, Durations), wherever they are."""

    def __init__(self, month: date, files: list[Path]):
        self.month, self.files = month, files

    def csvs(self, kind: str):
        """(name, open file) for every CSV of one kind ("day and time" or "durations")."""
        for f in self.files:
            with zipfile.ZipFile(f) as z:
                yield from self._walk(z, kind)

    def _walk(self, z: zipfile.ZipFile, kind: str):
        for name in z.namelist():
            low = name.lower()
            if low.endswith(".zip"):   # historic: the two zips are inside one
                with zipfile.ZipFile(io.BytesIO(z.read(name))) as inner:
                    yield from self._walk(inner, kind)
            elif low.endswith(".csv") and kind in low:
                yield name, z.open(name)


def months_found(since: date) -> list[Month]:
    """The months in the raw folder, oldest first. A monthly edition's own zips are used where
    there are both (they're NHS England's newer copy)."""
    by_month: dict[date, dict[str, list[Path]]] = {}
    for f in sorted(RAW_DIR.glob("*.zip")):
        m = parse_month_slug(f.name.split("_", 1)[0])
        if m is None or m < since:
            continue
        kind = "historic" if "cloud-based-telephony---" in f.name.lower() else "monthly"
        by_month.setdefault(m, {}).setdefault(kind, []).append(f)
    out = []
    for m in sorted(by_month):
        files = by_month[m].get("monthly") if len(by_month[m].get("monthly", [])) >= 2 else by_month[m].get("historic")
        if files:
            out.append(Month(m, files))
        else:
            print(f"Note: {month_slug(m)} has only some of its files, so it's left out (run step1_download.py)")
    return out


# SECTION 3: Reading one month

def check(found: set, known: list[str], what: str, where: str, need: list[str] | None = None) -> None:
    """Stop if any of `need` (default: all of `known`) is missing, or there's a value not in `known`."""
    missing = [v for v in (need if need is not None else known) if v not in found]
    new = sorted(v for v in found if v not in known)
    if missing or new:
        raise SystemExit(f"{where}: {what} " + "; ".join(
            ([f"missing {missing}"] if missing else []) + ([f"not known {new}"] if new else []))
            + ". NHS England may have changed the files: update telephony/data_processing/measures.py.")


def read_csv(f, value_col: str, kind_col: str) -> pd.DataFrame:
    df = pd.read_csv(f, dtype={"Date": str, "REGION_CODE": str, "ICB_CODE": str, "SUB_ICB_LOCATION_CODE": str,
                               "PCN_CODE": str, "PRACTICE_CODE": str, "Indicator": str, kind_col: str})
    df["PRACTICE_CODE"] = df["PRACTICE_CODE"].str.strip().str.upper()
    df[value_col] = pd.to_numeric(df[value_col], errors="coerce").fillna(0)
    return df


def read_month(mo: Month) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """(monthly rows, profile rows, notes) for one month."""
    where = month_slug(mo.month)
    notes = {"unassigned": 0.0, "calls": 0.0}

    # Day and Time: the metrics' totals, weekdays with calls, codes, and the profile
    totals, days, codes, profile, found = [], [], [], [], {"ind": set(), "band": set(), "month": set()}
    for name, f in mo.csvs("day and time"):
        df = read_csv(f, "Value", "Time_Category")
        found["ind"] |= set(df["Indicator"].unique())
        found["band"] |= set(df["Time_Category"].unique())
        df["DAY"] = pd.to_datetime(df["Date"], format="%Y-%m-%d")
        found["month"] |= set(df["DAY"].dt.strftime("%Y-%m").unique())
        calls = df["Indicator"] == "CBT001"
        notes["calls"] += df.loc[calls, "Value"].sum()
        gone = df["PRACTICE_CODE"] == UNASSIGNED
        notes["unassigned"] += df.loc[gone & calls, "Value"].sum()
        df, calls = df[~gone], calls[~gone]
        totals.append(df.groupby(["PRACTICE_CODE", "Indicator"])["Value"].sum())
        weekday = df["DAY"].dt.weekday
        busy = df[calls & (weekday < 5) & (df["Value"] > 0)]
        days.append(busy[["PRACTICE_CODE", "Date"]].drop_duplicates())
        codes.append(df[["PRACTICE_CODE", *CODES]].drop_duplicates("PRACTICE_CODE"))
        p = df[df["Indicator"].isin(["CBT001", "CBT004"])].assign(WEEKDAY=weekday)
        profile.append(p.groupby(["PRACTICE_CODE", "WEEKDAY", "Time_Category", "Indicator"])["Value"].sum())
    if not totals:
        raise SystemExit(f"{where}: no Day and Time CSVs found in {[f.name for f in mo.files]}")
    check(found["ind"], measures.INDICATORS, "metrics", where)
    check(found["band"], measures.BANDS, "time bands", where)
    if found["month"] != {mo.month.strftime("%Y-%m")}:
        raise SystemExit(f"{where}: the Day and Time files have dates in {sorted(found['month'])}")

    wide = pd.concat(totals).groupby(level=[0, 1]).sum().unstack(fill_value=0)
    wide = wide.reindex(columns=measures.INDICATORS, fill_value=0)
    wide["WEEKDAYS"] = pd.concat(days).drop_duplicates().groupby("PRACTICE_CODE").size()
    wide["WEEKDAYS"] = wide["WEEKDAYS"].fillna(0).astype(int)
    code_df = pd.concat(codes).drop_duplicates("PRACTICE_CODE", keep="last").set_index("PRACTICE_CODE")
    wide = wide.join(code_df)

    # Durations: the wait and call-length buckets
    parts, found_b = [], {k: set() for k in measures.BUCKETS}
    for name, f in mo.csvs("durations"):
        df = read_csv(f, "Value", "Duration")
        df = df[df["Indicator"].isin(list(measures.BUCKETS)) & (df["PRACTICE_CODE"] != UNASSIGNED)]
        for k in measures.BUCKETS:
            found_b[k] |= set(df.loc[df["Indicator"] == k, "Duration"].unique())
        parts.append(df.groupby(["PRACTICE_CODE", "Indicator", "Duration"])["Value"].sum())
    if not parts:
        raise SystemExit(f"{where}: no Durations CSVs found in {[f.name for f in mo.files]}")
    for k, known in measures.BUCKETS.items():
        # every bucket must be one we know; the short ones ("0") needn't all be there
        check(found_b[k], known, f"{k} buckets", where, need=[b for b in known if b not in ("0", "0_10")])
    b = pd.concat(parts).groupby(level=[0, 1, 2]).sum().reset_index()
    b["COL"] = [measures.bucket_col(k, d) for k, d in zip(b["Indicator"], b["Duration"])]
    buckets = b.pivot_table(index="PRACTICE_CODE", columns="COL", values="Value", aggfunc="sum", fill_value=0)
    wide = wide.join(buckets.reindex(columns=measures.BUCKET_COLS, fill_value=0), how="left")
    wide[measures.BUCKET_COLS] = wide[measures.BUCKET_COLS].fillna(0)

    wide = wide.reset_index().rename(columns={"PRACTICE_CODE": "GP_CODE", "index": "GP_CODE"})
    wide["MONTH"] = mo.month.isoformat()
    wide["SOURCE"] = mo.files[0].name
    prof = pd.concat(profile).groupby(level=[0, 1, 2, 3]).sum().unstack(fill_value=0).reset_index()
    prof = prof.rename(columns={"PRACTICE_CODE": "GP_CODE", "Time_Category": "BAND", "CBT001": "CALLS", "CBT004": "MISSED"})
    prof = prof[prof["GP_CODE"] != UNASSIGNED]
    prof.insert(0, "MONTH", mo.month.isoformat())
    return wide[MONTHLY_COLS], prof[["MONTH", "GP_CODE", "WEEKDAY", "BAND", "CALLS", "MISSED"]], notes


# SECTION 4: The participation list (newest monthly edition)

PART_COLS = {"GP Code": "GP_CODE", "GP Name": "GP_NAME", "ICB Code": "ICB_CODE",
             "Agreed to Participate": "AGREED", "Included in the publication": "INCLUDED",
             "unallocated": "UNALLOCATED", "List of open and active practices": "ACCOUNT"}


def participation() -> pd.DataFrame | None:
    files = sorted(RAW_DIR.glob("*.xlsx"), key=lambda f: parse_month_slug(f.name.split("_", 1)[0]) or date.min)
    if not files:
        return None
    f = files[-1]
    raw = pd.read_excel(f, sheet_name=None, header=None)
    for sheet in raw.values():
        hit = sheet.index[sheet.astype(str).apply(lambda r: r.str.strip().eq("GP Code").any(), axis=1)]
        if len(hit):
            df = sheet.iloc[hit[0] + 1:].copy()
            df.columns = [str(c).strip() for c in sheet.iloc[hit[0]]]
            break
    else:
        raise SystemExit(f"{f.name}: no 'GP Code' column found")
    out = pd.DataFrame()
    for start, name in PART_COLS.items():
        col = next((c for c in df.columns if start.lower() in c.lower()), None)
        if col is None:
            raise SystemExit(f"{f.name}: no column like '{start}' (columns: {list(df.columns)})")
        out[name] = df[col].astype(str).str.strip()
    out = out[out["GP_CODE"].str.match(r"^[A-Z]\d{5}$")]
    for k in ["AGREED", "INCLUDED", "UNALLOCATED"]:
        out[k] = out[k].str.lower().eq("yes")
    out["MONTH"] = parse_month_slug(f.name.split("_", 1)[0]).isoformat()
    return out


# SECTION 5: The main job

def main():
    since = date(*map(int, settings.TELEPHONY_SINCE.split("-")), 1)
    months = months_found(since)
    if not months:
        raise SystemExit(f"No telephony files in {RAW_DIR}. Run step1_download.py first.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    monthly, profiles = [], []
    for mo in months:
        wide, prof, notes = read_month(mo)
        share = notes["unassigned"] / notes["calls"] if notes["calls"] else 0
        print(f"{mo.month:%b %Y}: {len(wide):,} practices, {notes['calls']:,.0f} calls "
              f"({share:.1%} on shared accounts, left out)")
        monthly.append(wide)
        profiles.append(prof)

    m = pd.concat(monthly, ignore_index=True)
    m.to_csv(OUT_DIR / "telephony_monthly.csv", index=False)
    print(f"Saved {OUT_DIR / 'telephony_monthly.csv'} ({len(m):,} practice-months)")
    p = pd.concat(profiles, ignore_index=True)
    p.to_csv(OUT_DIR / "telephony_profile.csv.gz", index=False)
    print(f"Saved {OUT_DIR / 'telephony_profile.csv.gz'} ({len(p):,} rows)")
    part = participation()
    if part is None:
        print("Note: no participation list found (monthly editions only), so the page can't say why a practice has no data")
        (OUT_DIR / "telephony_participation.csv").unlink(missing_ok=True)
    else:
        part.to_csv(OUT_DIR / "telephony_participation.csv", index=False)
        print(f"Saved {OUT_DIR / 'telephony_participation.csv'} ({len(part):,} practices, {part['MONTH'].iloc[0][:7]})")
    print("Next: run step3_make_bundle.py")


if __name__ == "__main__":
    main()

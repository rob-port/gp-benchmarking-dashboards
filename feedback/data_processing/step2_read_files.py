"""
Step 2 of 3: read the downloaded GP Friends and Family Test files into one tidy dataset
Author: Rob Porteous
Date: 19/12/2026
reads:  data/feedback/raw/   (from step1_download.py)
output: data/feedback/processed/feedback_monthly.csv
          one row per practice per month for all of England: its status (figures published,
          suppressed for fewer than 5 responses, or no data sent), list size, responses, the
          answers (very good ... don't know) and how the responses were collected

Description:
1. Reads each month's "Practices" sheet. Its two header rows name the columns; the answers and
   collection methods are checked against measures.py, and the run stops if they've changed
   (NHS England has changed the files, and a figure would quietly be wrong).
2. Keeps a practice's answers only when they add up to its responses ("-" counts as 0, as in
   NHS England's own totals).
3. Checks the answers add up to the file's own "Selection (excluding suppressed data)" totals.
No internet needed.

Next: step3_make_bundle.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path

import openpyxl
import pandas as pd

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "feedback" / "raw"
OUT_DIR = PROJECT_ROOT / "data" / "feedback" / "processed"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import month_slug, parse_month_slug

# the measures' definitions: measures.py, next to this script (by its full name, as other
# topics have a measures.py too)
from feedback.data_processing import measures

CODE = re.compile(r"^[A-Z0-9]{6}$")
COLS = ["MONTH", "GP_CODE", "GP_NAME", "ICB_CODE", "LIST", "STATUS", "RESPONSES",
        *measures.ANSWER_COLS, *measures.MODE_COLS, "SOURCE"]


def label(v) -> str:
    """A header cell as plain words: "Tablet/\\nKiosk" -> "Tablet/Kiosk"."""
    return re.sub(r"\s*/\s*", "/", " ".join(str(v or "").split()))


def number(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def count(v):
    """An answer or collection method count: "-" is NHS England's zero."""
    return 0 if isinstance(v, str) and v.strip() == "-" else number(v)


# SECTION 2: Reading one month

def read_month(f: Path, month: date) -> tuple[pd.DataFrame, dict]:
    """(practice rows, the file's own totals for the practices not suppressed) for one month."""
    where = f.name
    wb = openpyxl.load_workbook(f, read_only=True, data_only=True)
    sheet = next((wb[s] for s in wb.sheetnames if s.strip().lower() == "practices"), None)
    if sheet is None:
        raise SystemExit(f"{where}: no 'Practices' sheet (sheets: {wb.sheetnames})")
    rows = sheet.iter_rows(values_only=True)
    head = None
    for r in rows:
        if any(label(c) == "Practice Code" for c in r):
            head = [label(c) for c in r]
            break
    if head is None:
        raise SystemExit(f"{where}: no 'Practice Code' header")
    sub = [label(c) for c in next(rows)]
    col = {}
    for name in ["ICB Code", "Practice Code", "Name", "Practice List Size", "Total Responses",
                 "Percentage Positive", "Breakdown of Responses", "Mode of Collection"]:
        if name not in head:
            raise SystemExit(f"{where}: no '{name}' column (columns: {[h for h in head if h]})")
        col[name] = head.index(name)
    a0, m0 = col["Breakdown of Responses"], col["Mode of Collection"]
    found_a = sub[a0:a0 + len(measures.ANSWERS)]
    found_m = sub[m0:m0 + len(measures.MODES)]
    if found_a != measures.ANSWERS or found_m != measures.MODES:
        raise SystemExit(f"{where}: answers {found_a} / collection methods {found_m} aren't "
                         f"{measures.ANSWERS} / {measures.MODES}. NHS England may have changed the files: "
                         "update feedback/data_processing/measures.py.")

    out, totals, bad_answers = [], None, 0
    for r in rows:
        if any(str(c or "").strip().startswith("Selection") for c in r[:a0]):   # the file's totals for the practices not suppressed
            totals = dict(zip(measures.ANSWER_COLS, (number(v) for v in r[a0:a0 + len(measures.ANSWERS)])))
            continue
        code = str(r[col["Practice Code"]] or "").strip().upper()
        if not CODE.match(code):
            continue
        resp, pct = r[col["Total Responses"]], r[col["Percentage Positive"]]
        row = {"MONTH": month.isoformat(), "GP_CODE": code, "GP_NAME": str(r[col["Name"]] or "").strip(),
               "ICB_CODE": str(r[col["ICB Code"]] or "").strip(), "LIST": number(r[col["Practice List Size"]]),
               "SOURCE": f.name}
        if number(resp) is None:   # "no data"
            row.update(STATUS=measures.NO_DATA, RESPONSES=None)
        elif pct == "*":           # fewer than 5 responses: only the count is published
            row.update(STATUS=measures.SUPPRESSED, RESPONSES=resp)
        else:
            row.update(STATUS=measures.SUBMITTED, RESPONSES=resp)
            answers = [count(v) for v in r[a0:a0 + len(measures.ANSWERS)]]
            if None not in answers and sum(answers) == resp:
                row.update(zip(measures.ANSWER_COLS, answers))
            else:
                bad_answers += 1
            modes = [count(v) for v in r[m0:m0 + len(measures.MODES)]]
            if None not in modes:
                row.update(zip(measures.MODE_COLS, modes))
        out.append(row)
    if not out:
        raise SystemExit(f"{where}: no practices found")
    return pd.DataFrame(out).reindex(columns=COLS), {"totals": totals, "badAnswers": bad_answers}


# SECTION 3: The main job

def files_found(since: date) -> list[tuple[date, Path]]:
    """Each month's GP data file, oldest first (the newest copy, if there are two)."""
    by_month = {}
    for f in sorted(RAW_DIR.glob("*.xls*")):
        m = parse_month_slug(f.name.split("_", 1)[0])
        if m and m >= since:
            by_month[m] = f
    return sorted(by_month.items())


def main():
    since = date(*map(int, settings.FEEDBACK_SINCE.split("-")), 1)
    files = files_found(since)
    if not files:
        raise SystemExit(f"No FFT files in {RAW_DIR}. Run step1_download.py first.")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    parts = []
    for month, f in files:
        df, info = read_month(f, month)
        ok = df[df["STATUS"] == measures.SUBMITTED]
        ours = ok[measures.ANSWER_COLS].sum()
        if info["totals"] is None:
            raise SystemExit(f"{f.name}: no 'Selection (excluding suppressed data)' totals row to check against")
        theirs = pd.Series(info["totals"], dtype=float).reindex(ours.index)
        if (ours - theirs).abs().max() > 0.5:
            raise SystemExit(f"{f.name}: the practices' answers add up to {ours.to_dict()}, but the file's totals "
                             f"are {theirs.to_dict()}. NHS England may have changed the files.")
        print(f"{month:%b %Y}: {len(df):,} practices, {len(ok):,} with figures, "
              f"{(df['STATUS'] == measures.SUPPRESSED).sum():,} under 5 responses, "
              f"{(df['STATUS'] == measures.NO_DATA).sum():,} no data; {df['RESPONSES'].sum():,.0f} responses"
              + (f"; {info['badAnswers']} whose answers don't add up (left out)" if info["badAnswers"] else ""))
        parts.append(df)
    m = pd.concat(parts, ignore_index=True)
    m.to_csv(OUT_DIR / "feedback_monthly.csv", index=False)
    print(f"Saved {OUT_DIR / 'feedback_monthly.csv'} ({len(m):,} practice-months)")
    print("Next: run step3_make_bundle.py")


if __name__ == "__main__":
    main()

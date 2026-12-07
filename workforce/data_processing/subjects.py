"""
Who the workforce benchmarking is about: the practices, their figures added together, their
ICB and PCN, and the local authority used for the local comparator group
Author: Rob Porteous
Date: 26/11/2026

Use from steps 3 and 4:
    import subjects
    subjects.add_arguments(parser)     # --practices, --la, --group-name
    subjects.choose_from(parser.parse_args())

Description:
choose() fills in config.py's SECTION 1 settings from the data, so every step uses the same:
1. PRACTICES: each practice's name, from its latest month in practice_month.csv.gz (step 3).
2. HOME_ICB and HOME_PCN: the first practice's latest ICB and PCN. Practices in another ICB
   are still benchmarked, against the first practice's ICB, with a note.
3. LOCAL_LA: the local authority for the local comparator group: --la (a name such as
   "Bristol, City of", or a code such as E06000023), or else the one the first practice's main
   surgery is in. Local authorities come from data/workforce/lookups/practice_postcode_la.csv
   (step 2); without it there's no local group.
4. COMBINED and SUBJECT_NAMES: the practices added together (only when there are two or more),
   named from --group-name or config.GROUP_NAMES.
5. LABELS: the wording the CSVs, the summary and the dashboard use for all of the above.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd

import config as C

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR.parent.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
PRACTICE_MONTH = DATA_DIR / "processed" / "practice_month.csv.gz"
POSTCODE_LA = DATA_DIR / "lookups" / "practice_postcode_la.csv"

sys.path.insert(0, str(SCRIPT_DIR.parent.parent))   # so the shared helpers in common/ can be imported
from common.practices import nice_name, short_icb


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--practices", nargs="+", metavar="CODE", default=C.DEFAULT_PRACTICES,
                   help=f"practice codes to benchmark (default {' '.join(C.DEFAULT_PRACTICES)})")
    p.add_argument("--la", help="local authority for the local comparator group: a name (e.g. 'Bristol, City of') "
                   "or code (e.g. E06000023); default: the one the first practice is in")
    p.add_argument("--group-name", help="short name for the practices together, e.g. BrisDoc "
                   "(default: from config.GROUP_NAMES, otherwise 'selected')")


def choose_from(args: argparse.Namespace) -> None:
    choose(args.practices, args.la, args.group_name)


def practice_las() -> pd.Series:
    """Practice code -> local authority name (blank if the lookups aren't there)."""
    from practice_table import lookups   # here, not at the top, as practice_table needs config's settings
    return lookups()["la"]


def find_la(wanted: str) -> str:
    """The local authority's name as in the lookup, from its name (any capitals) or code."""
    if not POSTCODE_LA.exists():
        raise SystemExit(f"--la needs {POSTCODE_LA.name}. Run step2_get_lookups.py first.")
    la = pd.read_csv(POSTCODE_LA, dtype=str, usecols=["LA_CODE", "LA_NAME"]).dropna().drop_duplicates()
    w = wanted.strip().lower()
    hit = la[la["LA_NAME"].str.lower().eq(w) | la["LA_CODE"].str.lower().eq(w)]
    if hit.empty:
        close = sorted(la.loc[la["LA_NAME"].str.lower().str.contains(re.escape(w)), "LA_NAME"].unique())
        raise SystemExit(f"No local authority called '{wanted}' has GP practices."
                         + (f" Did you mean: {'; '.join(close[:10])}?" if close else
                            " Give the name as the ONS writes it, e.g. 'Bristol, City of', or its code."))
    return hit["LA_NAME"].iloc[0]


def area_short_name(la: str) -> str:
    """'Bristol, City of' -> 'Bristol'; 'Herefordshire, County of' -> 'Herefordshire'."""
    return re.sub(r", (City|County) of$", "", la)


def choose(codes: list[str], la: str | None = None, group_name: str | None = None) -> None:
    codes = list(dict.fromkeys(c.strip().upper() for c in codes))
    if not PRACTICE_MONTH.exists():
        raise SystemExit(f"Couldn't find {PRACTICE_MONTH}. Run step3_load.py first.")
    p = (pd.read_csv(PRACTICE_MONTH, dtype=str, usecols=["MONTH", "PRAC_CODE", "PRAC_NAME", "PCN_CODE", "PCN_NAME",
                                                           "ICB_CODE", "ICB_NAME"])
         .sort_values("MONTH").groupby("PRAC_CODE").last())
    missing = [c for c in codes if c not in p.index]
    if missing:
        raise SystemExit(f"Not in the workforce data: {', '.join(missing)}. Check the practice codes.")

    # 1-2. The practices, and the first one's ICB and PCN
    C.PRACTICES = {c: nice_name(p.at[c, "PRAC_NAME"]) for c in codes}
    first = p.loc[codes[0]]
    C.HOME_ICB, C.HOME_PCN = first["ICB_CODE"], first["PCN_CODE"]
    elsewhere = [c for c in codes if p.at[c, "ICB_CODE"] != C.HOME_ICB]
    if elsewhere:
        print(f"Note: {', '.join(elsewhere)} not in {first['ICB_NAME']} (the first practice's ICB); "
              "they're compared with it all the same")

    # 3. The local authority
    if la:
        C.LOCAL_LA = find_la(la)
    else:
        found = practice_las().get(codes[0])
        C.LOCAL_LA = found if isinstance(found, str) else None
        if C.LOCAL_LA is None:
            print(f"Note: no local authority found for {codes[0]} (run step2_get_lookups.py), so there's no local group")

    # 4. The practices added together, and its name
    group = group_name or C.GROUP_NAMES.get(frozenset(codes))
    n = len(codes)
    if n == 1:   # nothing is added together, so every label is just the practice
        combined = all_of = practices_title = possessive = C.PRACTICES[codes[0]]
    elif group:
        combined = f"{group} (both practices)" if n == 2 else f"{group} ({n} practices)"
        all_of = f"Both {group} practices" if n == 2 else f"All {n} {group} practices"
        practices_title, possessive = f"{group} practices", f"{group}'s practices"
    else:
        combined = all_of = "Both selected practices" if n == 2 else f"All {n} selected practices"
        practices_title, possessive = "Selected practices", "the selected practices"
    C.COMBINED = None if n == 1 else (re.sub(r"\W", "", group or "").upper() or "COMBINED")   # e.g. "BRISDOC"
    C.SUBJECT_NAMES = {**C.PRACTICES, **({C.COMBINED: combined} if C.COMBINED else {})}

    # 5. The wording
    C.LABELS = {
        "local": area_short_name(C.LOCAL_LA) if C.LOCAL_LA else None,
        "localArea": C.AREA_DESCRIPTIONS.get(C.LOCAL_LA, f"the {C.LOCAL_LA} local authority area") if C.LOCAL_LA else None,
        "icb": C.ICB_SHORT_NAMES.get(C.HOME_ICB, short_icb(first["ICB_NAME"])),
        "icbFull": first["ICB_NAME"],
        "pcn": nice_name(first["PCN_NAME"]),
        "practices": practices_title,      # e.g. "BrisDoc practices"
        "practicesOf": possessive,         # e.g. "BrisDoc's practices"
        "combined": combined,              # e.g. "BrisDoc (both practices)"
        "allOf": all_of,                   # e.g. "Both BrisDoc practices"
    }

"""
Step 2: download the lookups the benchmarking needs besides the workforce files themselves
Author: Rob Porteous
Date: 26/11/2026
inputs: --payments-year <e.g. 2024-25; default the newest published>  --force (download everything again)
output: data/workforce/lookups/
          epraccur.csv                 NHS ODS: every GP practice's address, postcode, status
          practice_imd2025.csv         OHID Fingertips: IMD 2025 score of each practice's
                                       registered population (indicator 94240)
          payments_<year>_practice.csv NHS Payments to General Practice: includes the average
                                       number of weighted patients (Carr-Hill global sum
                                       weighting) per practice for the financial year
          payments_<year>_pcn.csv      the same publication's PCN-level file
          practice_postcode_la.csv     each practice postcode's local authority, LSOA and
                                       ward (from postcodes.io, which republishes the ONS
                                       Postcode Directory)

Description:
Each lookup is saved and reused. The practice list (epraccur) and the postcode lookup are
downloaded again once they're older than common/settings.py LOOKUP_MAX_AGE_DAYS, so new and
moved practices get a local authority; once a month the newest year of NHS Payments to
General Practice is looked for. --force fetches everything again. ../README.md lists where
each one comes from.

Next: step3_load.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import io
import re
import sys
import time
from pathlib import Path

from datetime import date

import pandas as pd
import requests

SCRIPT_DIR = Path(__file__).resolve().parent

sys.path.insert(0, str(SCRIPT_DIR.parent.parent))   # so the shared helpers in common/ can be imported
from common import settings
from common.web import LinkCollector
DATA_DIR = SCRIPT_DIR.parent.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
LOOKUPS = DATA_DIR / "lookups"
HEADERS = {"User-Agent": "Mozilla/5.0 (GP workforce data scraper; personal use)"}

EPRACCUR_URL = "https://www.odsdatasearchandexport.nhs.uk/api/getReport?report=epraccur"
# epraccur has no header row; these are the first 12 of its columns (ODS report specification)
EPRACCUR_COLS = ["ORG_CODE", "NAME", "NATIONAL_GROUPING", "HIGH_LEVEL_HEALTH_GEOGRAPHY", "ADDRESS_1",
                 "ADDRESS_2", "ADDRESS_3", "ADDRESS_4", "ADDRESS_5", "POSTCODE", "OPEN_DATE", "CLOSE_DATE",
                 "STATUS_CODE", "ORG_SUB_TYPE_CODE", "COMMISSIONER", "JOIN_PARENT_DATE", "LEFT_PARENT_DATE",
                 "CONTACT_TELEPHONE", "NULL_1", "NULL_2", "NULL_3", "AMENDED_RECORD", "NULL_4",
                 "PROVIDER_PURCHASER", "NULL_5", "PRESCRIBING_SETTING", "NULL_6"]
FINGERTIPS_IMD = ("https://fingertips.phe.org.uk/api/all_data/csv/by_indicator_id"
                  "?indicator_ids=94240&child_area_type_id=7&parent_area_type_id=15")
PAYMENTS_PAGE = ("https://digital.nhs.uk/data-and-information/publications/statistical/"
                 "nhs-payments-to-general-practice/england-{year}")
POSTCODES_IO = "https://api.postcodes.io/postcodes"


# SECTION 2: One function per lookup

def get_epraccur(s: requests.Session) -> pd.DataFrame:
    r = s.get(EPRACCUR_URL, headers=HEADERS, timeout=120)
    r.raise_for_status()
    d = pd.read_csv(io.BytesIO(r.content), header=None, dtype=str, encoding="latin1")
    d.columns = EPRACCUR_COLS[: d.shape[1]] + [f"COL_{i}" for i in range(len(EPRACCUR_COLS), d.shape[1])]
    return d


def get_imd(s: requests.Session) -> pd.DataFrame:
    r = s.get(FINGERTIPS_IMD, headers=HEADERS, timeout=300)
    r.raise_for_status()
    d = pd.read_csv(io.BytesIO(r.content), low_memory=False)
    d = d[d["Area Type"].astype(str).str.contains("GP", case=False)]
    return (d.rename(columns={"Area Code": "PRAC_CODE", "Area Name": "PRAC_NAME", "Value": "IMD2025_SCORE",
                              "Time period": "PERIOD", "Parent Code": "PCN_CODE"})
             [["PRAC_CODE", "PRAC_NAME", "PCN_CODE", "PERIOD", "IMD2025_SCORE"]])


def get_payments(s: requests.Session, year: str) -> dict[str, bytes] | None:
    """The year's practice- and PCN-level CSVs; None if that year isn't published yet."""
    r = s.get(PAYMENTS_PAGE.format(year=year), headers=HEADERS, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    p = LinkCollector()
    p.feed(r.text)
    out = {}
    for href, text in p.links:
        if href and href.lower().endswith(".csv"):
            kind = "practice" if re.search(r"practice level", text, re.I) else "pcn" if re.search(r"pcn level", text, re.I) else None
            if kind:
                out[kind] = s.get(href, headers=HEADERS, timeout=300).content
    return out or None   # (a page for a year not out yet has no files)


def get_postcode_la(s: requests.Session, postcodes: list[str]) -> pd.DataFrame:
    """Look up postcodes 100 at a time (postcodes.io's limit)."""
    rows = []
    pcs = sorted({str(p).strip().upper() for p in postcodes if isinstance(p, str) and p.strip()})
    for i in range(0, len(pcs), 100):
        r = s.post(POSTCODES_IO, json={"postcodes": pcs[i:i + 100]}, headers=HEADERS, timeout=60)
        r.raise_for_status()
        for item in r.json()["result"]:
            res = item["result"] or {}
            codes = res.get("codes", {})
            rows.append({"POSTCODE": item["query"], "LA_CODE": codes.get("admin_district"),
                         "LA_NAME": res.get("admin_district"), "LSOA21_CODE": codes.get("lsoa21") or codes.get("lsoa"),
                         "WARD_CODE": codes.get("admin_ward"), "WARD_NAME": res.get("admin_ward"),
                         "FOUND": bool(res)})
        time.sleep(0.2)
    return pd.DataFrame(rows)


# SECTION 3: Saving them

def financial_years(today: date) -> list[str]:
    """The financial years whose payments could be out, newest first: '2025-26', '2024-25' ..."""
    last_end = today.year if today.month >= 4 else today.year - 1   # the latest year that has ended
    return [f"{y - 1}-{str(y)[2:]}" for y in range(last_end, last_end - 4, -1)]


def age_days(f: Path) -> float:
    return (time.time() - f.stat().st_mtime) / 86400


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--payments-year", help="financial year of NHS Payments to General Practice, e.g. 2024-25 "
                   "(default: the newest published)")
    p.add_argument("--force", action="store_true", help="download again even if saved recently")
    a = p.parse_args()
    LOOKUPS.mkdir(parents=True, exist_ok=True)
    s = requests.Session()
    max_age = settings.LOOKUP_MAX_AGE_DAYS

    # The practice list and the postcode lookup go out of date as practices open, close and
    # move, so they're downloaded again once they're over a month old (LOOKUP_MAX_AGE_DAYS)
    def need(name, refresh=True):
        f = LOOKUPS / name
        if f.exists() and not a.force and not (refresh and age_days(f) > max_age):
            print(f"  {name}: already have it")
            return None
        print(f"  {name}: downloading" + (" a newer copy" if f.exists() else ""))
        return f

    epraccur_new = False
    if f := need("epraccur.csv"):
        get_epraccur(s).to_csv(f, index=False)
        epraccur_new = True
    if f := need("practice_imd2025.csv", refresh=False):   # IMD 2025 doesn't change
        get_imd(s).to_csv(f, index=False)

    # Payments: the year asked for, or else the newest published (looked for once a month)
    # (when it last looked is noted outside the lookups folder, so looking isn't "new data")
    saved_years = sorted(f.name.split("_")[1] for f in LOOKUPS.glob("payments_*_practice.csv"))
    looked = DATA_DIR / ".payments_checked"
    if a.payments_year:
        years = [] if (LOOKUPS / f"payments_{a.payments_year}_practice.csv").exists() and not a.force else [a.payments_year]
    elif a.force or not saved_years or not looked.exists() or age_days(looked) > max_age:
        years = [y for y in financial_years(date.today()) if not saved_years or y > saved_years[-1] or a.force]
        looked.touch()   # don't look again until next month
    else:
        years = []
    for year in years:
        got = get_payments(s, year)
        if got is None:
            print(f"  payments {year}: not published yet")
            if a.payments_year:
                raise SystemExit(f"No NHS Payments to General Practice page for {year}")
            continue
        print(f"  payments {year}: downloaded")
        for kind, content in got.items():
            (LOOKUPS / f"payments_{year}_{kind}.csv").write_bytes(content)
        break
    if not years:
        print(f"  payments: already have {', '.join(saved_years) or 'none'}")

    f = LOOKUPS / "practice_postcode_la.csv"
    if f.exists() and not (a.force or epraccur_new):
        print(f"  {f.name}: already have it")
    else:   # made again whenever the practice list is new
        print(f"  {f.name}: looking up practice postcodes")
        # Postcodes of the practices in the workforce data (step 3), or else every active GP
        # practice in ODS (status ACTIVE, role RO76 = GP practice)
        ep = pd.read_csv(LOOKUPS / "epraccur.csv", dtype=str)
        pm = DATA_DIR / "processed" / "practice_month.csv.gz"
        if pm.exists():
            codes = set(pd.read_csv(pm, usecols=["PRAC_CODE"], dtype=str)["PRAC_CODE"])
            pcs = ep.loc[ep["ORG_CODE"].isin(codes), "POSTCODE"]
        else:
            pcs = ep.loc[ep["STATUS_CODE"].eq("ACTIVE") & ep["PRESCRIBING_SETTING"].eq("RO76"), "POSTCODE"]
        get_postcode_la(s, pcs.tolist()).to_csv(f, index=False)
    print(f"Lookups are in {LOOKUPS}")


if __name__ == "__main__":
    main()

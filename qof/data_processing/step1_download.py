"""
Step 1: download NHS England's yearly Quality and Outcomes Framework (QOF) raw data files
Author: Rob Porteous
Date: 17/12/2026
inputs: --start <YYYY-YY> --end <YYYY-YY>
output: data/qof/raw/<year>_<file name>.zip, e.g. data/qof/raw/2025-26_QOF_2526_v2.zip

Description:
1. For each QOF year (April to March), from the newest (the current financial year, or --end)
   back to --start (default: common/settings.py QOF_SINCE), opens the publication page:
   https://digital.nhs.uk/data-and-information/publications/statistical/
       quality-and-outcomes-framework-achievement-prevalence-and-exceptions-data/<year>
2. Finds the link "Raw data .csv files" (the file addresses contain random folder names, so
   they have to be read from the page) and downloads the zip. It holds every practice's
   achievement, prevalence, the indicator list and the practices' ICBs.
3. Years already in the raw folder aren't downloaded again (the page isn't even opened),
   except that the newest years' pages (common/settings.py RECHECK_EDITIONS) are always
   checked: if NHS England has replaced the file (e.g. ..._v2.zip), the new one replaces ours.
   Each page's publication date is noted in raw/published.json, for the dashboard's header.
4. Stops with an error (STALE DATA) if the newest year found ended longer ago than
   common/settings.py MAX_LAG_MONTHS["qof"] allows: the pages or links have probably moved.
A year's results come out in late summer, so the current year's page usually isn't there yet.

The years and file layouts follow Bennett Institute's QOF pipeline
(https://github.com/bennettoxford/qof, MIT licence).

Next: step2_read_zips.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "qof" / "raw"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh
from common.web import download, get_page, update_record

# Publication page address; {year} becomes e.g. "2025-26"
BASE_URL = ("https://digital.nhs.uk/data-and-information/publications/statistical/"
            "quality-and-outcomes-framework-achievement-prevalence-and-exceptions-data/{year}")
HEADERS = {"User-Agent": "Mozilla/5.0 (GP QOF data scraper; personal use)"}  # says who is asking
LINK_TEXT = re.compile(r"raw\s+data", re.I)          # "QOF 2025-26: Raw data .csv files"
LINK_NAME = re.compile(r"qof[^/]*\.zip$", re.I)      # fallback: e.g. QOF_2526_v2.zip


# SECTION 2: Small tools

def year_name(start: int) -> str:
    """2025 -> '2025-26', the financial year starting in April 2025."""
    return f"{start}-{(start + 1) % 100:02d}"


def parse_year(s: str) -> int:
    """'2025-26' -> 2025."""
    m = re.fullmatch(r"(\d{4})-(\d{2})", s.strip())
    if not m or (int(m.group(1)) + 1) % 100 != int(m.group(2)):
        raise argparse.ArgumentTypeError(f"{s!r} isn't a financial year like 2025-26")
    return int(m.group(1))


def year_end(start: int) -> date:
    """The last month of a QOF year: 2025 -> 1 March 2026."""
    return date(start + 1, 3, 1)


def find_zip(links: list[tuple[str, str]]) -> str | None:
    """The link to a year's raw data zip, or None."""
    zips = [(h, t) for h, t in links if h and h.lower().endswith(".zip")]
    for href, text in zips:
        if LINK_TEXT.search(text):
            return href
    for href, _ in zips:   # fallback: match on file name if the link text has changed
        if LINK_NAME.search(href):
            return href
    return None


def saved(year: str) -> Path | None:
    cached = sorted(RAW_DIR.glob(f"{year}_*.zip"))
    return cached[0] if cached else None


def get_year(session: requests.Session, year: str, recheck: bool = False) -> Path | None:
    """A year's zip: the saved copy if there is one, otherwise downloaded (None if it isn't
    out yet, or the page layout changed). With `recheck` the page is opened anyway, and a file
    NHS England has since replaced is downloaded in place of the saved one."""
    old = saved(year)
    if old:
        print(f"    using saved {old.name}")
        if not recheck:
            return old
    page = get_page(session, BASE_URL.format(year=year), HEADERS)
    if page is None:
        return old
    url = find_zip(page.links)
    if not url:
        return old
    update_record(RAW_DIR, year, published=page.published)
    name = f"{year}_{Path(url).name}"
    if old and old.name == name:
        return old
    if old:
        print(f"    NHS England has replaced {old.name} with {Path(url).name}: downloading the new one")
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    got = download(session, url, RAW_DIR / name, HEADERS)
    if old:
        old.unlink()
    time.sleep(1)  # be polite to the server
    return got


# SECTION 3: The main job

def run(start: int, end: int | None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    today = date.today()
    year = end if end is not None else (today.year if today.month >= 4 else today.year - 1)
    got, missing, newest = [], [], None
    while year >= start:
        name = year_name(year)
        print(f"QOF {name}")
        path = get_year(session, name, recheck=len(got) + len(missing) < settings.RECHECK_EDITIONS)
        if path is None:
            print("    not found (not published yet, or page layout changed)")
            missing.append(name)
        else:
            newest = newest if newest is not None else year
            got.append(path)
        year -= 1

    if missing:
        print("\nYears not found: " + ", ".join(missing))
    if not got:
        raise SystemExit("No years found. Check your internet connection, or the --start / --end years.")
    if end is None:   # asked for the latest, so it must be recent
        check_fresh(year_end(newest), settings.MAX_LAG_MONTHS["qof"], "a QOF year")
    print(f"\n{len(got)} files in {RAW_DIR}")
    print("Next: run step2_read_zips.py")


# SECTION 4: Command-line options

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", type=parse_year, default=parse_year(settings.QOF_SINCE),
                   help=f"earliest year, e.g. 2019-20 (default {settings.QOF_SINCE}, from common/settings.py)")
    p.add_argument("--end", type=parse_year, help="latest year, e.g. 2025-26 (default: the current financial year; "
                   "skipped if not yet published)")
    a = p.parse_args()
    run(a.start, a.end)


if __name__ == "__main__":
    main()

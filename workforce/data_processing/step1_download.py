"""
Step 1: download the NHS "General Practice Workforce" practice-level files, and the
"Primary Care Network Workforce" individual-level files
Author: Rob Porteous
Date: 26/11/2026
inputs: --months <how many monthly editions, counting back from --latest> --latest <YYYY-MM>
output: data/workforce/raw/practice/GPWPracticeCSV.<MMYYYY>.zip
        data/workforce/raw/pcn/PCNWFIndividualCSV.<MMYYYY>.zip

Description:
1. For each month, opens the two publication pages, e.g.
   https://digital.nhs.uk/data-and-information/publications/statistical/
       general-and-personal-medical-services/31-october-2026
       primary-care-network-workforce/31-october-2026
   (the page is named after the last day of the month the figures are for).
2. Finds the "Practice-level CSVs" and "Individual-level CSV" links (the file addresses
   contain random folder names, so they have to be read from the page) and downloads them.
3. Files already in the raw folders aren't downloaded again, except that the newest months'
   pages (common/settings.py RECHECK_EDITIONS) are always checked, and a file NHS England has
   replaced (its name on the page changes) is downloaded again. Each page's publication date
   and file name are noted in the folder's published.json, for the dashboard's header.
4. Stops with an error (STALE DATA) if the newest practice-level month is older than
   common/settings.py MAX_LAG_MONTHS allows: the pages or links have probably moved.

The practice-level zip (about 6 MB) holds the "Detailed" CSV that step 3 reads. A plain
"... Practice Level - Detailed.csv" saved straight into raw/practice works too.

Next: step2_get_lookups.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import calendar
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

SCRIPT_DIR = Path(__file__).resolve().parent
WORKFORCE_DIR = SCRIPT_DIR.parent
DATA_DIR = WORKFORCE_DIR.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
RAW_PRACTICE = DATA_DIR / "raw" / "practice"
RAW_PCN = DATA_DIR / "raw" / "pcn"

sys.path.insert(0, str(WORKFORCE_DIR.parent))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh, month_add
from common.web import download, get_page, read_record, update_record

SERIES = {
    # name: (page address, link wording, file-name pattern, folder)
    "practice": ("https://digital.nhs.uk/data-and-information/publications/statistical/"
                 "general-and-personal-medical-services/{slug}",
                 re.compile(r"practice[\s-]*level\s+csv", re.I), re.compile(r"GPWPracticeCSV", re.I), RAW_PRACTICE),
    "pcn":      ("https://digital.nhs.uk/data-and-information/publications/statistical/"
                 "primary-care-network-workforce/{slug}",
                 re.compile(r"individual[\s-]*level\s+csv", re.I), re.compile(r"PCNWFIndividualCSV", re.I), RAW_PCN),
}
HEADERS = {"User-Agent": "Mozilla/5.0 (GP workforce data scraper; personal use)"}


# SECTION 2: Small tools

def page_slug(d: date) -> str:
    """1 October 2026 -> '31-october-2026' (the last day of the month)."""
    return f"{calendar.monthrange(d.year, d.month)[1]}-{d.strftime('%B').lower()}-{d.year}"


def find_file_url(session: requests.Session, series: str, month: date) -> tuple[str | None, date | None]:
    """The file's address on the month's page (None if not found), and the page's publication date."""
    url, text_pat, name_pat, folder = SERIES[series]
    page = get_page(session, url.format(slug=page_slug(month)), HEADERS)
    if page is None:
        return None, None
    files = [(h, t) for h, t in page.links if h and re.search(r"\.zip$", h, re.I)]
    for href, text in files:
        if text_pat.search(text):
            return href, page.published
    for href, _ in files:
        if name_pat.search(href):
            return href, page.published
    return None, page.published


# SECTION 3: Downloading every month

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--months", type=int, default=settings.WORKFORCE_MONTHS,
                   help="monthly editions to fetch, counting back from --latest (default 25: two year-on-year comparisons)")
    p.add_argument("--latest", default=None, help="latest month as YYYY-MM (default: the newest one published)")
    p.add_argument("--only", choices=list(SERIES), help="fetch just one of the two series")
    a = p.parse_args()

    today = date.today().replace(day=1)
    latest = date(*map(int, a.latest.split("-")), 1) if a.latest else month_add(today, -1)
    session = requests.Session()
    for series in ([a.only] if a.only else list(SERIES)):
        folder = SERIES[series][3]
        folder.mkdir(parents=True, exist_ok=True)
        prefix = "GPWPracticeCSV" if series == "practice" else "PCNWFIndividualCSV"
        print(f"\n{series}: {a.months} months back from {latest:%B %Y}")
        month, got, n, newest = latest, 0, 0, None
        while got < a.months and n < a.months + 6:     # allow a few unpublished months at the top
            n += 1
            dest, key = folder / f"{prefix}.{month:%m%Y}.zip", f"{month:%Y-%m}"
            # the newest months' pages are checked even if the file is saved, in case NHS England
            # has replaced it (its file name on the page changes)
            recheck = got < settings.RECHECK_EDITIONS
            if dest.exists() and not recheck:
                print(f"  {month:%b %Y}: already have it")
                got += 1
            else:
                file_url, published = find_file_url(session, series, month)
                if file_url:   # (pages for months not out yet already show their planned date)
                    update_record(folder, key, published=published)
                name = Path(file_url).name if file_url else None
                noted = read_record(folder).get(key, {}).get("file")
                if file_url is None:
                    print(f"  {month:%b %Y}: " + ("already have it (no file found on the page now)" if dest.exists()
                                                  else "not published (or no file found on the page)"))
                    got += dest.exists()
                elif dest.exists() and noted in (None, name):
                    print(f"  {month:%b %Y}: already have it")
                    update_record(folder, key, file=name)
                    got += 1
                else:
                    print(f"  {month:%b %Y}:" + (f" NHS England has replaced {noted} with {name}" if dest.exists() else ""))
                    download(session, file_url, dest, HEADERS)
                    update_record(folder, key, file=name)
                    got += 1
                    time.sleep(1)   # be polite to the NHS website
            if dest.exists():
                newest = newest or month
            month = month_add(month, -1)
        if series == "practice" and not a.latest:   # asked for the latest, so it must be recent
            check_fresh(newest, settings.MAX_LAG_MONTHS["workforce"], "a workforce month")
    print("\nNext: run workforce/data_processing/step2_get_lookups.py")


if __name__ == "__main__":
    main()

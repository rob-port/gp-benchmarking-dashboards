"""
Step 1 of 3: download NHS England's GP "Friends and Family Test" (FFT) data files
Author: Rob Porteous
Date: 19/12/2026
inputs: --since <YYYY-MM> --latest <YYYY-MM>
output: data/feedback/raw/<month>-<year>_<file name>, e.g.
          october-2026_friends-and-family-test-gp-data-october-2026.xlsm

Description:
Each month NHS England publishes one spreadsheet of GP FFT results: every practice's
responses, its answers (very good ... very poor, don't know) and how they were collected.
1. Finds each month's publication page from the links on NHS England's FFT data pages
   ("FFT GP – October 2026"); the page addresses aren't all in the same pattern, so they're
   read from the links. Months not linked are tried at the usual address:
   https://www.england.nhs.uk/publication/friends-and-family-test-data-<month>-<year>/
2. On each page, downloads the "FFT GP data" spreadsheet (not the submission checker).
3. Works back one month at a time from last month (or --latest) to --since (default
   common/settings.py FEEDBACK_SINCE). Files already in the raw folder aren't downloaded again,
   except that the newest editions' pages (common/settings.py RECHECK_EDITIONS) are always
   checked: a file NHS England has replaced is downloaded again. Each page's publication date
   is noted in raw/published.json, for the dashboard's header.
4. Stops with an error (STALE DATA) if the newest edition found is older than
   common/settings.py MAX_LAG_MONTHS["feedback"] allows: the pages or links have probably moved.

Next: step2_read_files.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path

import requests

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "feedback" / "raw"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh, month_add, month_slug, parse_month_slug
from common.web import LinkCollector, download, update_record

# The pages that link to each month's publication page: the newest, and the rest
INDEX_URLS = ["https://www.england.nhs.uk/fft/friends-and-family-test-data/",
              "https://www.england.nhs.uk/fft/friends-and-family-test-data/fft-data-historic/"]
# A month's publication page, if no index page links to it; {slug} becomes e.g. "october-2026"
PAGE_URL = "https://www.england.nhs.uk/publication/friends-and-family-test-data-{slug}/"
HEADERS = {"User-Agent": "Mozilla/5.0 (GP FFT data scraper; personal use)"}   # says who is asking

# The index pages' links: "FFT GP – October 2026" (not "FFT GP submission checker – ...")
INDEX_LINK = re.compile(r"^\s*FFT\s+GP\s*[–-]\s*([A-Za-z]+)\s+(\d{4})\s*$", re.I)
# The GP data spreadsheet on a publication page ("FFT GP data – October 2026")
DATA_SUFFIXES = (".xlsm", ".xlsx")
DATA_LINK = re.compile(r"\bgp\b", re.I)
NOT_DATA = re.compile(r"checker|submission", re.I)
# "Document first published: 10 December 2026"
PUBLISHED = re.compile(r"first\s+published:?\s*(?:<[^>]*>\s*)*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", re.I)


# SECTION 2: Reading pages

def get(session: requests.Session, url: str) -> str | None:
    """A page's HTML; None if it doesn't exist."""
    r = session.get(url, headers=HEADERS, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.text


def links_of(html: str) -> list[tuple[str, str]]:
    p = LinkCollector()
    p.feed(html)
    return p.links


def index_links(links: list[tuple[str, str]]) -> dict[date, str]:
    """{month: publication page address} from an index page's links."""
    out = {}
    for href, text in links:
        m = INDEX_LINK.match(text or "")
        if href and m:
            month = parse_month_slug(f"{m.group(1)}-{m.group(2)}")
            if month:
                out.setdefault(month, href.split("#")[0])
    return out


def data_link(links: list[tuple[str, str]]) -> str | None:
    """The GP data spreadsheet's address on a publication page."""
    for href, text in links:
        if not href or not href.lower().endswith(DATA_SUFFIXES):
            continue
        words = f"{text or ''} {re.sub(r'[-_.]', ' ', Path(href).name)}"   # e.g. "fft gp data oct 24 xlsm"
        if DATA_LINK.search(words) and not NOT_DATA.search(words):
            return href
    return None


def published(html: str) -> date | None:
    m = PUBLISHED.search(html)
    if not m:
        return None
    try:
        return datetime.strptime(" ".join(m.group(1).split()), "%d %B %Y").date()
    except ValueError:
        return None


def saved(slug: str) -> Path | None:
    files = [f for f in sorted(RAW_DIR.glob(f"{slug}_*")) if f.suffix.lower() in DATA_SUFFIXES]
    return files[-1] if files else None


# SECTION 3: Getting one month

def get_month(session: requests.Session, month: date, page_url: str | None, recheck: bool) -> bool:
    """One month's GP data file. True if it's saved."""
    slug = month_slug(month)
    have = saved(slug)
    if have and not recheck:
        print(f"    using saved {have.name}")
        return True
    html = get(session, page_url or PAGE_URL.format(slug=slug))
    if html is None:
        return have is not None
    href = data_link(links_of(html))
    if not href:
        return have is not None
    update_record(RAW_DIR, slug, published=published(html), file=Path(href).name)
    want = RAW_DIR / f"{slug}_{Path(href).name}"
    if want.exists():
        print(f"    using saved {want.name}")
        return True
    if have:
        print(f"    NHS England has replaced {have.name} with {want.name}: downloading the new one")
    download(session, href, want, HEADERS)
    if have and have != want:
        have.unlink(missing_ok=True)
    time.sleep(1)   # be polite to the server
    return True


# SECTION 4: The main job

def run(since: date, latest: date | None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    pages: dict[date, str] = {}
    for url in INDEX_URLS:
        html = get(session, url)
        if html:
            for k, v in index_links(links_of(html)).items():
                pages.setdefault(k, v)
    if not pages:
        print("Note: the FFT index pages link to no monthly pages; trying the usual addresses")

    month = latest or month_add(date.today().replace(day=1), -1)
    newest, got = None, 0
    while month >= since:
        print(f"Edition {month_slug(month)}")
        if get_month(session, month, pages.get(month), recheck=got < settings.RECHECK_EDITIONS):
            got += 1
            newest = newest or month
        else:
            print("    not found (not published yet, or the page layout changed)")
        month = month_add(month, -1)

    if not got:
        raise SystemExit("No editions found. Check your internet connection, or give --latest YYYY-MM.")
    if latest is None:   # asked for the latest, so it must be recent
        check_fresh(newest, settings.MAX_LAG_MONTHS["feedback"], "a GP Friends and Family Test edition")
    print(f"\n{got} months in {RAW_DIR}")
    print("Next: run step2_read_files.py")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--since", default=settings.FEEDBACK_SINCE,
                   help=f"first month as YYYY-MM (default {settings.FEEDBACK_SINCE}, from common/settings.py)")
    p.add_argument("--latest", help="newest month as YYYY-MM (default: last month; any not yet published are skipped)")
    a = p.parse_args()
    to_month = lambda s: date(*map(int, s.split("-")), 1)
    run(to_month(a.since), to_month(a.latest) if a.latest else None)


if __name__ == "__main__":
    main()

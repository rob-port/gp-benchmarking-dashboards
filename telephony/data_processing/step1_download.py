"""
Step 1 of 3: download NHS England's "Cloud Based Telephony Data in General Practice" files
Author: Rob Porteous
Date: 19/12/2026
inputs: --since <YYYY-MM> --latest <YYYY-MM>
output: data/telephony/raw/<month>-<year>_<file name>, e.g.
          october-2026_Cloud%20Based%20Telephony%20By%20Day%20and%20Time%20-%20October%202026.zip
          september-2025_v2-cloud-based-telephony---september-2025.zip   (historic: both CSV zips inside)

Description:
Each edition holds one month of daily call counts for every practice taking part, in two
zips of CSVs: "By Day and Time" (calls by outcome and time of day) and "By Durations" (how
long callers waited, and how long answered calls lasted). Monthly editions also have a
participation spreadsheet (which practices agreed to take part, and which share a phone
account with other practices).
1. Starting from last month (or --latest), finds the newest edition that's been published,
   by opening its page:
   https://digital.nhs.uk/data-and-information/publications/statistical/
       cloud-based-telephony-data-in-general-practice/<month>-<year>
   and downloads its Day and Time zip, Durations zip and participation spreadsheet (the file
   addresses contain random folder names, so they have to be read from the page).
2. Works back one month at a time to --since (default common/settings.py TELEPHONY_SINCE).
   Months before the monthly editions began (October 2025) come from the "historic practice
   level data" page instead: one zip a month, with the same two zips inside.
3. Files already in the raw folder aren't downloaded again (the page isn't even opened),
   except that the newest editions' pages (common/settings.py RECHECK_EDITIONS) are always
   checked: a file NHS England has replaced is downloaded again. Each page's publication
   date is noted in raw/published.json, for the dashboard's header.
4. Stops with an error (STALE DATA) if the newest edition found is older than
   common/settings.py MAX_LAG_MONTHS["telephony"] allows: the pages or links have probably moved.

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
from urllib.parse import urljoin

import requests

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "telephony" / "raw"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh, month_add, month_slug, parse_month_slug
from common.web import download, get_page, update_record

# Monthly edition pages; {slug} becomes e.g. "october-2026"
BASE_URL = ("https://digital.nhs.uk/data-and-information/publications/statistical/"
            "cloud-based-telephony-data-in-general-practice/{slug}")
# The months before the monthly editions: one page with a zip per month
HISTORIC_URL = ("https://digital.nhs.uk/supplementary-information/2025/"
                "cloud-based-telephony-data-in-general-practice-historic-practice-level-data")
HEADERS = {"User-Agent": "Mozilla/5.0 (GP telephony data scraper; personal use)"}   # says who is asking

# The files wanted from a monthly edition page: name -> (link wording, file type)
FILES = {
    "daytime": (re.compile(r"by\s+day\s+and\s+time", re.I), ".zip"),
    "durations": (re.compile(r"by\s+durations?", re.I), ".zip"),
    "participation": (re.compile(r"participation", re.I), ".xlsx"),
}
# The historic page's links: "Cloud Based Telephony - May 2025 [zip, ...]"
HISTORIC_LINK = re.compile(r"cloud\s+based\s+telephony\s*-\s*([a-z]+)\s+(\d{4})", re.I)


# SECTION 2: Finding the links

def edition_links(links: list[tuple[str, str]]) -> dict[str, str]:
    """{name: file address} for the FILES found on a monthly edition page."""
    out = {}
    for name, (wording, suffix) in FILES.items():
        for href, text in links:
            if href and href.lower().endswith(suffix) and wording.search(text) and name not in out:
                out[name] = href
    return out


def historic_links(links: list[tuple[str, str]]) -> dict[date, str]:
    """{month: zip address} from the historic page."""
    out = {}
    for href, text in links:
        m = HISTORIC_LINK.search(text or "")
        if href and href.lower().endswith(".zip") and m:
            month = parse_month_slug(f"{m.group(1)}-{m.group(2)}")
            if month:
                out.setdefault(month, urljoin(HISTORIC_URL, href))   # the page's links start /binaries/...
    return out


def saved_name(slug: str, href: str) -> str:
    return f"{slug}_{Path(href).name}"


# SECTION 3: Getting one edition

def get_file(session: requests.Session, slug: str, href: str, old: Path | None) -> Path:
    """The file at `href`, saved as <slug>_<its name>; replaces `old` (the same kind of file
    from an earlier copy of the page) if NHS England has renamed it."""
    want = RAW_DIR / saved_name(slug, href)
    if want.exists():
        return want
    if old:
        print(f"    NHS England has replaced {old.name} with {want.name}: downloading the new one")
    path = download(session, href, want, HEADERS)
    if old and old != path:
        old.unlink(missing_ok=True)
    time.sleep(1)   # be polite to the server
    return path


def saved(slug: str) -> dict[str, Path]:
    """The files already saved for one month: {name: path}."""
    out = {}
    for f in sorted(RAW_DIR.glob(f"{slug}_*")):
        if f.suffix == ".part":
            continue
        rest = f.name[len(slug) + 1:].replace("%20", " ")
        for name, (wording, suffix) in FILES.items():
            if f.suffix.lower() == suffix and wording.search(rest):
                out[name] = f
        if f.suffix.lower() == ".zip" and re.search(r"cloud-based-telephony---", rest, re.I):
            out["historic"] = f
    return out


def get_monthly(session: requests.Session, month: date, recheck: bool) -> bool | None:
    """One monthly edition. True if its data files are saved; None if there's no page for it."""
    slug = month_slug(month)
    have = saved(slug)
    if "daytime" in have and "durations" in have:
        print(f"    using saved files")
        if not recheck:
            return True
    page = get_page(session, BASE_URL.format(slug=slug), HEADERS)
    if page is None:
        return None if not have else True
    links = edition_links(page.links)
    if "daytime" not in links or "durations" not in links:   # pages for editions not out yet show their planned date
        return ("daytime" in have and "durations" in have) or None
    update_record(RAW_DIR, slug, published=page.published, file=Path(links["daytime"]).name)
    for name, href in links.items():
        get_file(session, slug, href, have.get(name))
    return True


class Historic:
    """The historic page, opened once, when first needed."""

    def __init__(self, session: requests.Session):
        self.session, self.links = session, None

    def get(self, month: date) -> bool:
        slug = month_slug(month)
        have = saved(slug)
        if "historic" in have:
            print(f"    using saved {have['historic'].name}")
            return True
        if self.links is None:
            page = get_page(self.session, HISTORIC_URL, HEADERS)
            self.links = historic_links(page.links) if page else {}
            if not self.links:
                print(f"    the historic page has no monthly zips ({HISTORIC_URL})")
        href = self.links.get(month)
        if not href:
            return False
        update_record(RAW_DIR, slug, file=Path(href).name)
        get_file(self.session, slug, href, None)
        return True


# SECTION 4: The main job

def run(since: date, latest: date | None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    historic = Historic(session)
    month = latest or month_add(date.today().replace(day=1), -1)
    newest, got = None, 0
    while month >= since:
        print(f"Edition {month_slug(month)}")
        ok = get_monthly(session, month, recheck=got < settings.RECHECK_EDITIONS)
        if ok is None and newest is not None:   # before the monthly editions began: the historic page
            ok = historic.get(month)
        if ok:
            got += 1
            newest = newest or month
        else:
            print("    not found (not published yet, or the page layout changed)")
        month = month_add(month, -1)

    if not got:
        raise SystemExit("No editions found. Check your internet connection, or give --latest YYYY-MM.")
    if latest is None:   # asked for the latest, so it must be recent
        check_fresh(newest, settings.MAX_LAG_MONTHS["telephony"], "a cloud based telephony edition")
    print(f"\n{got} months in {RAW_DIR}")
    print("Next: run step2_read_zips.py")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--since", default=settings.TELEPHONY_SINCE,
                   help=f"first month as YYYY-MM (default {settings.TELEPHONY_SINCE}, from common/settings.py)")
    p.add_argument("--latest", help="newest month as YYYY-MM (default: last month; any not yet published are skipped)")
    a = p.parse_args()
    to_month = lambda s: date(*map(int, s.split("-")), 1)
    run(to_month(a.since), to_month(a.latest) if a.latest else None)


if __name__ == "__main__":
    main()

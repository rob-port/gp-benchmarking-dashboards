"""
Step 1 of 3: download the NHS "Appointments in General Practice" Practice Level CSV zips
Author: Rob Porteous
Date: 4/11/2026
inputs: --since <YYYY-MM> (or --months <number_of_months>) --latest <YYYY-MM>
output: data/appointments/raw/<month>-<year>_Practice_Level_Crosstab_<Mon>_<YY>.zip

Description:
1. Starting from last month's publication (or --latest), finds the newest one that's
   been published, by opening its page:
   https://digital.nhs.uk/data-and-information/publications/statistical/
       appointments-in-general-practice/<month>-<year>
2. Finds the link "Annex 1 ... Practice Level CSV" (the file addresses contain random
   folder names, so they have to be read from the page) and downloads the zip.
3. Works back one publication at a time. Each zip covers 3 months, so it stops once a zip
   reaches back to the oldest month wanted: --since (default common/settings.py
   APPOINTMENTS_SINCE, e.g. 2024-01), or --months back from the newest publication.
4. Zips already in the raw folder aren't downloaded again (the page isn't even opened),
   except that the newest publications' pages (common/settings.py RECHECK_EDITIONS) are
   always checked: a zip NHS England has replaced is downloaded again. Each page's
   publication date is noted in raw/published.json, for the dashboard's header.
5. Stops with an error (STALE DATA) if the newest publication found is older than
   common/settings.py MAX_LAG_MONTHS allows: the pages or links have probably moved.

Next: step2_read_zips.py
"""

# SECTION 1: Set-up
# Libraries, where the NHS pages live, how to recognise the right link, and where the
# zips are saved.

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
RAW_DIR = PROJECT_ROOT / "data" / "appointments" / "raw"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh, month_add
from common.months import month_slug as publication_slug   # e.g. "august-2026"
from common.web import download, get_page, update_record

# Publication page address; {slug} becomes e.g. "august-2026"
BASE_URL = ("https://digital.nhs.uk/data-and-information/publications/"
            "statistical/appointments-in-general-practice/{slug}")
HEADERS = {"User-Agent": "Mozilla/5.0 (GP appointments data scraper; personal use)"}  # says who is asking
LINK_TEXT_PATTERN = re.compile(r"practice\s+level\s+csv", re.I)       # the download link's wording
MONTHS_PER_ZIP = 3   # each zip has the publication month plus the two before


# SECTION 2: Small tools
# Finding the right zip link on a publication page, and getting the zip (month sums, page
# addresses, reading links and downloading are in common/).

# Picks the correct link to the Practice Level CSV from the publication page's links
def find_practice_zip_url(links: list[tuple[str, str]]) -> str | None:
    """Return the Practice Level CSV zip URL from a publication page's links, or None."""
    for href, text in links:
        if href and href.lower().endswith(".zip") and LINK_TEXT_PATTERN.search(text):
            return href
    # Fallback: match on the file name if the link text has changed
    for href, _ in links:
        if href and re.search(r"Practice_Level_Crosstab.*\.zip$", href, re.I):
            return href
    return None


def get_publication(session: requests.Session, pub: date, recheck: bool = False) -> Path | None:
    """The zip for one publication: the saved copy if there is one, otherwise downloaded.
    None if the publication doesn't exist (not out yet, or the page layout changed). With
    `recheck` (the newest publications) the page is opened even if the zip is saved, and a zip
    NHS England has since replaced is downloaded in place of ours. The page's publication date
    is noted in raw/published.json."""
    slug = publication_slug(pub)
    cached = sorted(RAW_DIR.glob(f"{slug}_*.zip"))
    old = cached[0] if cached else None
    if old:
        print(f"    using saved {old.name}")
        if not recheck:
            return old
    page = get_page(session, BASE_URL.format(slug=slug), HEADERS)
    if page is None:
        return old
    zip_url = find_practice_zip_url(page.links)
    if zip_url:   # (pages for publications not out yet already show their planned date)
        update_record(RAW_DIR, slug, published=page.published)
    if not zip_url or (old and old.name == f"{slug}_{Path(zip_url).name}"):
        return old
    if old:
        print(f"    NHS England has replaced {old.name} with {Path(zip_url).name}: downloading the new one")
    path = download(session, zip_url, RAW_DIR / f"{slug}_{Path(zip_url).name}", HEADERS)
    if old:
        old.unlink()
    time.sleep(1)  # be polite to the server
    return path


# SECTION 3: The main job
# Work back from the latest publication. The history is counted back from the newest
# publication that exists, so a month that isn't out yet doesn't shorten it.

def run(months: int | None, latest: date | None, since: date | None = None) -> None:
    """Collect the history from `since`, or `months` back from the newest publication."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    pub = latest or month_add(date.today().replace(day=1), -1)
    oldest_wanted = newest = None
    got = []
    limit = months if months else (pub.year - since.year) * 12 + pub.month - since.month + 1
    for _ in range(max(limit, 1) + 12):   # a safety limit, in case many publications are missing
        print(f"Publication {publication_slug(pub)}")
        path = get_publication(session, pub, recheck=len(got) < settings.RECHECK_EDITIONS)
        if path is None:
            print("    not found (not published yet, or page layout changed)")
        else:
            got.append(path)
            newest = newest or pub
            if oldest_wanted is None:   # the newest publication found sets the history range
                oldest_wanted = since if not months else month_add(pub, -(months - 1))
                print(f"    history wanted: {oldest_wanted:%b %Y} to {pub:%b %Y}")
            if month_add(pub, -(MONTHS_PER_ZIP - 1)) <= oldest_wanted:   # this zip reaches far enough back
                break
        pub = month_add(pub, -1)

    if not got:
        raise SystemExit("No publications found. Check your internet connection, or give --latest YYYY-MM.")
    if latest is None:   # asked for the latest, so it must be recent
        check_fresh(newest, settings.MAX_LAG_MONTHS["appointments"], "an appointments publication")
    print(f"\n{len(got)} zips in {RAW_DIR}")
    print("Next: run step2_read_zips.py")


# SECTION 4: Command-line options

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--since", default=settings.APPOINTMENTS_SINCE,
                   help=f"first month of history as YYYY-MM (default {settings.APPOINTMENTS_SINCE}, from common/settings.py)")
    p.add_argument("--months", type=int,
                   help="instead of --since: how many months of history, counting back from the newest publication")
    p.add_argument("--latest", help="latest publication month as YYYY-MM "
                   "(default: last month; any not yet published are skipped)")
    a = p.parse_args()
    latest = None
    if a.latest:
        y, m = map(int, a.latest.split("-"))
        latest = date(y, m, 1)
    y, m = map(int, a.since.split("-"))
    run(a.months, latest, date(y, m, 1))


if __name__ == "__main__":
    main()

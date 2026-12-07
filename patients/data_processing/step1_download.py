"""
Step 1: download the NHS "Patients Registered at a GP Practice" 5-year age group files, and
each edition's mapping file (practice names, PCNs and ICBs)
Author: Rob Porteous
Date: 4/11/2026
inputs: --start <YYYY-MM> --end <YYYY-MM>
output: data/patients/raw/<month>-<year>_gp-reg-pat-prac-quin-age.zip (a few are plain .csv)
        data/patients/raw/mapping/<month>-<year>_gp-reg-pat-prac-map.zip (or .csv)

Description:
1. For each monthly edition, from the newest (this month, or --end) back to --start
   (default: common/settings.py PATIENTS_SINCE), opens the publication page:
   https://digital.nhs.uk/data-and-information/publications/statistical/
       patients-registered-at-a-gp-practice/<month>-<year>
2. Finds the links "5-year age groups" and "Mapping" (the file addresses contain random
   folder names, so they have to be read from the page) and downloads both files.
3. Each edition is a snapshot of registrations on the 1st of its month. The mapping file
   names each practice and gives its PCN and ICB, so no other topic's data is needed for that.
4. Files already in the raw folders aren't downloaded again (the page isn't even opened),
   except that the newest editions' pages (common/settings.py RECHECK_EDITIONS) are always
   checked: if NHS England has replaced a file (e.g. ..._V2.zip), the new one replaces ours.
   Each page's publication date is noted in raw/published.json, for the dashboard's header.
5. Stops with an error (STALE DATA) if the newest edition found is older than
   common/settings.py MAX_LAG_MONTHS allows: the pages or links have probably moved.

Next: step2_read_files.py
"""

# SECTION 1: Set-up
# Libraries, where the NHS pages live, how to recognise the right links, and where the
# files are saved.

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
RAW_DIR = PROJECT_ROOT / "data" / "patients" / "raw"
MAP_DIR = RAW_DIR / "mapping"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.months import check_fresh, month_add
from common.months import month_slug as edition_slug   # e.g. "october-2026"
from common.web import download, get_page, update_record

# Publication page address; {slug} becomes e.g. "october-2026"
BASE_URL = ("https://digital.nhs.uk/data-and-information/publications/"
            "statistical/patients-registered-at-a-gp-practice/{slug}")
HEADERS = {"User-Agent": "Mozilla/5.0 (GP registered patients data scraper; personal use)"}  # says who is asking
# The two files wanted from each edition: (folder, link wording, fallback: the file's name)
FILES = {
    "5-year age groups": (RAW_DIR, re.compile(r"5[\s-]*year\s+age\s+group", re.I), re.compile(r"quin[-_]?age", re.I)),
    "mapping":           (MAP_DIR, re.compile(r"\bmapping\b", re.I), re.compile(r"prac[-_]map", re.I)),
}


# SECTION 2: Small tools
# Finding the right file links on an edition's page, and getting the files (month sums, page
# addresses, reading links and downloading are in common/).

def find_file_url(links: list[tuple[str, str]], text_pattern: re.Pattern, name_pattern: re.Pattern) -> str | None:
    """The link to one of an edition's files, or None."""
    files = [(h, t) for h, t in links if h and re.search(r"\.(zip|csv)$", h, re.I)]
    for href, text in files:
        if text_pattern.search(text):
            return href
    for href, _ in files:  # fallback: match on file name if the link text has changed
        if name_pattern.search(href):
            return href
    return None


def saved(folder: Path, edition: date) -> Path | None:
    cached = sorted(p for p in folder.glob(f"{edition_slug(edition)}_*") if p.suffix.lower() in (".zip", ".csv"))
    return cached[0] if cached else None


def get_edition(session: requests.Session, edition: date, recheck: bool = False) -> dict[str, Path | None]:
    """The files for one edition: the saved copies if there are any, otherwise downloaded.
    A file is None if it isn't there (not out yet, or the page layout changed). The page is
    only opened if a file is missing, or with `recheck` (the newest editions), when a file
    NHS England has since replaced (e.g. ..._V2.zip) is downloaded in place of the saved one.
    The page's publication date is noted in raw/published.json."""
    slug = edition_slug(edition)
    got = {what: saved(folder, edition) for what, (folder, _, _) in FILES.items()}
    for what, path in got.items():
        if path:
            print(f"    using saved {path.name}")
    if all(got.values()) and not recheck:
        return got
    page = get_page(session, BASE_URL.format(slug=slug), HEADERS)
    if page is None:
        return got
    for what, (folder, text_pattern, name_pattern) in FILES.items():
        url = find_file_url(page.links, text_pattern, name_pattern)
        if not url:
            continue
        # (pages for editions not out yet already show their planned date, so it's only noted
        # once there's a file)
        update_record(RAW_DIR, slug, published=page.published)
        old, name = got[what], f"{slug}_{Path(url).name}"
        if old and old.name == name:
            continue
        if old:
            print(f"    NHS England has replaced {old.name} with {Path(url).name}: downloading the new one")
        folder.mkdir(parents=True, exist_ok=True)
        got[what] = download(session, url, folder / name, HEADERS)
        if old:
            old.unlink()
        time.sleep(1)  # be polite to the server
    return got


# SECTION 3: The main job

def run(start: date, end: date | None) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    edition = end or date.today().replace(day=1)
    got, missing, no_map, newest = [], [], [], None
    while edition >= start:
        print(f"Edition {edition_slug(edition)}")
        files = get_edition(session, edition, recheck=len(got) < settings.RECHECK_EDITIONS)
        if files["5-year age groups"] is None:
            print("    not found (not published yet, or page layout changed)")
            missing.append(edition_slug(edition))
        else:
            newest = newest or edition
            got.append(files["5-year age groups"])
            if files["mapping"] is None:
                no_map.append(edition_slug(edition))
        edition = month_add(edition, -1)

    if missing:
        print("\nEditions not found: " + ", ".join(missing))
    if no_map:
        print("Mapping file not found for: " + ", ".join(no_map))
    if not got:
        raise SystemExit("No editions found. Check your internet connection, or the --start / --end months.")
    if end is None:   # asked for the latest, so it must be recent
        check_fresh(newest, settings.MAX_LAG_MONTHS["patients"], "a patients edition")
    print(f"\n{len(got)} files in {RAW_DIR}")
    print("Next: run step2_read_files.py")


# SECTION 4: Command-line options

def parse_month(s: str) -> date:
    y, m = map(int, s.split("-"))
    return date(y, m, 1)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--start", default=settings.PATIENTS_SINCE,
                   help=f"earliest edition as YYYY-MM (default {settings.PATIENTS_SINCE}, from common/settings.py)")
    p.add_argument("--end", help="latest edition as YYYY-MM (default: this month; "
                   "skipped if not yet published)")
    a = p.parse_args()
    run(parse_month(a.start), parse_month(a.end) if a.end else None)


if __name__ == "__main__":
    main()

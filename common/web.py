"""
Reading NHS England publication pages and downloading their files. The file addresses
contain random folder names, so they have to be read from the page's links. Each page's
"Publication Date" is kept in the download folder's published.json, so the dashboards can
say when their data was published.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import requests


# Lists every link on a web page with its visible wording.
class LinkCollector(HTMLParser):
    """Collects (href, link text) pairs from a page."""

    def __init__(self):
        super().__init__()
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href = dict(attrs).get("href")
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join("".join(self._text).split())))
            self._href = None


@dataclass
class Page:
    links: list[tuple[str, str]]     # (href, link text)
    published: date | None           # the page's "Publication Date", if it has one


# The date under "Publication Date:" on an NHS England publication page, e.g. "26 Nov 2026"
PUBLISHED = re.compile(r"Publication\s+Date:?\s*(?:<[^>]*>\s*)*(\d{1,2}\s+[A-Za-z]+\s+\d{4})", re.I)


def publication_date(html: str) -> date | None:
    m = PUBLISHED.search(html)
    if not m:
        return None
    text = " ".join(m.group(1).split())
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            pass
    return None


def get_page(session: requests.Session, url: str, headers: dict) -> Page | None:
    """A page's links and publication date; None if the page doesn't exist (404)."""
    r = session.get(url, headers=headers, timeout=60)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    parser = LinkCollector()
    parser.feed(r.text)
    return Page(parser.links, publication_date(r.text))


def page_links(session: requests.Session, url: str, headers: dict) -> list[tuple[str, str]] | None:
    """Every (href, link text) on a page; None if the page doesn't exist (404)."""
    page = get_page(session, url, headers)
    return None if page is None else page.links


# Downloads go to a .part file first, so a broken download never looks like a finished one.
def download(session: requests.Session, url: str, dest: Path, headers: dict) -> Path:
    print(f"    downloading {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with session.get(url, headers=headers, stream=True, timeout=300) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    tmp.replace(dest)   # replace, not rename, so a revised file can overwrite the old one
    return dest


# SECTION: what was published when (data/<topic>/raw/.../published.json)
# {edition: {"published": "2026-11-26", "file": "<file name on the NHS page>"}}. Written only
# when something changes, so it doesn't make the pipeline think there's new data.

RECORD_NAME = "published.json"


def read_record(folder: Path) -> dict:
    try:
        return json.loads((folder / RECORD_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def update_record(folder: Path, edition: str, **fields) -> None:
    """Note an edition's publication date and/or file name (only the fields given and not None)."""
    rec = read_record(folder)
    entry = dict(rec.get(edition, {}))
    for k, v in fields.items():
        if v is not None:
            entry[k] = v.isoformat() if isinstance(v, date) else v
    if entry != rec.get(edition):
        rec[edition] = entry
        folder.mkdir(parents=True, exist_ok=True)
        (folder / RECORD_NAME).write_text(json.dumps(rec, indent=1, sort_keys=True), encoding="utf-8")


def published_on(folder: Path, edition: str) -> str | None:
    """The publication date noted for an edition ("2026-11-26"), or None."""
    return read_record(folder).get(edition, {}).get("published")

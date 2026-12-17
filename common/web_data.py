"""
The website's data files: instead of one bundle built into an HTML page, each benchmarking
topic writes a folder of JSON files that the web pages load when they need them.

    data/<topic>/web/national.json      every practice, month by month (always loaded)
    data/<topic>/web/<kind>/<key>.json  extra detail for one ICB, local authority or practice,
                                        loaded when a practice that needs it is picked

Only practices in settings.SITE_ICB can be picked on the site, so the extra detail is only
written for them (and their ICB and local authorities). national.json still has every
practice's headline figures, for the England comparison, and lists the ones that can be
picked in "site" (their numbers).

The bundle steps write these with --web; the single-file pages (no --web) are unchanged.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from common import settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def web_dir(topic: str) -> Path:
    """data/<topic>/web/"""
    return PROJECT_ROOT / "data" / topic / "web"


def file_key(s: str) -> str:
    """A code or name made safe for a file name: 'E06000023' -> 'E06000023', 'Bristol, City of' -> 'Bristol_City_of'."""
    return re.sub(r"[^A-Za-z0-9]+", "_", str(s)).strip("_")


def site_practices(codes: list[str], icb_of: dict) -> list[int]:
    """The numbers of the practices that can be picked on the site: those in settings.SITE_ICB."""
    out = [i for i, c in enumerate(codes) if icb_of.get(c) == settings.SITE_ICB]
    if not out:
        raise SystemExit(f"No practices in ICB {settings.SITE_ICB} (common/settings.py SITE_ICB)")
    return out


class WebWriter:
    """Writes one topic's web files into a fresh folder, then swaps it in place of the old
    one, so a failed run never leaves half old, half new files."""

    def __init__(self, topic: str):
        self.final = web_dir(topic)
        self.tmp = self.final.with_name("web.tmp")
        if self.tmp.exists():
            shutil.rmtree(self.tmp)
        self.tmp.mkdir(parents=True)
        self.count = self.bytes = 0

    def write(self, rel: str, obj) -> None:
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(obj, separators=(",", ":"))
        path.write_text(text, encoding="utf-8")
        self.count += 1
        self.bytes += len(text.encode("utf-8"))

    def finish(self) -> None:
        if self.final.exists():
            shutil.rmtree(self.final)
        self.tmp.rename(self.final)
        print(f"Saved {self.count:,} web data files to {self.final} ({self.bytes / 1e6:.1f} MB before compression)")

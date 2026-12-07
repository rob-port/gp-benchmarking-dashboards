"""
Tests for the shared helpers in common/. Run from the project root:

    python -m unittest discover tests
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from io import StringIO
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common import dashboard, months, practices, web


class MonthsTests(unittest.TestCase):
    def test_month_add(self):
        self.assertEqual(months.month_add(date(2026, 10, 1), 1), date(2026, 11, 1))
        self.assertEqual(months.month_add(date(2026, 12, 15), 1), date(2027, 1, 1))
        self.assertEqual(months.month_add(date(2026, 1, 1), -1), date(2025, 12, 1))
        self.assertEqual(months.month_add(date(2026, 9, 1), -32), date(2024, 1, 1))

    def test_month_slug(self):
        self.assertEqual(months.month_slug(date(2026, 8, 1)), "august-2026")

    def test_parse_month_slug(self):
        self.assertEqual(months.parse_month_slug("september-2026"), date(2026, 9, 1))
        self.assertEqual(months.parse_month_slug("April-2024"), date(2024, 4, 1))
        for bad in ("nan", "", "sept-2026", "september", "september-20x6", "2026-09"):
            self.assertIsNone(months.parse_month_slug(bad), bad)

    def test_parse_extract_dates(self):
        got = months.parse_extract_dates(pd.Series(["2026-04-01", "01/04/2026", "01Apr2024", "nan"]))
        self.assertEqual(got.iloc[0], pd.Timestamp(2026, 4, 1))
        self.assertEqual(got.iloc[1], pd.Timestamp(2026, 4, 1))   # day-first
        self.assertTrue(pd.isna(got.iloc[2]) and pd.isna(got.iloc[3]))

    def test_check_fresh(self):
        today = date(2026, 12, 4)
        months.check_fresh(date(2026, 10, 1), 2, "x", today)            # 2 months back: fine
        for newest in (date(2026, 9, 1), None):                          # 3 back, or nothing found
            with self.assertRaises(SystemExit) as e:
                months.check_fresh(newest, 2, "an edition", today)
            self.assertIn("STALE DATA", str(e.exception))

class FakeResponse:
    def __init__(self, status_code=200, text="", chunks=()):
        self.status_code, self.text, self._chunks = status_code, text, chunks

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, chunk_size):
        return iter(self._chunks)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    def __init__(self, response):
        self.response, self.calls = response, []

    def get(self, url, **kw):
        self.calls.append((url, kw))
        return self.response


class WebTests(unittest.TestCase):
    PAGE = ('<p>Intro <a href="/a.zip">Annex 1 -  Practice\n Level <b>CSV</b></a> and '
            '<a href="b.csv">Other</a> <a name="anchor">no href</a></p>')

    def test_link_collector(self):
        p = web.LinkCollector()
        p.feed(self.PAGE)
        self.assertEqual(p.links, [("/a.zip", "Annex 1 - Practice Level CSV"), ("b.csv", "Other")])

    def test_page_links(self):
        s = FakeSession(FakeResponse(text=self.PAGE))
        self.assertEqual(web.page_links(s, "http://x", {"User-Agent": "t"}),
                         [("/a.zip", "Annex 1 - Practice Level CSV"), ("b.csv", "Other")])
        self.assertEqual(s.calls, [("http://x", {"headers": {"User-Agent": "t"}, "timeout": 60})])

    def test_page_links_missing_page(self):
        self.assertIsNone(web.page_links(FakeSession(FakeResponse(404)), "http://x", {}))
        with self.assertRaises(RuntimeError):
            web.page_links(FakeSession(FakeResponse(500)), "http://x", {})

    def test_publication_date(self):
        page = ('<dt class="x">Publication Date:</dt>\n <dd class="y" data-uipath="ps">\n   26 Nov 2026\n </dd>')
        self.assertEqual(web.publication_date(page), date(2026, 11, 26))
        self.assertEqual(web.publication_date("Publication date: 3 September 2025"), date(2025, 9, 3))
        self.assertIsNone(web.publication_date("<p>No date here</p>"))
        got = web.get_page(FakeSession(FakeResponse(text=self.PAGE + page)), "http://x", {})
        self.assertEqual((len(got.links), got.published), (2, date(2026, 11, 26)))

    def test_record(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.assertIsNone(web.published_on(folder, "october-2026"))
            web.update_record(folder, "october-2026", published=date(2026, 11, 26))
            web.update_record(folder, "october-2026", file="a.zip", published=None)   # None leaves the date
            self.assertEqual(web.read_record(folder), {"october-2026": {"published": "2026-11-26", "file": "a.zip"}})
            stamp = (folder / web.RECORD_NAME).stat().st_mtime_ns
            web.update_record(folder, "october-2026", file="a.zip")                    # no change: not rewritten
            self.assertEqual((folder / web.RECORD_NAME).stat().st_mtime_ns, stamp)

    def test_download(self):
        with tempfile.TemporaryDirectory() as d:
            dest = Path(d) / "file.zip"
            with redirect_stdout(StringIO()) as out:
                got = web.download(FakeSession(FakeResponse(chunks=[b"ab", b"cd"])), "http://x/f.zip", dest, {})
            self.assertEqual(got, dest)
            self.assertEqual(dest.read_bytes(), b"abcd")
            self.assertEqual(sorted(p.name for p in Path(d).iterdir()), ["file.zip"])   # no .part left
            self.assertEqual(out.getvalue(), "    downloading http://x/f.zip\n")


class PracticesTests(unittest.TestCase):
    def test_nice_name_spellings_come_from_settings(self):
        from unittest import mock
        with mock.patch.dict(practices.settings.NAME_SPELLINGS, {"Acme": "ACMe"}, clear=True):
            self.assertEqual(practices.nice_name("ACME SURGERY"), "ACMe Surgery")

    def test_nice_name(self):
        self.assertEqual(practices.nice_name("ST JOHN'S SURGERY"), "St John's Surgery")
        self.assertEqual(practices.nice_name("BRISDOC PCN NHS ICB"), "BrisDoc PCN NHS ICB")
        self.assertEqual(practices.nice_name("O’NEILL-SMITH HEALTH CENTRE"), "O’neill-Smith Health Centre")
        self.assertEqual(practices.nice_name("BNSSG GP SURGERY MC 2PCN UK HC"), "BNSSG GP Surgery MC 2PCN UK HC")
        self.assertEqual(practices.nice_name("MVMG GPS"), "MVMG GPS")

    def test_short_icb(self):
        self.assertEqual(practices.short_icb("NHS Bristol, North Somerset And South Gloucestershire Integrated Care Board"),
                         "Bristol, North Somerset And South Gloucestershire")
        self.assertEqual(practices.short_icb(" NHS Kent ICB "), "Kent")
        self.assertEqual(practices.short_icb(float("nan")), "")
        self.assertEqual(practices.short_icb(None), "")

    def test_dropdown_choices(self):
        idx = {"A": 0, "B": 1, "C": 2, "D": 3}
        with redirect_stdout(StringIO()) as out:
            got = practices.dropdown_choices("B", ["A", "B", "C", "Z"], idx, icb=[0, 1, 3])
        self.assertEqual(got, [1, 0])
        self.assertEqual(out.getvalue().splitlines(), [
            "Note: C isn't a practice in the same ICB as B, so it's left out of the drop-down",
            "Note: Z isn't a practice in the same ICB as B, so it's left out of the drop-down"])


class DashboardTests(unittest.TestCase):
    def test_render_page(self):
        self.assertTrue(dashboard.PLOTLY_FILE.exists(), "vendor/ should hold the chart library")
        with tempfile.TemporaryDirectory() as d:
            template = Path(d) / "template.html"
            template.write_text(f'<title>__TITLE__</title><script src="{dashboard.PLOTLY_URL}"></script>'
                                '<script>const D = /*__DATA__*/null;</script>', encoding="utf-8")
            html = dashboard.render_page(template, '{"a":"</script>"}', "My Page")
        self.assertTrue(html.startswith(dashboard.PAGE_HEAD + "<title>My Page</title><script>"))
        self.assertIn('const D = {"a":"<\\/script>"};</script>', html)
        self.assertNotIn(dashboard.PLOTLY_URL, html)

    def test_shared_code_is_built_in(self):
        with tempfile.TemporaryDirectory() as d:
            template = Path(d) / "t.html"
            template.write_text('<style>/*__SHARED_CSS__*/</style><script src="' + dashboard.PLOTLY_URL + '"></script>'
                                '<script>/*__SHARED_JS__*/ const B = /*__DATA__*/null;</script>', encoding="utf-8")
            with redirect_stdout(StringIO()):
                html = dashboard.render_page(template, "{}", "x")
        self.assertNotIn("__SHARED", html)
        self.assertIn("--second:", html)
        self.assertIn("function drawRankChart", html)
        self.assertNotIn("</script", dashboard.SHARED["/*__SHARED_JS__*/"].read_text())   # it goes inside a script

    def test_template_must_load_plotly(self):
        with tempfile.TemporaryDirectory() as d:
            template = Path(d) / "template.html"
            template.write_text("<p>/*__DATA__*/null</p>", encoding="utf-8")
            with self.assertRaises(SystemExit):
                dashboard.render_page(template, "{}", "x")


if __name__ == "__main__":
    unittest.main()

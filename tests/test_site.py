"""
Checks the website builder's own parts (site/build.py): visitor counting only when it's set up,
the links between pages, and the sources and licence on every page. Needs no data.

    python -m unittest tests.test_site
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


class SiteTests(unittest.TestCase):
    def test_counting_only_when_set_up(self):
        with mock.patch.object(build.settings, "GOATCOUNTER", None):
            self.assertEqual(build.counting(), "")
            self.assertIn("doesn't count visitors", build.privacy_page())
        with mock.patch.object(build.settings, "GOATCOUNTER", "example"):
            self.assertIn('data-goatcounter="https://example.goatcounter.com/count"', build.counting())
            self.assertIn("GoatCounter", build.privacy_page())

    def test_links_between_pages(self):
        nav = build.nav("workforce.html")
        for page in build.PAGES:
            self.assertIn(f'href="{page}" data-keep', nav)
        self.assertIn('href="workforce.html" data-keep aria-current="page"', nav)
        self.assertEqual(nav.count("aria-current"), 1)

    def test_sources_and_licence_on_every_page(self):
        for topic in build.SOURCES:
            f = build.footer([topic])
            self.assertIn("Open Government Licence v3.0", f)
            for name, url in build.SOURCES[topic]:
                self.assertIn(url, f)
        self.assertIn("Royal Mail", build.footer(["workforce"]))
        self.assertNotIn("Royal Mail", build.footer(["patients"]))

    def test_web_page_parts(self):
        folder = ROOT / "patients" / "dashboards" / "benchmarking"
        page = build.render_web_page(folder / "template.html", folder / "web.js", "T", "data/patients/", ["A1"],
                                     plotly_src="vendor/p.js", head="<!--HEAD-->", nav="<!--NAV-->",
                                     footer="<!--FOOT-->", version="v1")
        self.assertLess(page.index("<!--HEAD-->"), page.index("<!--NAV-->"))
        self.assertLess(page.index("<!--NAV-->"), page.index('id="picker"'))
        self.assertLess(page.index("<!--FOOT-->"), page.index('src="vendor/p.js"'))
        self.assertIn('"version": "v1"', page)
        self.assertIn('<script type="text/plain" id="app">', page)
        self.assertEqual(page.count("const $ ="), 1)   # the shared script once, for the loader and the page


if __name__ == "__main__":
    unittest.main()

"""
Checks the website builder's own parts (site/build.py): visitor counting only when it's set up,
the links between pages, and the sources and licence on every page; and that the publishing
script (site/publish.py) skips when nothing is new and publishes nothing when a step fails.
Needs no data, and never pushes anything.

    python -m unittest tests.test_site
"""

from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location("site_build", ROOT / "site" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)
spec = importlib.util.spec_from_file_location("site_publish", ROOT / "site" / "publish.py")
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)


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



class PublishTests(unittest.TestCase):
    """site/publish.py with every command it runs replaced by a stand-in (nothing runs or is pushed)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        self.ran, self.fails = [], set()
        def fake_run(cmd, log, cwd=None):
            self.ran.append(" ".join(cmd[1:3]))                    # e.g. "run_all.py --web"
            return 1 if any(f in " ".join(cmd) for f in self.fails) else 0
        self.patches = [mock.patch.object(publish, "run", fake_run),
                        mock.patch.object(publish, "push", lambda log: (self.ran.append("push"), 1 if "push" in self.fails else 0)[1]),
                        mock.patch.object(publish, "notify", lambda *a: None),
                        mock.patch.object(publish, "fingerprint", lambda: {"data": "new"}),
                        mock.patch.object(publish, "STATE", d / "published.json"),
                        mock.patch.object(publish, "LOG_DIR", d / "logs")]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def main(self, *argv):
        with mock.patch.object(sys, "argv", ["publish.py", *argv]), redirect_stdout(StringIO()):
            return publish.main()

    def test_publishes_then_skips_when_nothing_is_new(self):
        self.assertEqual(self.main(), 0)
        self.assertIn("push", self.ran)
        self.assertEqual(json.loads(publish.STATE.read_text())["fingerprint"], {"data": "new"})
        self.ran.clear()
        self.assertEqual(self.main(), 0)
        self.assertEqual(self.ran, ["run_all.py --web"])          # updated the data, nothing else
        self.ran.clear()
        self.assertEqual(self.main("--force"), 0)                 # --force publishes anyway
        self.assertIn("push", self.ran)

    def test_nothing_is_published_when_a_step_fails(self):
        for step in ["run_all.py", "unittest", "site/build.py", "push"]:
            self.ran.clear()
            self.fails = {step}
            self.assertEqual(self.main(), 1, step)
            self.assertFalse(publish.STATE.exists(), step)
            if step != "push":
                self.assertNotIn("push", self.ran, step)

    def test_dry_run_builds_but_doesnt_push(self):
        self.assertEqual(self.main("--dry-run"), 0)
        self.assertIn("site/build.py", self.ran)
        self.assertNotIn("push", self.ran)
        self.assertFalse(publish.STATE.exists())


if __name__ == "__main__":
    unittest.main()

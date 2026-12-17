"""
Checks the website's data files (the bundle steps' --web output, data/<topic>/web/) against
the single-page bundles: for the practices the bundles were made for, every figure the web
files give must match the bundle's. The bundles are themselves checked against the raw NHS
files (test_metrics_against_raw.py), so this ties the website to the same figures.

Also spells out what the web pages must do that the bundles did for them, e.g. taking the
picked practices back off a comparator group's role mix (WorkforceTests.test_group_role_mix).

WebPageTests runs each page's web.js (with Node, as the website does) for the bundle's
practices and checks it makes the same bundle the single-file page has.

Needs the bundles and the web files, made from the same data (run the updates with --web);
skipped without them (and WebPageTests without Node). Takes about 20 seconds.

    python -m unittest tests.test_web_data
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common import settings
from common.practices import short_icb
from common.web_data import file_key, web_dir

DATA = ROOT / "data"


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def need(*paths: Path) -> None:
    missing = [str(p.relative_to(ROOT)) for p in paths if not p.exists()]
    if missing:
        raise unittest.SkipTest(f"not made yet: {', '.join(missing)}")


def same_data(test: unittest.TestCase, bundle: dict, web: dict, months=lambda d: d["months"]) -> None:
    """Skip unless the web files were made from the same data as the bundle (same months and practices)."""
    if months(web) != months(bundle) or [p[0] for p in web["practices"]] != [p[0] for p in bundle["practices"]]:
        test.skipTest("the bundle and the web files were made from different data; run both again")


def site_only(test: unittest.TestCase, n: dict, web: Path) -> None:
    """The practices that can be picked are those in settings.SITE_ICB, and the ICB detail is
    only written for that ICB."""
    test.assertEqual(n["site"], [i for i, p in enumerate(n["practices"]) if p[2] == settings.SITE_ICB])
    test.assertTrue(n["site"])
    test.assertEqual([f.stem for f in (web / "icb").glob("*.json")], [file_key(settings.SITE_ICB)])


class PatientsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle, web = DATA / "patients" / "cleaned" / "patients_benchmark_bundle.json", web_dir("patients")
        need(bundle, web / "national.json")
        cls.b, cls.n, cls.web = load(bundle), load(web / "national.json"), web

    def setUp(self):
        same_data(self, self.b, self.n)

    def test_practices_and_grids(self):
        self.assertEqual([p[:2] for p in self.n["practices"]], self.b["practices"])
        for k in ["list", "under15", "over65", "ageSum"]:
            self.assertEqual(self.n[k], self.b[k], k)
        self.assertEqual(self.n["rules"], self.b["rules"])
        self.assertEqual(self.n["filters"], {"sexes": self.b["cube"]["sexes"], "ages": self.b["cube"]["ages"]})

    def test_icb_group_and_name(self):
        icb = self.n["practices"][self.b["self"]][2]
        self.assertEqual([i for i, p in enumerate(self.n["practices"]) if p[2] == icb], self.b["icb"])
        self.assertEqual(self.n["icbs"][icb], self.b["practice"]["icbName"])

    def test_filters(self):
        icb = self.n["practices"][self.b["self"]][2]
        f = load(self.web / "icb" / f"{file_key(icb)}.json")
        self.assertEqual(f["data"], self.b["cube"]["data"])

    def test_only_the_site_icb(self):
        site_only(self, self.n, self.web)


def decode(cells: list[int], dims: list[dict]) -> dict[tuple, int]:
    """[combination, count, ...] -> {(mode, wait, status, staff, slot): count}, so files that
    number the combinations differently can be compared."""
    sizes = [len(d["values"]) for d in dims]
    out = {}
    for cell, n in zip(cells[::2], cells[1::2]):
        vals = []
        for d, size in zip(reversed(dims), reversed(sizes)):
            vals.append(d["values"][cell % size])
            cell //= size
        out[tuple(reversed(vals))] = n
    return out


class AppointmentsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle, web = DATA / "appointments" / "cleaned" / "benchmark_bundle.json", web_dir("appointments")
        need(bundle, web / "national.json")
        cls.b, cls.n, cls.web = load(bundle), load(web / "national.json"), web

    def setUp(self):
        same_data(self, self.b, self.n)

    def test_practices_and_measures(self):
        self.assertEqual([p[:2] for p in self.n["practices"]], self.b["practices"])
        for k in ["total", "rate", "dna", "same", "f2f", "rules", "defs"]:
            self.assertEqual(self.n[k], self.b[k], k)

    def test_icb_group_and_name(self):
        icb = self.n["practices"][self.b["self"]][2]
        self.assertEqual([i for i, p in enumerate(self.n["practices"]) if p[2] == icb], self.b["icb"])
        self.assertEqual(self.n["icbs"][icb], self.b["practice"]["icbName"])

    def test_only_the_site_icb(self):
        if self.n["dims"] is None:
            self.skipTest("the web data has no filters")
        site_only(self, self.n, self.web)

    def test_filters(self):
        if not self.b["cube"]:
            self.skipTest("the bundle has no filters")
        icb = self.n["practices"][self.b["self"]][2]
        f = load(self.web / "icb" / f"{file_key(icb)}.json")
        cube = self.b["cube"]
        self.assertEqual(sorted(f["data"]), sorted(cube["data"]))
        self.assertEqual(f["list"], cube["list"])
        # every ICB value is still there, in the same order (England can add values to the end)
        for mine, everyone in zip(cube["dims"], self.n["dims"]):
            self.assertEqual(mine["key"], everyone["key"])
            self.assertEqual([v for v in everyone["values"] if v in mine["values"]], mine["values"])
        for i, months in cube["data"].items():
            for m, cells in enumerate(months):
                self.assertEqual(decode(f["data"][i][m], self.n["dims"]), decode(cells, cube["dims"]), f"practice {i}, month {m}")


class QofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need(web_dir("qof") / "national.json")
        cls.n = load(web_dir("qof") / "national.json")

    def test_only_the_site_icb(self):
        self.assertEqual({p[2] for p in self.n["practices"]}, {settings.SITE_ICB})
        self.assertEqual(self.n["site"], list(range(len(self.n["practices"]))))
        self.assertEqual(list(self.n["icbs"]), [settings.SITE_ICB])


class WorkforceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        bundle, web = DATA / "workforce" / "cleaned" / "workforce_bundle.json", web_dir("workforce")
        need(bundle, web / "national.json")
        cls.b, cls.n, cls.web = load(bundle), load(web / "national.json"), web
        cls.files = {s["code"]: load(web / "practice" / f"{file_key(s['code'])}.json") for s in cls.b["subjects"]}

    def setUp(self):
        same_data(self, self.b, self.n, months=lambda d: d["meta"]["months"])

    def test_practices_and_grids(self):
        home, local = self.b["meta"]["homeIcb"], self.b["meta"]["labels"]["local"]
        local_codes = {k for k, v in self.n["las"].items() if v[1] == local}
        self.assertEqual(len(local_codes), 1 if local else 0)
        for web, bundle in zip(self.n["practices"], self.b["practices"]):
            code, name, icb, la, imd = web
            # each ICB has one name on the web, its newest spelling ("Isle Of Wight" -> "of")
            self.assertEqual([code, name, int(icb == home), int(la in local_codes), imd,
                              short_icb(self.n["icbs"][icb][1]).lower() if icb else ""],   # no ICB: blank
                             [*bundle[:5], bundle[5].lower()], code)
        self.assertEqual(self.n["grids"], self.b["grids"])
        self.assertEqual(self.n["meta"]["minList"], self.b["meta"]["minList"])
        self.assertEqual(self.n["meta"]["flagRules"], self.b["meta"]["flagRules"])

    def test_only_the_site_practices(self):
        P = self.n["practices"]
        site = [i for i, p in enumerate(P) if p[2] == settings.SITE_ICB]
        self.assertEqual(self.n["site"], site)
        self.assertEqual(sorted(f.stem for f in (self.web / "practice").glob("*.json")),
                         sorted(file_key(P[i][0]) for i in site))
        las = {P[i][3] for i in site if P[i][3]}
        self.assertEqual(set(self.n["las"]), las)
        self.assertEqual(sorted(f.stem for f in (self.web / "groups").glob("*.json")),
                         sorted(["england", f"icb_{file_key(settings.SITE_ICB)}", *(f"la_{file_key(k)}" for k in las)]))

    def test_names(self):
        labels = self.b["meta"]["labels"]
        self.assertEqual(self.n["icbs"][self.b["meta"]["homeIcb"]], [labels["icb"], labels["icbFull"]])
        if labels["local"]:
            la = next(v for v in self.n["las"].values() if v[1] == labels["local"])
            self.assertEqual(la[2], labels["localArea"])

    def test_role_mix_and_roles(self):
        self.assertEqual(self.n["meta"]["mixKeys"], self.b["mix"]["keys"])
        self.assertEqual(self.n["meta"]["mixLayout"], self.b["mix"]["layout"])
        self.assertEqual(self.n["meta"]["roles"], self.b["roles"]["meta"])
        for code, f in self.files.items():
            self.assertEqual(f["mix"], self.b["mix"]["subjects"][code], code)
            self.assertEqual(f["roles"], self.b["roles"]["data"][code], code)

    def test_group_role_mix(self):
        """A group's web totals include every practice; taking off the bundle's practices that
        were counted (in the group that month, big enough, and with good enough data) gives the
        bundle's totals, which leave them out. The web page must do the same for the picked
        practices."""
        labels, home = self.b["meta"]["labels"], self.b["meta"]["homeIcb"]
        P, G, MIN = self.n["practices"], self.n["grids"], self.n["meta"]["minList"]
        layout = list(self.n["meta"]["mixLayout"].values())
        files = {}
        groups = {"England": ("england", lambda code, m: True),
                  labels["icb"]: (f"icb_{file_key(home)}", lambda code, m: self.files[code]["icb"][m] == home)}
        if labels["local"]:
            la = next(k for k, v in self.n["las"].items() if v[1] == labels["local"])
            groups[labels["local"]] = (f"la_{file_key(la)}", lambda code, m: P[self.idx(code)][3] == la)
        for name, (file, member) in groups.items():
            files[name] = load(self.web / "groups" / f"{file}.json")
            for strict in ("0", "1"):
                for m, want in enumerate(self.b["mix"]["groups"][f"{name}|{strict}"]):
                    got = list(files[name][strict][m])
                    for code, f in self.files.items():
                        i = self.idx(code)
                        if f["mix"][m] is None or not member(code, m) or (G["pts"][m][i] or 0) < MIN:
                            continue
                        pos = cat = 0
                        for g, n in enumerate(layout):
                            q = int(G["q"][m][4 * i + g])
                            if q != 3 and (not int(strict) or (q in (0, 1) and str(i) not in G["flag"][m])):
                                for k in range(n):
                                    got[pos + k] -= f["mix"][m][cat + k]
                                got[pos + n] -= G["pts"][m][i]
                            pos, cat = pos + n + 1, cat + n
                    for k, (a, b) in enumerate(zip(got, want)):
                        self.assertAlmostEqual(a, b, delta=0.002, msg=f"{name}|{strict}, month {m}, column {k}")

    def idx(self, code: str) -> int:
        return next(s["i"] for s in self.b["subjects"] if s["code"] == code)


def close(test: unittest.TestCase, got, want, where="", delta=0.002) -> None:
    """got == want, allowing numbers to differ by `delta` (rounding after adding up)."""
    if isinstance(want, dict):
        test.assertEqual(sorted(got), sorted(want), where)
        for k in want:
            close(test, got[k], want[k], f"{where}.{k}", delta)
    elif isinstance(want, list):
        test.assertEqual(len(got), len(want), where)
        for k, (a, b) in enumerate(zip(got, want)):
            close(test, a, b, f"{where}[{k}]", delta)
    elif isinstance(want, (int, float)) and not isinstance(want, bool) and isinstance(got, (int, float)):
        test.assertAlmostEqual(got, want, delta=delta, msg=where)
    else:
        test.assertEqual(got, want, where)


class WebPageTests(unittest.TestCase):
    """The website's pages make the same bundle as the single-file pages, for the same practices."""

    def page_bundle(self, topic: str, bundle: Path, codes) -> tuple[dict, dict]:
        if not shutil.which("node"):
            self.skipTest("needs Node to run the pages' web.js")
        need(bundle, web_dir(topic) / "national.json")
        b = load(bundle)
        out = subprocess.run(["node", str(ROOT / "tests" / "web_bundle.mjs"), topic, *codes(b)],
                             capture_output=True, text=True, check=True)
        page = json.loads(out.stdout)
        page.pop("__note", None)
        return page, b

    def test_patients(self):
        page, b = self.page_bundle("patients", DATA / "patients" / "cleaned" / "patients_benchmark_bundle.json",
                                   lambda b: [b["practices"][i][0] for i in b["choices"]])
        same_data(self, b, page)
        for x in (page, b):
            x["dates"].pop("built")
        self.assertEqual(page, b)

    def test_appointments(self):
        page, b = self.page_bundle("appointments", DATA / "appointments" / "cleaned" / "benchmark_bundle.json",
                                   lambda b: [b["practices"][i][0] for i in b["choices"]])
        same_data(self, b, page)
        for x in (page, b):
            x["dates"].pop("built")
        pc, bc = page.pop("cube"), b.pop("cube")
        self.assertEqual(page, b)
        if bc:
            self.assertEqual(pc["list"], bc["list"])
            self.assertEqual(sorted(pc["data"]), sorted(bc["data"]))
            for i in bc["data"]:
                for m, cells in enumerate(bc["data"][i]):
                    self.assertEqual(decode(pc["data"][i][m], pc["dims"]), decode(cells, bc["dims"]), f"practice {i}, month {m}")

    def test_qof(self):
        page, b = self.page_bundle("qof", DATA / "qof" / "cleaned" / "qof_bundle.json",
                                   lambda b: [b["practices"][i][0] for i in b["choices"]])
        if page["years"] != b["years"] or page["practices"] != b["practices"]:
            self.skipTest("the bundle and the web files were made for different data or ICBs; run both again")
        for x in (page, b):
            x["dates"].pop("built")
        self.assertEqual(page, b)

    def test_workforce(self):
        page, b = self.page_bundle("workforce", DATA / "workforce" / "cleaned" / "workforce_bundle.json",
                                   lambda b: [s["code"] for s in b["subjects"]])
        same_data(self, b, page, months=lambda d: d["meta"]["months"])
        for x in (page, b):
            x["meta"].pop("built")
            x["meta"]["dates"].pop("built")
            x["meta"]["labels"].pop("pcn", None)   # not on the page
            for p in x["practices"]:
                p[5] = p[5].lower()                # the ICB names' spelling (see WorkforceTests)
        close(self, page, b, "bundle")


if __name__ == "__main__":
    unittest.main()

"""
Tests for updating each dashboard on its own: the steps each update.py runs, run_all.py's
choice of update scripts, common/pipeline.py (skipping when nothing is new, the lock, the
exit codes), and the practice lookup the patients pages now use. Run from the project root:

    python -m unittest discover tests
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
import zipfile
from argparse import Namespace
from datetime import date
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import run_all
from common import pipeline, settings


def load(path: str):
    """Import a script that isn't in a package, e.g. patients/dashboards/benchmarking/update.py."""
    spec = importlib.util.spec_from_file_location(path.replace("/", "_").removesuffix(".py"), ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


UPDATES = {d: load(script) for d, script in run_all.DASHBOARDS.items()}
patients_step2 = load("patients/data_processing/step2_read_files.py")
patients_step1 = load("patients/data_processing/step1_download.py")
appointments_measures = load("appointments/data_processing/measures.py")
appointments_step2 = load("appointments/data_processing/step2_read_zips.py")


def scripts(plan):
    return [s.script for s in plan.fetch + plan.make]


def options(update, argv):
    """What an update script makes of its command line."""
    with mock.patch.object(update, "run_update", lambda name, plan, force: (name, plan, force)):
        return update.main(argv)


class UpdatePlanTests(unittest.TestCase):
    def test_each_dashboard_needs_only_its_own_topic(self):
        # The patients and workforce pages need nothing from another topic; the appointments
        # pages need the patients list sizes, and nothing needs the appointments data
        for dashboard, update in UPDATES.items():
            _, plan, _ = options(update, [])
            topics = {s.split("/")[0] for s in scripts(plan)}
            want = {"patients_benchmark": {"patients"}, "workforce_benchmark": {"workforce"},
                    "appointments_benchmark": {"patients", "appointments"}, "qof_benchmark": {"qof"},
                    "telephony_benchmark": {"patients", "telephony"},
                    "feedback_benchmark": {"patients", "feedback"}}[dashboard]
            self.assertEqual(topics, want, dashboard)
            self.assertTrue(all("step1_download" in s.script or "lookups" in s.script for s in plan.fetch), dashboard)
            self.assertTrue(plan.make[-1].script.endswith("build_dashboard.py"), dashboard)

    def test_defaults_come_from_settings(self):
        name, plan, force = options(UPDATES["appointments_benchmark"], [])
        self.assertEqual((name, force), ("appointments_benchmark", False))
        self.assertEqual(plan.make[2].args, ["--practice", settings.PRACTICES[0], "--choices", *settings.PRACTICES])

    def test_a_name_gives_the_run_its_own_folder_and_force_is_passed_on(self):
        pages = str(ROOT / "dashboards" / "other_practice")
        _, plan, force = options(UPDATES["appointments_benchmark"], ["--practices", "A1", "--name", "Other Practice!", "--force"])
        self.assertTrue(force)
        self.assertEqual(plan.make[2].args, ["--practice", "A1", "--choices", "A1"])
        self.assertEqual(plan.make[-1].args, ["--out-dir", pages])

    def test_workforce_options(self):
        _, plan, _ = options(UPDATES["workforce_benchmark"], ["--practices", "A1", "B2", "--la", "Leeds", "--group-name", "Ours"])
        self.assertEqual(plan.make[0].args, ["--practices", "A1", "B2", "--la", "Leeds", "--group-name", "Ours"])


class RunAllTests(unittest.TestCase):
    def args(self, **kw):
        a = dict(practices=None, la=None, group_name=None, name=None, force=False, web=False, only=None)
        a.update(kw)
        return Namespace(**a)

    def test_defaults_are_every_benchmark(self):
        got = dict(run_all.commands(self.args()))
        self.assertEqual(list(got), ["patients_benchmark", "appointments_benchmark", "workforce_benchmark", "qof_benchmark",
                                     "telephony_benchmark", "feedback_benchmark"])
        self.assertEqual(got["patients_benchmark"][1:], ["--practices", *settings.PRACTICES])

    def test_other_practices(self):
        got = dict(run_all.commands(self.args(practices=["A1", "B2"], name="X", force=True, la="Leeds")))
        self.assertEqual(got["patients_benchmark"][1:], ["--practices", "A1", "B2", "--name", "X", "--force"])
        self.assertEqual(got["workforce_benchmark"][1:], ["--practices", "A1", "B2", "--name", "X", "--force", "--la", "Leeds"])
        got = dict(run_all.commands(self.args(web=True, only=["workforce_benchmark"])))
        self.assertEqual(got["workforce_benchmark"][1:], ["--practices", *settings.PRACTICES, "--web"])
        got = dict(run_all.commands(self.args(only=["workforce_benchmark"])))
        self.assertEqual(list(got), ["workforce_benchmark"])

    def test_web_adds_a_web_data_step_to_each_benchmark(self):
        for dashboard in run_all.DASHBOARDS:
            _, plan, _ = options(UPDATES[dashboard], [])
            self.assertNotIn("--web", [a for s in plan.make for a in s.args], dashboard)
            _, plan, _ = options(UPDATES[dashboard], ["--web"])
            self.assertEqual(plan.make[-1].args, ["--web"], dashboard)
            self.assertEqual(plan.make[-1].script, plan.make[-3].script, dashboard)   # the bundle step again
            self.assertEqual(plan.outputs, [f"data/{dashboard.split('_')[0]}/web/national.json"], dashboard)

    def test_every_script_in_a_plan_exists(self):
        for dashboard, update in UPDATES.items():
            _, plan, _ = options(update, [])
            for s in scripts(plan):
                self.assertTrue((ROOT / s).exists(), f"{dashboard}: {s}")


class PipelineTests(unittest.TestCase):
    """run_update with small stand-in scripts, in a temporary project folder."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = self.root = Path(self.dir.name)
        (root / "raw").mkdir()
        (root / "raw" / "edition1.csv").write_text("1")
        (root / "fetch.py").write_text("print('downloading')\n")
        (root / "build.py").write_text(
            "import sys, pathlib\np = pathlib.Path(sys.argv[1]); p.write_text('page'); print(f'Wrote {p}')\n")
        (root / "fail.py").write_text("raise SystemExit('broken')\n")
        self.patches = [mock.patch.object(pipeline, "PROJECT_ROOT", root),
                        mock.patch.object(pipeline, "DATA_DIR", root / "data"),
                        mock.patch.object(pipeline, "STATE_DIR", root / "data" / ".state"),
                        mock.patch.object(pipeline, "LOCK_FILE", root / "data" / ".update.lock"),
                        mock.patch.object(pipeline, "LOG_DIR", root / "logs"),
                        mock.patch.object(pipeline, "CODE_DIRS", ["code"])]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.dir.cleanup()

    def plan(self, make="build.py"):
        page = str(self.root / "page.html")
        return pipeline.Plan(fetch=[pipeline.Step("Download", "fetch.py")], watched=["raw"],
                             make=[pipeline.Step("Build", make, [page])])

    def run_quietly(self, plan, force=False):
        with redirect_stdout(StringIO()) as out:
            code = pipeline.run_update("test", plan, force)
        return code, out.getvalue()

    def test_skips_when_nothing_is_new(self):
        code, out = self.run_quietly(self.plan())
        self.assertEqual(code, 0)
        self.assertIn("Updated: page.html", out)
        code, out = self.run_quietly(self.plan())
        self.assertEqual(code, 0)
        self.assertIn("already up to date", out)
        self.assertIn("downloading", out)                        # downloads always run

    def test_remakes_after_new_data_a_missing_page_or_force(self):
        self.run_quietly(self.plan())
        (self.root / "raw" / "edition2.csv").write_text("2")
        self.assertIn("Updated", self.run_quietly(self.plan())[1])
        (self.root / "page.html").unlink()
        self.assertIn("Updated", self.run_quietly(self.plan())[1])
        self.assertIn("Updated", self.run_quietly(self.plan(), force=True)[1])

    def test_a_fresh_copy_of_the_same_code_is_not_a_change(self):
        (self.root / "code").mkdir()
        (self.root / "code" / "x.py").write_text("print(1)")
        self.run_quietly(self.plan())
        os.utime(self.root / "code" / "x.py", (1, 1))           # as after a new checkout: same code, new time
        self.assertIn("already up to date", self.run_quietly(self.plan())[1])
        (self.root / "code" / "x.py").write_text("print(2)")    # changed code
        self.assertIn("Updated", self.run_quietly(self.plan())[1])

    def test_remakes_when_another_output_is_missing(self):
        plan = self.plan()
        plan.outputs = ["web.json"]
        (self.root / "web.json").write_text("{}")
        self.run_quietly(plan)
        self.assertIn("already up to date", self.run_quietly(plan)[1])
        (self.root / "web.json").unlink()
        self.assertIn("Updated", self.run_quietly(plan)[1])

    def test_a_failed_step_is_tried_again_next_time(self):
        code, out = self.run_quietly(self.plan(make="fail.py"))
        self.assertEqual(code, 1)
        self.assertIn("FAILED: step 2 (Build)", out)
        self.assertFalse((self.root / "data" / ".update.lock").exists())   # the lock is let go
        self.assertIn("Updated", self.run_quietly(self.plan())[1])

    def test_writes_a_log(self):
        self.run_quietly(self.plan())
        logs = list((self.root / "logs" / "test").glob("*.log"))
        self.assertEqual(len(logs), 1)
        self.assertIn("Wrote", logs[0].read_text(encoding="utf-8"))

    def test_lock_left_by_a_finished_process_is_removed(self):
        (self.root / "data").mkdir()
        (self.root / "data" / ".update.lock").write_text(json.dumps({"pid": 999_999_999, "dashboard": "old"}))
        with mock.patch.object(pipeline, "pid_alive", lambda pid: False):
            code, out = self.run_quietly(self.plan())
        self.assertEqual(code, 0)
        self.assertIn("no longer running", out)

    def test_gives_up_waiting_for_a_running_update(self):
        (self.root / "data").mkdir()
        (self.root / "data" / ".update.lock").write_text(json.dumps({"pid": os.getpid() + 1, "dashboard": "other"}))
        with mock.patch.object(pipeline, "pid_alive", lambda pid: True), \
             mock.patch.object(settings, "LOCK_WAIT_MINUTES", 0):
            code, out = self.run_quietly(self.plan())
        self.assertEqual(code, 2)
        self.assertIn("Gave up", out)

    def test_folder_name(self):
        self.assertEqual(pipeline.folder_name("Other Practice!"), "other_practice")


class PracticeLookupTests(unittest.TestCase):
    def test_latest_name_and_latest_icb(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            pd.DataFrame({"PRACTICE_CODE": ["A1", "B2"], "PRACTICE_NAME": ["OLD NAME", "GONE SURGERY"],
                          "STP_CODE": ["S1", "S1"]}).to_csv(d / "june-2022_gp-reg-pat-prac-map.csv", index=False)
            pd.DataFrame({"PRACTICE_CODE": ["A1"], "PRACTICE_NAME": ["NEW NAME"], "PCN_CODE": ["P1"],
                          "PCN_NAME": ["MY PCN"], "ICB_CODE": ["Q1"], "ICB_NAME": ["NHS Somewhere ICB"]}
                         ).to_csv(d / "map.csv", index=False)
            with zipfile.ZipFile(d / "october-2026_gp-reg-pat-prac-map.zip", "w") as z:
                z.write(d / "map.csv", "gp-reg-pat-prac-map.csv")
            (d / "map.csv").unlink()
            with mock.patch.object(patients_step2, "MAP_DIR", d):
                got = patients_step2.practice_lookup().set_index("GP_CODE")
        self.assertEqual(got.loc["A1", ["GP_NAME", "ICB_CODE", "PCN_NAME", "EDITION"]].tolist(),
                         ["NEW NAME", "Q1", "MY PCN", "2026-10-01"])
        self.assertEqual(got.loc["B2", "GP_NAME"], "GONE SURGERY")
        self.assertTrue(pd.isna(got.loc["B2", "ICB_CODE"]))      # closed before ICBs began

    def test_finds_both_files_on_an_edition_page(self):
        links = [("https://x/gp-reg-pat-prac-quin-age.zip", "... 5-year age groups (Regions-ICBs) zip 2 MB"),
                 ("https://x/gp-reg-pat-prac-map.zip", "... Mapping (Commissioning Regions- ICBs) zip 129 KB")]
        got = {what: patients_step1.find_file_url(links, text, name) for what, (_, text, name) in patients_step1.FILES.items()}
        self.assertEqual(got, {"5-year age groups": links[0][0], "mapping": links[1][0]})


class Step1RevisedFiles(unittest.TestCase):
    """The newest editions' pages are checked again, and a file NHS England has replaced is
    downloaded in place of ours."""
    PAGE = ('<a href="https://x/{q}">5-year age groups zip</a> <a href="https://x/gp-reg-pat-prac-map.zip">Mapping</a>'
            '<dt>Publication Date:</dt><dd>12 Nov 2026</dd>')

    def run_edition(self, page_file, recheck):
        calls = []

        class Resp:
            status_code, text = 200, self.PAGE.format(q=page_file)
            def raise_for_status(self): pass

        class Session:
            def get(s, url, **kw):
                calls.append(url)
                return Resp()

        def fake_download(session, url, dest, headers):
            dest.write_text(url)
            return dest
        with mock.patch.object(patients_step1, "download", fake_download), mock.patch.object(patients_step1.time, "sleep"), \
                redirect_stdout(StringIO()):
            got = patients_step1.get_edition(Session(), date(2026, 11, 1), recheck=recheck)
        return got, calls

    def test_replaced_file_is_downloaded_again(self):
        with tempfile.TemporaryDirectory() as d:
            raw = Path(d)
            (raw / "mapping").mkdir()
            (raw / "november-2026_gp-reg-pat-prac-quin-age.zip").write_text("old")
            (raw / "mapping" / "november-2026_gp-reg-pat-prac-map.zip").write_text("map")
            files = {k: (raw / "mapping" if k == "mapping" else raw, t, n) for k, (_, t, n) in patients_step1.FILES.items()}
            with mock.patch.object(patients_step1, "RAW_DIR", raw), mock.patch.object(patients_step1, "FILES", files):
                got, calls = self.run_edition("gp-reg-pat-prac-quin-age.zip", recheck=False)
                self.assertEqual(calls, [])                                   # all saved: page not opened
                got, calls = self.run_edition("gp-reg-pat-prac-quin-age.zip", recheck=True)
                self.assertEqual(len(calls), 1)                               # opened, nothing new
                self.assertEqual(got["5-year age groups"].read_text(), "old")
                got, _ = self.run_edition("gp-reg-pat-prac-quin-age_V2.zip", recheck=True)
                self.assertEqual(got["5-year age groups"].name, "november-2026_gp-reg-pat-prac-quin-age_V2.zip")
                self.assertFalse((raw / "november-2026_gp-reg-pat-prac-quin-age.zip").exists())   # old one gone
                self.assertEqual(json.loads((raw / "published.json").read_text()),
                                 {"november-2026": {"published": "2026-11-12"}})


class AppointmentsMeasureValues(unittest.TestCase):
    def found(self, **drop):
        f = {d: set(v) for d, v in appointments_measures.DIMS.items()}
        for d, v in drop.items():
            f[d].discard(v)
        return f

    def test_all_values_present(self):
        appointments_measures.check_values(self.found(), "x")

    def test_renamed_value_stops_the_run(self):
        with self.assertRaises(SystemExit) as e:
            appointments_measures.check_values(self.found(APPT_STATUS="DNA"), "zip / file")
        self.assertIn("APPT_STATUS 'DNA'", str(e.exception))

    def test_new_value_is_noted(self):
        f = self.found()
        f["APPT_MODE"].add("Hologram")
        with redirect_stdout(StringIO()) as out:
            appointments_measures.check_values(f, "x")
        self.assertIn("Hologram", out.getvalue())

    def test_a_file_without_status_skips_the_status_check(self):
        f = self.found()
        f["APPT_STATUS"] = {"Unknown"}            # Aug-Nov 2022: every status filled in as "Unknown"
        appointments_measures.check_values(f, "x", skip={"APPT_STATUS"})
        with self.assertRaises(SystemExit):
            appointments_measures.check_values(f, "x")


class AppointmentsOlderFiles(unittest.TestCase):
    """The 2022-23 files: no status column (Aug-Nov 2022) and dates written as 01-Dec-22."""

    def chunk(self, dates, status=True):
        d = {"GP_CODE": [" a1 "] * len(dates), "APPOINTMENT_MONTH_START_DATE": dates,
             "COUNT_OF_APPOINTMENTS": ["5"] * len(dates)}
        for dim, values in appointments_measures.DIMS.items():
            if dim != "APPT_STATUS" or status:
                d[dim] = [values[0]] * len(dates)
        return pd.DataFrame(d)

    def test_both_date_styles(self):
        got = appointments_step2.clean(self.chunk(["01AUG2022", "01-Dec-22", "01SEP2026"]))
        self.assertEqual(got["APPOINTMENT_MONTH"].dt.strftime("%Y-%m").tolist(), ["2022-08", "2022-12", "2026-09"])
        self.assertEqual(got["GP_CODE"].tolist(), ["A1"] * 3)

    def test_no_status_column_becomes_unknown(self):
        got = appointments_step2.clean(self.chunk(["01SEP2022"], status=False))
        self.assertEqual(got["APPT_STATUS"].tolist(), ["Unknown"])
        self.assertEqual(got["COUNT_OF_APPOINTMENTS"].tolist(), [5])

    def test_zips_before_the_first_month_are_left_out(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ["december-2022_x.zip", "january-2023_x.zip", "march-2023_x.zip"]:
                (Path(d) / name).write_bytes(b"")
            with mock.patch.object(appointments_step2, "RAW_DIR", Path(d)), \
                 mock.patch.object(appointments_step2, "SINCE", pd.Timestamp("2023-01-01")):
                got = [p.name for _, p in appointments_step2.zips_newest_first()]
        self.assertEqual(got, ["march-2023_x.zip", "january-2023_x.zip"])

    def test_unknown_date_style_stops_the_run(self):
        with self.assertRaises(SystemExit):
            appointments_step2.clean(self.chunk(["2022/08/01"]))


if __name__ == "__main__":
    unittest.main()

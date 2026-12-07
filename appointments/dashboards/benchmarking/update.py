"""
Update the appointments benchmarking dashboard with the latest NHS data
Author: Rob Porteous
inputs: --practices <codes> --name <name for this run's folder> --force --web
output: dashboards/appointments_benchmark.html (or dashboards/<name>/...)
        with --web, also data/appointments/web/ (the website's data files)

    python appointments/dashboards/benchmarking/update.py
    python appointments/dashboards/benchmarking/update.py --practices <code> --name "Other practice"

Description:
Downloads any new appointments publications and patients editions (the page shows
appointments per 1,000 registered patients), then, only if something is new, processes
them and rebuilds the page. The page opens on the first practice and offers the others in
its Practice drop-down (if they're in the same ICB). Defaults are in common/settings.py.
Safe to schedule: see common/pipeline.py for the lock, the log files and the exit codes.
Takes about 20 minutes when there's new data (reading the appointments zips is most of it).
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.pipeline import Plan, Step, out_dir_args, parse, parser, run_update

DASHBOARD = "appointments_benchmark"


def plan(a) -> Plan:
    return Plan(
        fetch=[Step("Patients: download", "patients/data_processing/step1_download.py"),
               Step("Appointments: download", "appointments/data_processing/step1_download.py")],
        watched=["data/patients/raw", "data/appointments/raw"],
        make=[Step("Patients: read files", "patients/data_processing/step2_read_files.py"),
              Step("Appointments: read zips (~15 min)", "appointments/data_processing/step2_read_zips.py"),
              Step("Appointments: make benchmark bundle", "appointments/data_processing/step3_make_bundle.py",
                   ["--practice", a.practices[0], "--choices", *a.practices]),
              Step("Appointments: build benchmark page", "appointments/dashboards/benchmarking/build_dashboard.py",
                   out_dir_args(a))]
             + ([Step("Appointments: make web data (~3 min)", "appointments/data_processing/step3_make_bundle.py", ["--web"])]
                if a.web else []),
        outputs=["data/appointments/web/national.json"] if a.web else [])


def main(argv=None) -> int:
    a = parse(parser(__doc__, settings.PRACTICES, "practices on the page; it opens on the first"), argv)
    return run_update(DASHBOARD, plan(a), a.force)


if __name__ == "__main__":
    sys.exit(main())

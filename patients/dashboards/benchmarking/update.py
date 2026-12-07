"""
Update the patients benchmarking dashboard with the latest NHS data
Author: Rob Porteous
inputs: --practices <codes> --name <name for this run's folder> --force --web
output: dashboards/patients_benchmark.html (or dashboards/<name>/...)
        with --web, also data/patients/web/ (the website's data files)

    python patients/dashboards/benchmarking/update.py
    python patients/dashboards/benchmarking/update.py --practices <code> --name "Other practice"

Description:
Downloads any new patients editions, then, only if something is new, processes them and
rebuilds the page. Needs only the patients data. The page opens on the first practice and
offers the others in its Practice drop-down (if they're in the same ICB). Defaults are in
common/settings.py.
Safe to schedule: see common/pipeline.py for the lock, the log files and the exit codes.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.pipeline import Plan, Step, out_dir_args, parse, parser, run_update

DASHBOARD = "patients_benchmark"


def plan(a) -> Plan:
    return Plan(
        fetch=[Step("Patients: download", "patients/data_processing/step1_download.py")],
        watched=["data/patients/raw"],
        make=[Step("Patients: read files", "patients/data_processing/step2_read_files.py"),
              Step("Patients: make benchmark bundle", "patients/data_processing/step3_make_benchmark_bundle.py",
                   ["--practice", a.practices[0], "--choices", *a.practices]),
              Step("Patients: build benchmark page", "patients/dashboards/benchmarking/build_dashboard.py",
                   out_dir_args(a))]
             + ([Step("Patients: make web data", "patients/data_processing/step3_make_benchmark_bundle.py", ["--web"])]
                if a.web else []),
        outputs=["data/patients/web/national.json"] if a.web else [])


def main(argv=None) -> int:
    a = parse(parser(__doc__, settings.PRACTICES, "practices on the page; it opens on the first"), argv)
    return run_update(DASHBOARD, plan(a), a.force)


if __name__ == "__main__":
    sys.exit(main())

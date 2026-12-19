"""
Update the patient feedback (GP Friends and Family Test) benchmarking dashboard with the latest NHS data
Author: Rob Porteous
inputs: --practices <codes> --name <name for this run's folder> --force --web
output: dashboards/feedback_benchmark.html (or dashboards/<name>/...)
        with --web, also data/feedback/web/ (the website's data files)

    python feedback/dashboards/benchmarking/update.py
    python feedback/dashboards/benchmarking/update.py --practices <code> --name "Other practice"

Description:
Downloads any new GP Friends and Family Test editions and patients editions (for the practices'
names and ICBs), then, only if something is new, processes them and rebuilds the page. The page
opens on the first practice and offers the others in its Practice drop-down (if they're in the
same ICB). Defaults are in common/settings.py.
Safe to schedule: see common/pipeline.py for the lock, the log files and the exit codes.
Takes about a minute when there's new data.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.pipeline import Plan, Step, out_dir_args, parse, parser, run_update

DASHBOARD = "feedback_benchmark"


def plan(a) -> Plan:
    return Plan(
        fetch=[Step("Patients: download", "patients/data_processing/step1_download.py"),
               Step("Feedback: download", "feedback/data_processing/step1_download.py")],
        watched=["data/patients/raw", "data/feedback/raw"],
        make=[Step("Patients: read files", "patients/data_processing/step2_read_files.py"),
              Step("Feedback: read files", "feedback/data_processing/step2_read_files.py"),
              Step("Feedback: make benchmark bundle", "feedback/data_processing/step3_make_bundle.py",
                   ["--practice", a.practices[0], "--choices", *a.practices]),
              Step("Feedback: build benchmark page", "feedback/dashboards/benchmarking/build_dashboard.py",
                   out_dir_args(a))]
             + ([Step("Feedback: make web data", "feedback/data_processing/step3_make_bundle.py", ["--web"])]
                if a.web else []),
        outputs=["data/feedback/web/national.json"] if a.web else [])


def main(argv=None) -> int:
    a = parse(parser(__doc__, settings.PRACTICES, "practices on the page; it opens on the first"), argv)
    return run_update(DASHBOARD, plan(a), a.force)


if __name__ == "__main__":
    sys.exit(main())

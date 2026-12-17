"""
Update the QOF benchmarking dashboard with the latest NHS data
Author: Rob Porteous
inputs: --practices <codes> --name <name for this run's folder> --force --web
output: dashboards/qof_benchmark.html (or dashboards/<name>/...)
        with --web, also data/qof/web/ (the website's data files)

    python qof/dashboards/benchmarking/update.py
    python qof/dashboards/benchmarking/update.py --practices <code> --name "Other practice"

Description:
Downloads any new QOF year, then, only if something is new, processes it and rebuilds the
page. Needs only the QOF data. The page opens on the first practice and offers the others in
its Practice drop-down (if they're in the same ICB). Defaults are in common/settings.py.
Safe to schedule: see common/pipeline.py for the lock, the log files and the exit codes.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.pipeline import Plan, Step, out_dir_args, parse, parser, run_update

DASHBOARD = "qof_benchmark"


def plan(a) -> Plan:
    return Plan(
        fetch=[Step("QOF: download", "qof/data_processing/step1_download.py")],
        watched=["data/qof/raw"],
        make=[Step("QOF: read zips", "qof/data_processing/step2_read_zips.py"),
              Step("QOF: make bundle", "qof/data_processing/step3_make_bundle.py",
                   ["--practice", a.practices[0], "--choices", *a.practices]),
              Step("QOF: build benchmark page", "qof/dashboards/benchmarking/build_dashboard.py", out_dir_args(a))]
             + ([Step("QOF: make web data", "qof/data_processing/step3_make_bundle.py", ["--web"])] if a.web else []),
        outputs=["data/qof/web/national.json"] if a.web else [])


def main(argv=None) -> int:
    a = parse(parser(__doc__, settings.PRACTICES, "practices on the page; it opens on the first"), argv)
    return run_update(DASHBOARD, plan(a), a.force)


if __name__ == "__main__":
    sys.exit(main())

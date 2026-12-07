"""
Update the GP workforce benchmarking dashboard with the latest NHS data
Author: Rob Porteous
inputs: --practices <codes> --la <local authority> --group-name <name>
        --name <name for this run's folder> --force --web
output: dashboards/workforce_benchmark.html (or dashboards/<name>/...)
        with --web, also data/workforce/web/ (the website's data files)

    python workforce/dashboards/benchmarking/update.py
    python workforce/dashboards/benchmarking/update.py --practices B86055 B86075 --group-name "Our PCN" --la Leeds

Description:
Downloads any new workforce editions and the lookups, then, only if something is new,
processes them and rebuilds the page. Needs only the workforce data. Defaults are in
common/settings.py and workforce/data_processing/config.py.
Safe to schedule: see common/pipeline.py for the lock, the log files and the exit codes.
"""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common import settings
from common.pipeline import Plan, Step, out_dir_args, parse, parser, run_update

DASHBOARD = "workforce_benchmark"


def plan(a) -> Plan:
    who = (["--practices", *a.practices] + (["--la", a.la] if a.la else [])
           + (["--group-name", a.group_name] if a.group_name else []))
    return Plan(
        fetch=[Step("Workforce: download", "workforce/data_processing/step1_download.py"),
               Step("Workforce: get lookups", "workforce/data_processing/step2_get_lookups.py")],
        watched=["data/workforce/raw", "data/workforce/lookups"],
        make=[Step("Workforce: read files", "workforce/data_processing/step3_load.py", who),
              Step("Workforce: make bundle", "workforce/data_processing/step4_make_bundle.py", who),
              Step("Workforce: build benchmark page", "workforce/dashboards/benchmarking/build_dashboard.py",
                   out_dir_args(a))]
             + ([Step("Workforce: make web data", "workforce/data_processing/step4_make_bundle.py", ["--web"])]
                if a.web else []),
        outputs=["data/workforce/web/national.json"] if a.web else [])


def main(argv=None) -> int:
    p = parser(__doc__, settings.PRACTICES, "practices to benchmark; each one, and all of them together, can be chosen")
    p.add_argument("--la", help="local comparator group: a local authority name or code (default: the first practice's)")
    p.add_argument("--group-name", help="name for the practices added together, e.g. BrisDoc")
    a = parse(p, argv)
    return run_update(DASHBOARD, plan(a), a.force)


if __name__ == "__main__":
    sys.exit(main())

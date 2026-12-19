"""
Update every benchmarking dashboard: runs each one's update.py in turn
Author: Rob Porteous
Date: 4/11/2026
inputs: --practices <practice codes> --la <local authority> --group-name <name>
        --name <name for this run's folders> --force --web --only <dashboard> ...
output: dashboards/appointments_benchmark.html, dashboards/patients_benchmark.html,
        dashboards/workforce_benchmark.html, dashboards/qof_benchmark.html,
        dashboards/telephony_benchmark.html, dashboards/feedback_benchmark.html
        (a log per dashboard in logs/)

    python run_all.py
    python run_all.py --practices <code> --name "Other practice"
    python run_all.py --only patients_benchmark workforce_benchmark

Each dashboard's update script can also be run (and scheduled) on its own: see DASHBOARDS
below. If one fails the others still run; the exit code is the worst of theirs (0 ok,
1 a step failed, 2 gave up waiting for another update).
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))
from common import settings
from common.pipeline import folder_name

DASHBOARDS = {
    "patients_benchmark":     "patients/dashboards/benchmarking/update.py",
    "appointments_benchmark": "appointments/dashboards/benchmarking/update.py",
    "workforce_benchmark":    "workforce/dashboards/benchmarking/update.py",
    "qof_benchmark":          "qof/dashboards/benchmarking/update.py",
    "telephony_benchmark":    "telephony/dashboards/benchmarking/update.py",
    "feedback_benchmark":     "feedback/dashboards/benchmarking/update.py",
}


def commands(a: argparse.Namespace) -> list[tuple[str, list[str]]]:
    """(dashboard, the update script and its options) for each dashboard to update."""
    common = (["--practices", *(a.practices or settings.PRACTICES)]
              + (["--name", a.name] if a.name else []) + (["--force"] if a.force else [])
              + (["--web"] if a.web else []))
    out = []
    for dashboard, script in DASHBOARDS.items():
        if a.only and dashboard not in a.only:
            continue
        args = list(common)
        if dashboard == "workforce_benchmark":
            args += (["--la", a.la] if a.la else []) + (["--group-name", a.group_name] if a.group_name else [])
        out.append((dashboard, [script, *args]))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practices", nargs="+", metavar="CODE",
                   help=f"practice codes; the pages open on the first (default {' '.join(settings.PRACTICES)})")
    p.add_argument("--la", help="workforce local comparator: a local authority name or code (default: the first practice's)")
    p.add_argument("--group-name", help="workforce: name for the practices added together, e.g. BrisDoc")
    p.add_argument("--name", help="saves the pages in dashboards/<name>/ (default: straight into dashboards/)")
    p.add_argument("--force", action="store_true", help="remake every page even if there's no new data")
    p.add_argument("--web", action="store_true",
                   help="also write the website's data files (data/<topic>/web/)")
    p.add_argument("--only", nargs="+", choices=list(DASHBOARDS), metavar="DASHBOARD",
                   help="update just these: " + ", ".join(DASHBOARDS))
    a = p.parse_args()
    if a.name is not None and not folder_name(a.name):
        p.error("--name needs at least one letter or number")
    if a.practices:
        a.practices = list(dict.fromkeys(c.strip().upper() for c in a.practices))

    started, results = time.time(), {}
    for dashboard, cmd in commands(a):
        print(f"\n{'#' * 70}\n# {dashboard}\n{'#' * 70}", flush=True)
        results[dashboard] = subprocess.run([sys.executable, str(PROJECT_ROOT / cmd[0]), *cmd[1:]],
                                            cwd=PROJECT_ROOT).returncode

    print(f"\nFinished in {(time.time() - started) / 60:,.1f} minutes:")
    for dashboard, code in results.items():
        print(f"    {dashboard:<24} {'OK' if code == 0 else 'FAILED (see logs/' + dashboard + '/)'}")
    sys.exit(max(results.values(), default=0))


if __name__ == "__main__":
    main()

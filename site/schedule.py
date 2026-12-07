"""
Run the website update (site/publish.py) every week on this Mac
Author: Rob Porteous

    python site/schedule.py install     # every Friday at 07:00 (if the Mac is asleep then, as soon as it wakes)
    python site/schedule.py run-now     # run the scheduled job straight away, as the schedule would
    python site/schedule.py status      # is it installed, and how did the last run go
    python site/schedule.py uninstall

Description:
Uses macOS's own scheduler (launchd): a job file in ~/Library/LaunchAgents runs site/publish.py
with this project's Python, as you, while you're logged in. Each run's log is in logs/publish/;
a notification says if a run failed. Only for macOS.
"""

from __future__ import annotations

import argparse
import os
import plistlib
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LABEL = "uk.gp-benchmarking.publish"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = PROJECT_ROOT / "logs" / "publish" / "scheduler.log"   # anything printed before publish.py's own log starts
WEEKDAY, HOUR, MINUTE = 5, 7, 0                              # Friday 07:00 (NHS England publishes on Thursdays)
TARGET = f"gui/{os.getuid()}"


def launchctl(*args: str, quiet: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=quiet, text=True)


def install() -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    job = {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, str(PROJECT_ROOT / "site" / "publish.py")],
        "WorkingDirectory": str(PROJECT_ROOT),
        "StartCalendarInterval": {"Weekday": WEEKDAY, "Hour": HOUR, "Minute": MINUTE},
        "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
        # git, osascript, and node for the tests (Homebrew's folders included)
        "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"},
        "ProcessType": "Background",
    }
    if PLIST.exists():
        launchctl("bootout", f"{TARGET}/{LABEL}", quiet=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    with open(PLIST, "wb") as f:
        plistlib.dump(job, f)
    r = launchctl("bootstrap", TARGET, str(PLIST), quiet=True)
    if r.returncode != 0:
        raise SystemExit(f"launchctl couldn't load {PLIST}: {r.stderr.strip()}")
    print(f"Installed: site/publish.py runs every Friday at {HOUR:02d}:{MINUTE:02d} ({PLIST}).")
    print("Run it now with: python site/schedule.py run-now")


def uninstall() -> None:
    launchctl("bootout", f"{TARGET}/{LABEL}", quiet=True)
    PLIST.unlink(missing_ok=True)
    print("Uninstalled: the website update no longer runs by itself.")


def status() -> None:
    r = launchctl("print", f"{TARGET}/{LABEL}", quiet=True)
    if r.returncode != 0:
        print("Not installed (python site/schedule.py install).")
        return
    keep = ("state =", "last exit code", "runs =")
    print(f"Installed: every Friday at {HOUR:02d}:{MINUTE:02d}.")
    for line in r.stdout.splitlines():
        if line.strip().startswith(keep):
            print("  " + line.strip())
    logs = sorted((PROJECT_ROOT / "logs" / "publish").glob("*.log"))
    if logs:
        tail = logs[-1].read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1:]
        print(f"Last run's log: {logs[-1]}\n  {tail[0] if tail else ''}")


def run_now() -> None:
    r = launchctl("kickstart", f"{TARGET}/{LABEL}", quiet=True)
    if r.returncode != 0:
        raise SystemExit("Not installed (python site/schedule.py install).")
    print("Started. Follow it in the newest file in logs/publish/.")


def main():
    if sys.platform != "darwin":
        raise SystemExit("This uses macOS's scheduler. Elsewhere, run site/publish.py from cron or Task Scheduler.")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["install", "uninstall", "status", "run-now"])
    {"install": install, "uninstall": uninstall, "status": status, "run-now": run_now}[p.parse_args().action]()


if __name__ == "__main__":
    main()

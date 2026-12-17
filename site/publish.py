"""
Update the website: download any new NHS England data, check it, build the site and publish it
Author: Rob Porteous
inputs: --force (publish even if nothing is new)  --no-update (skip the downloads)  --dry-run (don't push)
output: the gh-pages branch of this repository's GitHub remote (origin), which GitHub Pages serves;
        a log per run in logs/publish/

    python site/publish.py
    python site/publish.py --dry-run          # everything except the push

Description:
Runs on this computer, not on GitHub: NHS England's website refuses downloads from GitHub's
servers. site/schedule.py runs it every week.
1. Runs run_all.py --web: downloads any new editions and, if there are any, remakes the
   website's data files.
2. Stops there if the website's data and code are the same as when it last published.
3. Runs the tests, builds the site (site/build.py) and pushes it to the gh-pages branch as a
   single commit, replacing the last one, so the repository doesn't grow with every update.
If anything fails, nothing is published (the site keeps its last version), the reason is in the
log, and a notification says so. Exit codes: 0 = published, or nothing new; 1 = failed.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from common import settings
from common.pipeline import CODE_DIRS, CODE_SUFFIXES, files_fingerprint
from common.web_data import web_dir

SITE = PROJECT_ROOT / "site_out"
BRANCH = "gh-pages"
STATE = PROJECT_ROOT / "data" / ".state" / "published.json"   # what was last published
LOG_DIR = PROJECT_ROOT / "logs" / "publish"
TOPICS = ["patients", "appointments", "workforce", "qof"]


class Log:
    """Everything to the screen and to logs/publish/<date-time>.log (the newest few are kept)."""
    def __init__(self):
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self.path = LOG_DIR / f"{datetime.now():%Y-%m-%d_%H%M%S}.log"
        self.file = open(self.path, "w", encoding="utf-8")
        for old in sorted(LOG_DIR.glob("*.log"))[:-settings.LOGS_KEPT]:
            old.unlink(missing_ok=True)

    def __call__(self, text: str = "") -> None:
        print(text, flush=True)
        self.file.write(text + "\n")
        self.file.flush()

    def close(self) -> None:
        self.file.close()


def notify(title: str, text: str) -> None:
    """A macOS notification (nothing elsewhere), so a scheduled run that fails is noticed."""
    if sys.platform == "darwin":
        script = f"display notification {json.dumps(text)} with title {json.dumps(title)}"
        subprocess.run(["osascript", "-e", script], capture_output=True)


def run(cmd: list[str], log: Log, cwd: Path = PROJECT_ROOT) -> int:
    """Run a command, copying what it prints into the log. Returns its exit code."""
    log(f"\n$ {' '.join(cmd)}")
    with subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace") as proc:
        for line in proc.stdout:
            log(line.rstrip("\n"))
    return proc.returncode


def fingerprint() -> dict:
    """What the site is made from: the website's data files (by size and time changed) and the
    code and settings (by content). If neither has changed, there's nothing new to publish."""
    return {"data": files_fingerprint([web_dir(t) for t in TOPICS]),
            "code": files_fingerprint([PROJECT_ROOT / d for d in [*CODE_DIRS, "site"]], CODE_SUFFIXES, content=True)}


def push(log: Log) -> int:
    """site_out/ as the only commit on the gh-pages branch of origin (replacing what was there)."""
    remote = subprocess.run(["git", "remote", "get-url", "origin"], cwd=PROJECT_ROOT,
                            capture_output=True, text=True).stdout.strip()
    if not remote:
        log("No 'origin' remote to publish to (git remote add origin <the GitHub repository's address>).")
        return 1
    me = {k: subprocess.run(["git", "config", f"user.{k}"], cwd=PROJECT_ROOT, capture_output=True, text=True).stdout.strip()
          for k in ("name", "email")}
    git = ["git", "-c", f"user.name={me['name']}", "-c", f"user.email={me['email']}"]
    steps = [git + ["init", "-q", "-b", BRANCH], git + ["add", "-A"],
             git + ["commit", "-q", "-m", f"Site built {datetime.now():%d %b %Y %H:%M}"],
             git + ["push", "--force", remote, BRANCH]]
    for cmd in steps:
        if run(cmd, log, cwd=SITE) != 0:
            return 1
    return 0


def main() -> int:
    log = Log()
    try:
        return update(log)
    finally:
        log.close()


def update(log: Log) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--force", action="store_true", help="remake and publish everything, even if nothing is new")
    p.add_argument("--no-update", action="store_true", help="skip the downloads; publish what's already here")
    p.add_argument("--dry-run", action="store_true", help="do everything except the push")
    a = p.parse_args()
    started = time.time()
    log(f"Website update, {datetime.now():%d/%m/%Y %H:%M}. Log: {log.path}")

    def failed(what: str) -> int:
        log(f"\nFAILED: {what}. Nothing was published; the site keeps its last version.")
        notify("GP benchmarking: update failed", f"{what}. See {log.path.name} in logs/publish/.")
        return 1

    py = sys.executable
    if not a.no_update and run([py, "run_all.py", "--web", *(["--force"] if a.force else [])], log) != 0:
        return failed("Updating the data (see the messages above, or logs/<dashboard>/)")

    now = fingerprint()
    try:
        last = json.loads(STATE.read_text())
    except (OSError, ValueError):
        last = {}
    if not a.force and last.get("fingerprint") == now:
        log(f"\nNothing new since the site was published on {last.get('published', '?')}.")
        return 0

    if run([py, "-m", "unittest", "discover", "tests"], log) != 0:
        return failed("The tests")
    if run([py, "site/build.py"], log) != 0:
        return failed("Building the site")
    if a.dry_run:
        log(f"\nDry run: built {SITE}, not published.")
        return 0
    if push(log) != 0:
        return failed("Pushing the site to GitHub")

    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"published": datetime.now().isoformat(timespec="seconds"), "fingerprint": now}, indent=1))
    log(f"\nPublished in {(time.time() - started) / 60:,.1f} minutes.")
    notify("GP benchmarking: site updated", "The new data is published.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""
Running one dashboard's update: the steps that download, process and build it, in order.
Each dashboard's update.py lists its steps and calls run_update(); this does the rest:

1. Waits for any other update that's using the data folder to finish (a lock file), so two
   scheduled jobs never write the same files at once.
2. Runs the download steps. They only fetch editions that aren't saved yet.
3. Skips everything else if nothing has changed since this update last finished: no new
   downloads, no changed code or settings (compared by content, so a fresh copy of the code,
   e.g. on a scheduled GitHub run, isn't a change), the same options, and its pages and any
   other outputs (e.g. the website's data with --web) still there.
   --force runs everything anyway.
4. Otherwise runs the remaining steps, stopping at the first one that fails.
5. Writes everything it prints to logs/<dashboard>/<date-time>.log, keeping the newest few.

Exit codes, for a scheduler: 0 = updated, or already up to date; 1 = a step failed;
2 = gave up waiting for another update to finish.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from common import settings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
STATE_DIR = DATA_DIR / ".state"          # what each update last finished with
LOCK_FILE = DATA_DIR / ".update.lock"
LOG_DIR = PROJECT_ROOT / "logs"
# The code and settings that make the pages: if any of these change, the pages are made again
CODE_DIRS = ["common", "appointments", "patients", "workforce", "qof", "telephony", "feedback", "vendor"]
CODE_SUFFIXES = {".py", ".html", ".css", ".xlsx", ".js"}
WROTE_PAGE = re.compile(r"^Wrote (.+?\.html)\b")   # how the page builders report a finished page


@dataclass
class Step:
    label: str
    script: str                          # relative to the project root
    args: list[str] = field(default_factory=list)


@dataclass
class Plan:
    """One dashboard's update: the download steps (always run), the folders they download
    into (new files there mean there's new data), and the steps that make the pages."""
    fetch: list[Step]
    watched: list[str]                   # folders, relative to the project root
    make: list[Step]
    outputs: list[str] = field(default_factory=list)   # other files the make steps write (relative to
                                                        # the project root); remade if missing


# SECTION 1: Options every update takes

def folder_name(name: str) -> str:
    """'Other Practice' -> 'other_practice'."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def parser(description: str, practices: list[str], practices_help: str) -> argparse.ArgumentParser:
    """The options every update script has."""
    p = argparse.ArgumentParser(description=description, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--practices", nargs="+", metavar="CODE", default=practices,
                   help=f"{practices_help} (default {' '.join(practices)}, from common/settings.py)")
    p.add_argument("--name", help="saves the pages in dashboards/<name>/ (default: straight into dashboards/)")
    p.add_argument("--force", action="store_true", help="make the pages even if there's no new data")
    p.add_argument("--web", action="store_true",
                   help="also write the website's data files for every practice (data/<topic>/web/)")
    return p


def parse(p: argparse.ArgumentParser, argv: list[str] | None = None) -> argparse.Namespace:
    a = p.parse_args(argv)
    if a.name is not None and not folder_name(a.name):
        p.error("--name needs at least one letter or number")
    a.practices = list(dict.fromkeys(c.strip().upper() for c in a.practices))
    return a


def out_dir_args(a: argparse.Namespace, base: str = "dashboards") -> list[str]:
    """The page builders' --out-dir, when the run has its own folder (inside `base`, relative
    to the project root: dashboards/ for the benchmarks)."""
    return ["--out-dir", str(PROJECT_ROOT / base / folder_name(a.name))] if a.name else []


# SECTION 2: The log: everything goes to the screen and to the log file

class Log:
    def __init__(self, dashboard: str):
        folder = LOG_DIR / dashboard
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / f"{datetime.now():%Y-%m-%d_%H%M%S}.log"
        self.file = open(self.path, "w", encoding="utf-8")
        for old in sorted(folder.glob("*.log"))[:-settings.LOGS_KEPT]:
            old.unlink(missing_ok=True)

    def __call__(self, text: str = "") -> None:
        print(text, flush=True)
        self.file.write(text + "\n")
        self.file.flush()

    def close(self) -> None:
        self.file.close()


# SECTION 3: The lock, so only one update uses the data folder at a time

def pid_alive(pid: int) -> bool:
    if os.name == "nt":   # Windows: os.kill would end the process, so ask Windows instead
        import ctypes
        handle = ctypes.windll.kernel32.OpenProcess(0x100000, False, pid)   # SYNCHRONIZE
        if not handle:
            return False
        still_running = ctypes.windll.kernel32.WaitForSingleObject(handle, 0) == 0x102   # WAIT_TIMEOUT
        ctypes.windll.kernel32.CloseHandle(handle)
        return still_running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def take_lock(dashboard: str, log: Log) -> bool:
    """True once this update holds the lock; False if it waited too long."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + settings.LOCK_WAIT_MINUTES * 60
    said = False
    while True:
        try:
            fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, json.dumps({"pid": os.getpid(), "dashboard": dashboard,
                                     "started": datetime.now().isoformat(timespec="seconds")}).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                holder = json.loads(LOCK_FILE.read_text())
            except (OSError, ValueError):
                holder = {}
            if not holder.get("pid") or not pid_alive(int(holder["pid"])):
                log(f"Removing a lock left by an update that's no longer running ({holder.get('dashboard', '?')})")
                LOCK_FILE.unlink(missing_ok=True)
                continue
            if time.time() > deadline:
                return False
            if not said:
                log(f"Waiting for the {holder.get('dashboard')} update (started {holder.get('started')}) to finish ...")
                said = True
            time.sleep(30)


def release_lock() -> None:
    try:
        if json.loads(LOCK_FILE.read_text()).get("pid") == os.getpid():
            LOCK_FILE.unlink()
    except (OSError, ValueError):
        pass


# SECTION 4: Has anything changed since the last time?

def files_fingerprint(folders: list[Path], suffixes: set[str] | None = None, content: bool = False) -> str:
    """A short code that changes whenever a file in these folders is added, removed or changed.
    Files are compared by size and time changed, or with content=True by what's in them (for the
    code, which is small, so a fresh copy of the same code counts as the same)."""
    h = hashlib.sha256()
    for folder in folders:
        if not folder.exists():
            continue
        for f in sorted(folder.rglob("*")):
            if not f.is_file() or "__pycache__" in f.parts or f.suffix == ".part":
                continue
            if suffixes is not None and f.suffix.lower() not in suffixes:
                continue
            if content:
                h.update(f"{f.relative_to(PROJECT_ROOT).as_posix()}|{hashlib.sha256(f.read_bytes()).hexdigest()}\n".encode())
            else:
                st = f.stat()
                h.update(f"{f.relative_to(PROJECT_ROOT)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


def state_file(dashboard: str, plan: Plan) -> Path:
    """Each set of options (e.g. a run for other practices) keeps its own record."""
    options = json.dumps([[s.script, s.args] for s in plan.fetch + plan.make])
    return STATE_DIR / f"{dashboard}_{hashlib.sha256(options.encode()).hexdigest()[:10]}.json"


def fingerprint(plan: Plan) -> dict:
    return {"data": files_fingerprint([PROJECT_ROOT / w for w in plan.watched]),
            "code": files_fingerprint([PROJECT_ROOT / d for d in CODE_DIRS], CODE_SUFFIXES, content=True)}


def up_to_date(path: Path, now: dict, outputs: list[str] = ()) -> bool:
    try:
        last = json.loads(path.read_text())
    except (OSError, ValueError):
        return False
    return (last.get("fingerprint") == now and last.get("pages")
            and all(Path(p).exists() for p in last["pages"])
            and all((PROJECT_ROOT / o).exists() for o in outputs))


# SECTION 5: Running the steps

def run_step(n: int, total: int, step: Step, log: Log) -> tuple[bool, list[str]]:
    """Run one script; True if it worked, and the pages it wrote."""
    log(f"\n{'=' * 70}\n[{n}/{total}] {step.label}\n    {step.script} {' '.join(step.args)}\n{'=' * 70}")
    started = time.time()
    env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"}
    pages = []
    with subprocess.Popen([sys.executable, str(PROJECT_ROOT / step.script), *step.args], cwd=PROJECT_ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          encoding="utf-8", errors="replace", env=env) as proc:
        for line in proc.stdout:
            line = line.rstrip("\n")
            log(line)
            m = WROTE_PAGE.match(line)
            if m:
                pages.append(str(Path(m.group(1)).resolve()))
    if proc.returncode != 0:
        return False, pages
    log(f"    done in {time.time() - started:,.0f} seconds")
    return True, pages


def run_update(dashboard: str, plan: Plan, force: bool = False) -> int:
    """Run one dashboard's update. Returns the exit code (see the top of this file)."""
    log = Log(dashboard)
    log(f"{dashboard} update, {datetime.now():%d/%m/%Y %H:%M}. Log: {log.path}")
    if not take_lock(dashboard, log):
        log(f"\nGave up after waiting {settings.LOCK_WAIT_MINUTES} minutes for another update to finish "
            f"(or delete {LOCK_FILE} if no update is running).")
        log.close()
        return 2
    try:
        total = len(plan.fetch) + len(plan.make)
        for n, step in enumerate(plan.fetch, 1):
            ok, _ = run_step(n, total, step, log)
            if not ok:
                log(f"\nFAILED: step {n} ({step.label}). See the messages above. Downloads already saved are kept.")
                return 1

        state, now = state_file(dashboard, plan), fingerprint(plan)
        if not force and up_to_date(state, now, plan.outputs):
            log(f"\nNo new data or changes since the last update, so the pages are already up to date "
                f"(--force makes them anyway).")
            return 0

        pages: list[str] = []
        for n, step in enumerate(plan.make, len(plan.fetch) + 1):
            ok, wrote = run_step(n, total, step, log)
            pages += wrote
            if not ok:
                log(f"\nFAILED: step {n} ({step.label}). See the messages above.")
                return 1

        STATE_DIR.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"dashboard": dashboard, "finished": datetime.now().isoformat(timespec="seconds"),
                                     "fingerprint": now, "pages": pages}, indent=1))
        log(f"\nUpdated: " + ", ".join(Path(p).name for p in pages))
        return 0
    finally:
        release_lock()
        log.close()

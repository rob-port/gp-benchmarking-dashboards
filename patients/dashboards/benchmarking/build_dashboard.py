"""
Build the patients benchmarking dashboard from the data bundle
Author: Rob Porteous
Date: 4/11/2026
reads:  data/patients/cleaned/patients_benchmark_bundle.json   (from data_processing/step3_make_benchmark_bundle.py)
        template.html                               (next to this script)
output: dashboards/patients_benchmark.html

Description:
No calculating happens here: the bundle already holds every figure. This drops the
bundle into the template, builds in the chart library so the page works offline, and
saves one self-contained HTML file to send to people.
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Folders are found relative to this script, so it works from any working directory
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent   # <topic>/dashboards/<name>/ -> project root
BUNDLE = PROJECT_ROOT / "data" / "patients" / "cleaned" / "patients_benchmark_bundle.json"
TEMPLATE = SCRIPT_DIR / "template.html"   # the page design; this script fills in the data
OUT_DIR = PROJECT_ROOT / "dashboards"

sys.path.insert(0, str(PROJECT_ROOT))   # so the shared helpers in common/ can be imported
from common.dashboard import render_page


# SECTION 2: Filling in the template and saving the page

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", help="output HTML path (default: dashboards/patients_benchmark.html)")
    p.add_argument("--out-dir", help="folder for the page, if --out isn't given (default: dashboards/)")
    a = p.parse_args()

    if not BUNDLE.exists():
        raise SystemExit(f"Couldn't find {BUNDLE}. Run data_processing/step3_make_benchmark_bundle.py first.")
    text = BUNDLE.read_text(encoding="utf-8")
    practice = json.loads(text)["practice"]

    # Drop the bundle and the page title into the template, and build in the chart library
    html = render_page(TEMPLATE, text, f"{practice['name']} Patient List Benchmarking")

    out_dir = Path(a.out_dir) if a.out_dir else OUT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    out = Path(a.out) if a.out else out_dir / "patients_benchmark.html"   # practices are picked on the page
    out.write_text(html, encoding="utf-8")
    print(f"Wrote {out}")


if __name__ == "__main__":
    main()

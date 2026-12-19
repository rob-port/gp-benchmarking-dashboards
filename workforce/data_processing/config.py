"""
Settings for the GP workforce benchmarking: who we are, which comparisons to make, and how
the NHS England workforce roles are grouped (read from workforce/role_mapping.xlsx).
Author: Rob Porteous
Date: 26/11/2026

Description:
Everything here is meant to be read and changed by people, not just code. The role
groupings (which category each staff role belongs to) are not in this file: they're in
workforce/role_mapping.xlsx, which this file reads (SECTION 5), so they can be agreed and
edited with stakeholders in Excel.

Column names in the NHS file look like TOTAL_<ROLE>_<HC|FTE>, e.g. TOTAL_DPC_PHARMA_FTE.
In this file a role is referred to by its <ROLE> part (its "stem"), e.g. "DPC_PHARMA".
"""

# SECTION 1: Who the benchmarking is about
# The default practices are common/settings.py PRACTICES, shared with the other dashboards.
# Others can be chosen with update.py or run_all.py --practices
# (and --la, --group-name), or the same options on steps 3 and 4. subjects.py then fills in
# the rest from the data: each practice's name, the ICB and PCN (those of the first
# practice), and the local authority for the local comparator group (by default, the one
# the first practice's main surgery is in).

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))   # the project root, for common/
from common import settings

DEFAULT_PRACTICES = settings.PRACTICES

# Short names: for a group of practices (used for them added together), for an ICB (where the
# ICB's own name is long), and wording for a local authority's area. Set in common/settings.py.
GROUP_NAMES = {frozenset(codes): name for codes, name in settings.GROUP_NAMES.items()}
ICB_SHORT_NAMES = settings.ICB_SHORT_NAMES
AREA_DESCRIPTIONS = settings.AREA_DESCRIPTIONS

# Filled in by subjects.choose() before the benchmarking runs (see subjects.py for each one)
PRACTICES: dict[str, str] = {}   # code -> name, in the order given
COMBINED = None                  # the code for the practices added together (None for one practice)
SUBJECT_NAMES: dict[str, str] = {}
HOME_ICB = HOME_PCN = None
LABELS: dict[str, str] = {}
LOCAL_LA = None                  # local authority name, as in data/workforce/lookups/practice_postcode_la.csv

# Practices with fewer registered patients than this are left out of the comparator
# medians and quartiles (same rule as the patients benchmarking dashboard)
MIN_LIST = 1_000


# SECTION 2: Data-quality flags
# Each staff group has its own flag (GP_SOURCE, NURSE_SOURCE, DPC_SOURCE, ADMIN_SOURCE).
# They're boiled down to four levels. "missing" means the figures are blank, not zero, so
# the practice is always left out of that staff group's comparisons.

SOURCE_LEVELS = {
    "Fully provided": "provided",
    "Includes FTE Estimates": "partly estimated",          # headcount provided, some FTE estimated
    "Fully estimated - no data provided": "estimated",
    "Fully estimated - no valid or current data": "estimated",
    "No data provided": "missing",
    "No valid or current data": "missing",
}
# Which levels count as "good enough" when the "exclude estimated practices" option is on
QUALITY_STRICT = {"provided", "partly estimated"}


# SECTION 3: Staff groups
# Group -> (the file's total column stem, the source flag column, the prefix of its roles)

STAFF_GROUPS = {
    "GP":    {"total": "GP",      "source": "GP_SOURCE",    "prefix": "GP_"},
    "Nurse": {"total": "NURSES",  "source": "NURSE_SOURCE", "prefix": "N_"},
    "DPC":   {"total": "DPC",     "source": "DPC_SOURCE",   "prefix": "DPC_"},
    "Admin": {"total": "ADMIN",   "source": "ADMIN_SOURCE", "prefix": "ADMIN_"},
}
# The totals the dashboard's ratios are made from (TOTAL_<stem>_FTE). NHS England leaves one
# blank when it has no figure for the practice (a fully estimated staff group), which isn't the
# same as 0 staff, so step3_load notes which were blank (BLANK_<stem>_FTE) and they stay blank.
HEADLINE_FTE = ["GP_EXTGL", "GP", "GP_EXTG", "GP_EXL", "NURSES", "DPC", "ADMIN"]


# SECTION 4: GP definitions
# The four GP totals overlap (they're different definitions of "a GP"), so they're kept as
# "definitions". The GP roles (in role_mapping.xlsx) don't overlap and add up to TOTAL_GP
# exactly (checked for every practice in October 2026); partner/provider, senior partner,
# salaried and retainer add up to TOTAL_GP_EXTGL.

GP_DEFINITIONS = {
    "GP_EXTGL": "Qualified GPs (excl. trainees and locums)",   # the headline
    "GP_EXL":   "GPs excl. locums (incl. trainees)",
    "GP_EXTG":  "GPs excl. trainees (incl. locums)",
    "GP":       "All GPs (incl. trainees and locums)",
}
HEADLINE_GP = "GP_EXTGL"

# SECTION 5: Role groupings, read from workforce/role_mapping.xlsx
# The categories each role belongs to live in a spreadsheet so they can be agreed and edited
# with stakeholders (Aqib Rahman, One Care) and used when explaining the data. Nothing about
# role groupings is set in code. See the workbook's About sheet for how to edit it.

from pathlib import Path as _Path

import pandas as _pd

ROLE_MAPPING_FILE = _Path(__file__).resolve().parent.parent / "role_mapping.xlsx"
_PRACTICE_SHEET, _PCN_SHEET = "Practice roles", "PCN roles"


def _read_role_mapping():
    """Read and check the workbook. Returns (practice roles table, PCN roles table)."""
    if not ROLE_MAPPING_FILE.exists():
        raise SystemExit(f"Couldn't find the role mapping workbook {ROLE_MAPPING_FILE}")
    try:
        prac = _pd.read_excel(ROLE_MAPPING_FILE, sheet_name=_PRACTICE_SHEET, dtype=str)
        pcn = _pd.read_excel(ROLE_MAPPING_FILE, sheet_name=_PCN_SHEET, dtype=str)
    except ValueError as e:
        raise SystemExit(f"{ROLE_MAPPING_FILE.name}: {e}. The sheets must be called "
                         f"'{_PRACTICE_SHEET}' and '{_PCN_SHEET}'.")
    prac = prac.apply(lambda c: c.str.strip() if c.dtype == object else c)
    pcn = pcn.apply(lambda c: c.str.strip() if c.dtype == object else c)
    problems = []
    need = ["Staff group", "NHS column", "Role", "Category"]
    miss = [c for c in need if c not in prac.columns]
    if miss:
        raise SystemExit(f"{ROLE_MAPPING_FILE.name}, sheet '{_PRACTICE_SHEET}': missing column(s) {miss}")
    prac = prac.dropna(how="all")
    for k, r in prac.iterrows():
        row = f"'{_PRACTICE_SHEET}' row {k + 2}"
        if r["Staff group"] not in STAFF_GROUPS:
            problems.append(f"{row}: Staff group must be one of {list(STAFF_GROUPS)}, not '{r['Staff group']}'")
        elif not str(r["NHS column"]).startswith(STAFF_GROUPS[r["Staff group"]]["prefix"]):
            problems.append(f"{row}: NHS column '{r['NHS column']}' doesn't belong to staff group {r['Staff group']}")
        for c in ("NHS column", "Role", "Category"):
            if _pd.isna(r[c]) or not str(r[c]):
                problems.append(f"{row}: {c} is blank")
    dup = prac["NHS column"][prac["NHS column"].duplicated()].tolist()
    if dup:
        problems.append(f"'{_PRACTICE_SHEET}': NHS column listed more than once: {dup}")
    need = ["NHS staff group", "NHS detailed staff role", "Staff group", "Category (direct patient care only)"]
    miss = [c for c in need if c not in pcn.columns]
    if miss:
        raise SystemExit(f"{ROLE_MAPPING_FILE.name}, sheet '{_PCN_SHEET}': missing column(s) {miss}")
    pcn = pcn.dropna(how="all")
    # the same role name can appear under different NHS staff groups (e.g. "Other"), so a row
    # is identified by the NHS staff group and the role name together
    key = pcn["NHS staff group"] + " / " + pcn["NHS detailed staff role"]
    dup = key[key.duplicated()].tolist()
    if dup:
        problems.append(f"'{_PCN_SHEET}': role listed more than once: {dup}")
    for k, r in pcn.iterrows():
        if r["Staff group"] == "DPC" and _pd.isna(r["Category (direct patient care only)"]):
            problems.append(f"'{_PCN_SHEET}' row {k + 2}: direct patient care role '{r['NHS detailed staff role']}' has no category")
    if problems:
        raise SystemExit(f"Problems in {ROLE_MAPPING_FILE.name}:\n  " + "\n  ".join(problems))
    return prac, pcn


_PRAC_MAP, _PCN_MAP = _read_role_mapping()


def _roles_for(group: str) -> dict:
    """{stem: (role name, category)} for one staff group, in the sheet's order."""
    g = _PRAC_MAP[_PRAC_MAP["Staff group"] == group]
    return {r["NHS column"]: (r["Role"], r["Category"]) for _, r in g.iterrows()}


GP_ROLES = _roles_for("GP")
NURSE_ROLES = _roles_for("Nurse")
DPC_CATEGORIES = _roles_for("DPC")
ADMIN_ROLES = _roles_for("Admin")

# Every role in one place: stem -> (staff group, role name, category)
ROLES = {}
for _group, _roles in [("GP", GP_ROLES), ("Nurse", NURSE_ROLES), ("DPC", DPC_CATEGORIES), ("Admin", ADMIN_ROLES)]:
    for _stem, (_name, _cat) in _roles.items():
        ROLES[_stem] = (_group, _name, _cat)

# PCN-employed roles: (NHS staff group, exact NHS role name) -> direct patient care category
PCN_DPC_CATEGORIES = {(r["NHS staff group"], r["NHS detailed staff role"]): r["Category (direct patient care only)"]
                      for _, r in _PCN_MAP.iterrows() if r["Staff group"] == "DPC"}

# SECTION 6: The ratios
# (the dashboard works the same ratios out in its MEAS, so the page can add practices together and
# switch GP definition; keep the two the same)
# name: (numerator - a GP definition, a staff group total or "CLINICAL", label)
# All are FTE per 10,000 registered patients, plus patients per GP FTE (headline GP).

RATIOS = {
    "gp_fte_per_10k":       ("GP_EXTGL", "GP FTE per 10,000 patients (qualified, excl. trainees and locums)"),
    "gp_all_fte_per_10k":   ("GP",       "GP FTE per 10,000 (all GPs incl. trainees and locums)"),
    "gp_extg_fte_per_10k":  ("GP_EXTG",  "GP FTE per 10,000 (excl. trainees, incl. locums)"),
    "gp_exl_fte_per_10k":   ("GP_EXL",   "GP FTE per 10,000 (excl. locums, incl. trainees)"),
    "nurse_fte_per_10k":    ("NURSES",   "Nurse FTE per 10,000 patients"),
    "dpc_fte_per_10k":      ("DPC",      "Direct patient care FTE per 10,000 patients"),
    "clinical_fte_per_10k": ("CLINICAL", "All clinical FTE per 10,000 (GP all + nurse + DPC)"),
    "admin_fte_per_10k":    ("ADMIN",    "Admin / non-clinical FTE per 10,000 patients"),
}
PATIENTS_PER_GP = "patients_per_gp_fte"   # patients per headline GP FTE


# SECTION 7: Sense-check flags
# Figures that are very unlikely to be real staffing (usually a multi-site organisation
# recording everyone against one practice code). Flagged practices are shown, but can be left
# out of comparisons with the "exclude estimated and flagged" option. The practices being benchmarked are never hidden.
FLAG_MIN_GP_ALL_PER_10K = 1.0      # under 1 GP FTE (any kind) per 10,000 patients
FLAG_MIN_ADMIN_PER_10K = 2.0       # under 2 admin FTE per 10,000 patients
FLAG_MAX_TIMES_MEDIAN = 5.0        # GP, nurse, DPC or admin over 5x that month's England median

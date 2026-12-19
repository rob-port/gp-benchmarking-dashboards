"""
Every practice's staffing for one month, with ratios, lookups and sense-check flags: the
table step4_make_bundle.py builds the dashboard from (for every month)
Author: Rob Porteous
Date: 26/11/2026
reads:  data/workforce/lookups/*   (from step2_get_lookups.py; optional - without them there's
                                    no local authority, IMD or weighting)

Use:
    from practice_table import practice_table
    t = practice_table(prac, staff, "2026-10-01")   # prac, staff from step3_load.load_processed()

Description:
Ratios are FTE per 10,000 registered (or weighted) patients, and patients per qualified GP
FTE. FTE, not headcount, because headcount flatters practices with more part-time staff.
Weighted ratios use each practice's weighting from the newest year of payments saved (weighted / registered patients, NHS
Payments to General Practice) applied to this month's list. The sense-check flags (SECTION 3)
mark figures very unlikely to be real staffing; the dashboard can leave those practices out.
"""

# SECTION 1: Set-up

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import config as C

SCRIPT_DIR = Path(__file__).resolve().parent
DATA_DIR = SCRIPT_DIR.parent.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
LOOKUPS = DATA_DIR / "lookups"

NUMERATORS = C.HEADLINE_FTE
GROUP_OF = {"GP_EXTGL": "GP", "GP": "GP", "GP_EXTG": "GP", "GP_EXL": "GP", "NURSES": "Nurse", "DPC": "DPC", "ADMIN": "Admin"}
QUALITY_COL = {k: g["source"].replace("_SOURCE", "_QUALITY") for k, g in C.STAFF_GROUPS.items()}
RANK = {"provided": 0, "partly estimated": 1, "estimated": 2, "missing": 3, "unknown": 3}


# SECTION 2: Practice-level table for one month

def practice_table(prac: pd.DataFrame, staff: pd.DataFrame, month: str) -> pd.DataFrame:
    """Every practice in `month`: FTE by group, patients, quality flags and lookups."""
    p = prac[prac["MONTH"] == month].set_index("PRAC_CODE").copy()
    s = staff[(staff["MONTH"] == month) & (staff["MEASURE"] == "FTE") & staff["ROLE_STEM"].isin(NUMERATORS)]
    fte = s.pivot_table(index="PRAC_CODE", columns="ROLE_STEM", values="VALUE", aggfunc="sum")
    fte = fte.reindex(index=p.index, columns=NUMERATORS).fillna(0.0)   # zero rows weren't saved
    for stem in NUMERATORS:                                             # ...but no data stays blank:
        fte.loc[p[QUALITY_COL[GROUP_OF[stem]]].eq("missing"), stem] = np.nan   # "No data provided"
        blank = f"BLANK_{stem}_FTE"                                     # and NHS England's own blanks
        if blank in p:                                                  # (fully estimated groups)
            fte.loc[p[blank].fillna(False).astype(bool), stem] = np.nan
    fte["CLINICAL"] = fte["GP"] + fte["NURSES"] + fte["DPC"]
    fte.columns = [f"FTE_{c}" for c in fte.columns]
    t = p.join(fte)
    q = t[[QUALITY_COL[g] for g in ("GP", "Nurse", "DPC")]].apply(lambda col: col.map(RANK))
    t["CLINICAL_QUALITY"] = q.max(axis=1).map({v: k for k, v in RANK.items()})
    return add_flags(add_ratios(add_lookups(t)))


_LOOKUP_CACHE: dict = {}


def lookups() -> dict:
    """Postcode -> LA, IMD 2025 and the newest year's weighting per practice (read once)."""
    if _LOOKUP_CACHE:
        return _LOOKUP_CACHE
    L = {"la": pd.Series(dtype=str), "postcode": pd.Series(dtype=str), "imd": pd.Series(dtype=float),
         "weighting": pd.Series(dtype=float), "weighting_source": ""}
    if (LOOKUPS / "epraccur.csv").exists() and (LOOKUPS / "practice_postcode_la.csv").exists():
        ep = pd.read_csv(LOOKUPS / "epraccur.csv", dtype=str).drop_duplicates("ORG_CODE").set_index("ORG_CODE")
        la = pd.read_csv(LOOKUPS / "practice_postcode_la.csv", dtype=str).drop_duplicates("POSTCODE").set_index("POSTCODE")
        L["postcode"] = ep["POSTCODE"].str.strip().str.upper()
        L["la"] = L["postcode"].map(la["LA_NAME"])
    if (LOOKUPS / "practice_imd2025.csv").exists():
        imd = pd.read_csv(LOOKUPS / "practice_imd2025.csv", dtype={"PRAC_CODE": str}).drop_duplicates("PRAC_CODE")
        L["imd"] = imd.set_index("PRAC_CODE")["IMD2025_SCORE"]
    pay = sorted(LOOKUPS.glob("payments_*_practice.csv"))
    if pay:
        d = pd.read_csv(pay[-1], encoding="latin1", low_memory=False)
        d.columns = [c.strip() for c in d.columns]
        d = d.drop_duplicates("Practice Code").set_index("Practice Code")
        reg = pd.to_numeric(d["Average Number of Registered Patients"], errors="coerce")
        wtd = pd.to_numeric(d["Average Number of Weighted Patients"], errors="coerce")
        L["weighting"] = (wtd / reg).where(reg > 0)
        L["weighting_source"] = pay[-1].name
    _LOOKUP_CACHE.update(L)
    return _LOOKUP_CACHE


def add_lookups(t: pd.DataFrame) -> pd.DataFrame:
    L = lookups()
    t["POSTCODE"] = L["postcode"].reindex(t.index)
    t["LA_NAME"] = L["la"].reindex(t.index)
    t["IMD2025_SCORE"] = L["imd"].reindex(t.index)
    t["WEIGHTING"] = L["weighting"].reindex(t.index)
    t["WEIGHTED_PATIENTS"] = t["TOTAL_PATIENTS"] * t["WEIGHTING"]
    return t


def add_ratios(t: pd.DataFrame) -> pd.DataFrame:
    for name, (stem, _) in C.RATIOS.items():
        t[name] = t[f"FTE_{stem}"] / t["TOTAL_PATIENTS"] * 10_000
        t[name + "_wtd"] = t[f"FTE_{stem}"] / t["WEIGHTED_PATIENTS"] * 10_000
    hg = t[f"FTE_{C.HEADLINE_GP}"]
    t[C.PATIENTS_PER_GP] = (t["TOTAL_PATIENTS"] / hg).where(hg > 0)
    t[C.PATIENTS_PER_GP + "_wtd"] = (t["WEIGHTED_PATIENTS"] / hg).where(hg > 0)
    return t


# SECTION 3: Sense-check flags
# Figures very unlikely to be real staffing (see config SECTION 7). The flag says why.

FLAG_RATIOS = ["gp_all_fte_per_10k", "nurse_fte_per_10k", "dpc_fte_per_10k", "admin_fte_per_10k"]


def add_flags(t: pd.DataFrame) -> pd.DataFrame:
    ok = t["TOTAL_PATIENTS"].ge(C.MIN_LIST)
    reasons = pd.Series("", index=t.index)

    def flag(mask, text):
        nonlocal reasons
        reasons = reasons.where(~(mask & ok), reasons + np.where(reasons.eq(""), "", "; ") + text)

    flag(t["gp_all_fte_per_10k"] < C.FLAG_MIN_GP_ALL_PER_10K, f"GP FTE under {C.FLAG_MIN_GP_ALL_PER_10K:g} per 10,000")
    flag(t["admin_fte_per_10k"] < C.FLAG_MIN_ADMIN_PER_10K, f"admin FTE under {C.FLAG_MIN_ADMIN_PER_10K:g} per 10,000")
    for r in FLAG_RATIOS:
        med = t.loc[ok, r].median()
        label = r.split("_")[0].replace("gp", "GP").replace("dpc", "DPC")
        flag(t[r] > C.FLAG_MAX_TIMES_MEDIAN * med, f"{label} over {C.FLAG_MAX_TIMES_MEDIAN:g}x the England median")
    t["FLAG"] = reasons
    return t


# SECTION 4: Comparator groups

def groups(t: pd.DataFrame) -> dict[str, pd.Series]:
    """The comparator groups: the local authority (if there is one), the ICB and England."""
    g = {}
    if C.LOCAL_LA and t["LA_NAME"].notna().any():
        g[C.LABELS["local"]] = t["LA_NAME"].eq(C.LOCAL_LA)
    g[C.LABELS["icb"]] = t["ICB_CODE"].eq(C.HOME_ICB)
    g["England"] = pd.Series(True, index=t.index)
    return g

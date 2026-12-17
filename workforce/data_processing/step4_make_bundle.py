"""
Step 4: make the "dashboard ready" data bundle for the workforce benchmarking dashboard
Author: Rob Porteous
Date: 26/11/2026
inputs: --practices <codes> --la <local authority> --group-name <name>   (see subjects.py)
reads:  data/workforce/processed/*   (from step3_load.py)
        data/workforce/lookups/*     (from step2_get_lookups.py)
output: data/workforce/cleaned/workforce_bundle.json
        with --web instead: data/workforce/web/ (national.json, groups/*.json, practice/<code>.json)

Description:
Everything the dashboard needs, so that the page itself can work out every ratio, median,
quartile and rank for whichever practice, comparator, month and data-quality option is
chosen:
1. Every practice in England, month by month: registered patients, FTE for each GP
   definition and staff group, the four quality levels, and any sense-check flag.
   Each practice's local authority / ICB membership and IMD 2025.
2. Role mix: FTE by role category for the practices being benchmarked, and added up over
   each comparator group (with and without estimated and flagged practices). The practices
   being benchmarked are left out of the groups' totals.
3. Each of those practices' FTE and headcount for every role, month by month.
4. The wording for the practices and the comparator groups (meta.labels; see subjects.py).
The dashboard leaves out the PCN view, target ranges, peer groups and weighted patients
(Rob, 26/11/2026). The rules (minimum list size, quality levels, flags) come from config.py
and practice_table.py.
With --web, writes the website's data instead (see common/web_data.py and write_web below):
every practice's figures (for the comparisons), and the role mix and role files for the
practices in settings.SITE_ICB, the only ones the site lets you pick, and their comparator groups.

Next: ../dashboards/benchmarking/build_dashboard.py
"""

# SECTION 1: Set-up

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

import config as C
import practice_table as PT
import subjects
from step3_load import load_processed, role_lookup

SCRIPT_DIR = Path(__file__).resolve().parent
WORKFORCE_DIR = SCRIPT_DIR.parent
DATA_DIR = WORKFORCE_DIR.parent / "data" / "workforce"   # all data lives in <project>/data/<topic>/
OUT = DATA_DIR / "cleaned" / "workforce_bundle.json"
RAW_PRACTICE = DATA_DIR / "raw" / "practice"   # published.json: publication dates (step 1)

sys.path.insert(0, str(WORKFORCE_DIR.parent))   # so the shared helpers in common/ can be imported
from common.dashboard import data_dates
from common.practices import nice_name, short_icb
from common import settings
from common.web_data import WebWriter, file_key, site_practices

# The FTE series the page needs, in this order (keys used by the page)
# (all GPs = qualified + trainees + locums, so the page rebuilds the other GP definitions from
# the trainee and locum FTE, which are mostly 0 and so keep the file small)
FTE_KEYS = {"gpq": "FTE_GP_EXTGL", "trn": "FTE_TRAINEES", "loc": "FTE_LOCUMS",
            "nurse": "FTE_NURSES", "dpc": "FTE_DPC", "admin": "FTE_ADMIN"}
QCODE = {"provided": 0, "partly estimated": 1, "estimated": 2, "missing": 3, "unknown": 3}
QGROUPS = ["GP", "Nurse", "DPC", "Admin"]
CATS = {g: list(dict.fromkeys(cat for _, cat in roles.values()))
        for g, roles in [("GP", C.GP_ROLES), ("Nurse", C.NURSE_ROLES), ("DPC", C.DPC_CATEGORIES), ("Admin", C.ADMIN_ROLES)]}
MIX_KEYS = [f"{g}: {c}" for g, cs in CATS.items() for c in cs]


def r3(v):
    """Round for the bundle (FTE to 3 decimal places); None for blanks."""
    return None if v is None or pd.isna(v) else round(float(v), 3)


def ints(v):
    return None if v is None or pd.isna(v) else int(v)


# SECTION 2: Practice grids

def practice_part(prac, staff, months):
    tables = {m: PT.practice_table(prac, staff, m) for m in months}
    codes = sorted(set().union(*[t.index for t in tables.values()]))
    idx = {c: i for i, c in enumerate(codes)}
    # Attributes from each practice's latest month
    last = pd.concat([t.assign(MONTH=m) for m, t in tables.items()]).reset_index().sort_values("MONTH").groupby("PRAC_CODE").last()
    practices = []
    for c in codes:
        r = last.loc[c]
        practices.append([c, nice_name(r["PRAC_NAME"]), int(r["ICB_CODE"] == C.HOME_ICB),
                          int(r["LA_NAME"] == C.LOCAL_LA), r3(r["IMD2025_SCORE"]),
                          short_icb(r["ICB_NAME"])])
    grids = {"pts": [], "q": [], "flag": [], **{k: [] for k in FTE_KEYS}}
    for m in months:
        t = tables[m].reindex(codes)
        t["FTE_TRAINEES"] = (t["FTE_GP_EXL"] - t["FTE_GP_EXTGL"]).round(4)
        t["FTE_LOCUMS"] = (t["FTE_GP_EXTG"] - t["FTE_GP_EXTGL"]).round(4)
        grids["pts"].append([ints(v) for v in t["TOTAL_PATIENTS"]])
        for k, col in FTE_KEYS.items():
            # FTE to 5 decimal places, so the page's figures match the published ones even at
            # rounding boundaries (3 places left 0.2% of displayed figures 1 out in the last digit)
            grids[k].append([None if pd.isna(v) else round(float(v), 5) for v in t[col]])
        # quality: one character per staff group (GP, Nurse, DPC, Admin) per practice; "3333" if absent
        qs = t[[PT.QUALITY_COL[g] for g in QGROUPS]].fillna("missing")
        grids["q"].append("".join("".join(str(QCODE.get(v, 3)) for v in row) for row in qs.to_numpy()))
        f = t["FLAG"].fillna("")
        grids["flag"].append({str(idx[c]): v for c, v in f.items() if v})
    subject_list = [{"code": c, "name": n, "i": idx[c]}
                    for c, n in C.PRACTICES.items()]
    return tables, codes, idx, practices, grids, subject_list


# SECTION 3: Role mix and role detail

def mix_part(tables, staff, months):
    s = staff[(staff["MEASURE"] == "FTE") & staff["LEVEL"].eq("role")]
    s = s.assign(MIX=s["STAFF_GROUP"] + ": " + s["CATEGORY"])
    out = {"keys": MIX_KEYS, "subjects": {}, "groups": {}}
    brisdoc = list(C.PRACTICES)
    for m in months:
        t = tables[m]
        by = s[s["MONTH"] == m].pivot_table(index="PRAC_CODE", columns="MIX", values="VALUE", aggfunc="sum")
        by = by.reindex(index=t.index, columns=MIX_KEYS).fillna(0)
        for c in brisdoc:
            out["subjects"].setdefault(c, []).append([r3(v) for v in by.loc[c]] if c in by.index else None)
        base = t["TOTAL_PATIENTS"].ge(C.MIN_LIST) & ~t.index.isin(brisdoc)
        gmasks = {g: v for g, v in PT.groups(t).items()}
        for g, gm in gmasks.items():
            for strict in (0, 1):
                row = []
                for sg in QGROUPS:   # each staff group's categories use that group's quality rule
                    q = t[PT.QUALITY_COL[sg]]
                    ok = base & gm & q.ne("missing")
                    if strict:
                        ok &= q.isin(C.QUALITY_STRICT) & t["FLAG"].eq("")
                    sub = by.loc[ok, [k for k in MIX_KEYS if k.startswith(sg + ":")]].sum()
                    row += [r3(v) for v in sub] + [ints(t.loc[ok, "TOTAL_PATIENTS"].sum())]
                out["groups"].setdefault(f"{g}|{strict}", []).append(row)
    out["layout"] = {sg: len(CATS[sg]) for sg in QGROUPS}   # each group's categories, then patients
    return out


def roles_part(staff, months):
    """Each practice being benchmarked: [FTE, HC] per role stem per month (roles, definitions and totals)."""
    s = staff[staff["PRAC_CODE"].isin(list(C.PRACTICES))]
    stems = list(dict.fromkeys(["GP", *C.GP_DEFINITIONS, *C.GP_ROLES, "NURSES", *C.NURSE_ROLES, "DPC",
                                *C.DPC_CATEGORIES, "ADMIN", *C.ADMIN_ROLES]))
    meta = [[st, *role_lookup(st)] for st in stems]           # stem, group, name, category, level
    data = {}
    for c in C.PRACTICES:
        d = s[s["PRAC_CODE"] == c].pivot_table(index="ROLE_STEM", columns=["MONTH", "MEASURE"], values="VALUE", aggfunc="sum")
        data[c] = [[[r3(d.at[st, (m, "FTE")]) if st in d.index and (m, "FTE") in d.columns and pd.notna(d.at[st, (m, "FTE")]) else 0,
                     r3(d.at[st, (m, "HC")]) if st in d.index and (m, "HC") in d.columns and pd.notna(d.at[st, (m, "HC")]) else 0]
                    for st in stems] for m in months]
    return {"meta": meta, "data": data}


# SECTION 4: The website's data

def web_group_mix(tables, by_month, months, wanted: dict[str, set]):
    """Role mix added up over the comparator groups the site can offer (wanted: {"icb": ICB
    codes, "la": local authority names}, and always England), with (1) and without (0)
    estimated and flagged practices. Rows are
    laid out as in mix_part(). Unlike mix_part(), no practice is left out: the page takes the
    picked practices' own figures (from their practice files) back off when they're in the
    group and pass the same rules (list size, quality and flag, all in national.json)."""
    out = {}   # (kind, key) -> {"0": [row per month], "1": [...]}
    for m in months:
        t, by = tables[m], by_month[m]
        keys = {"icb": t["ICB_CODE"], "la": t["LA_NAME"], "england": pd.Series("England", index=t.index)}
        for strict in (0, 1):
            parts = {kind: [] for kind in keys}
            for sg in QGROUPS:
                q = t[PT.QUALITY_COL[sg]]
                ok = t["TOTAL_PATIENTS"].ge(C.MIN_LIST) & q.ne("missing")
                if strict:
                    ok &= q.isin(C.QUALITY_STRICT) & t["FLAG"].eq("")
                cols = [k for k in MIX_KEYS if k.startswith(sg + ":")]
                vals = by.loc[ok, cols].assign(PTS=t.loc[ok, "TOTAL_PATIENTS"])
                for kind, key in keys.items():
                    parts[kind].append(vals.groupby(key[ok]).sum())
            for kind, key in keys.items():
                for g in key.dropna().unique():
                    if kind != "england" and g not in wanted[kind]:
                        continue
                    row = []
                    for sums in parts[kind]:
                        r = sums.loc[g] if g in sums.index else pd.Series(0.0, index=sums.columns)
                        row += [r3(v) for v in r.iloc[:-1]] + [ints(r.iloc[-1])]
                    out.setdefault((kind, g), {"0": [None] * len(months), "1": [None] * len(months)})[str(strict)][months.index(m)] = row
    return out


def write_web(prac, staff, months):
    """The website's data (see common/web_data.py):
    national.json        meta (months, rules, mix keys and layout, the role list); practices as
                         [code, name, ICB code, local authority code, IMD 2025] from each one's
                         latest month; icbs {code: [short name, full name]}; las {code: [name,
                         short name, area wording]}; the grids (as in the bundle)
                         national.json also lists the practices that can be picked in site
                         (their numbers), and las only has those practices' local authorities
    groups/<kind>_<key>.json   role mix added up over one comparator group (england,
                         icb_<SITE_ICB>, la_<code> for the picked practices' local authorities):
                         {"0": rows, "1": rows}, one row per month (None if the group has no
                         practices that month); see web_group_mix()
    practice/<code>.json for each practice that can be picked: its ICB code per month (for taking it back off its group's
                         role mix), role mix per month (None if absent that month), and FTE and
                         headcount per role per month (as roles.data in the bundle)"""
    C.PRACTICES, C.HOME_ICB, C.LOCAL_LA = {}, None, None   # nobody is singled out
    tables, codes, idx, _, grids, _ = practice_part(prac, staff, months)
    last = (pd.concat([t.assign(MONTH=m) for m, t in tables.items()]).reset_index()
            .sort_values("MONTH").groupby("PRAC_CODE").last())
    la_codes = {}
    if subjects.POSTCODE_LA.exists():
        la = pd.read_csv(subjects.POSTCODE_LA, dtype=str, usecols=["LA_CODE", "LA_NAME"]).dropna().drop_duplicates()
        la_codes = la.groupby("LA_NAME")["LA_CODE"].first().to_dict()
    la_code = lambda name: la_codes.get(name, file_key(name)) if isinstance(name, str) else None
    # The practices the site lets you pick, and their local authorities
    site = site_practices(codes, last["ICB_CODE"].to_dict())
    site_codes = [codes[i] for i in site]
    site_las = set(last.loc[site_codes, "LA_NAME"].dropna())

    # Role mix per practice per month, and every comparator group's totals
    s = staff[(staff["MEASURE"] == "FTE") & staff["LEVEL"].eq("role")]
    s = s.assign(MIX=s["STAFF_GROUP"] + ": " + s["CATEGORY"])
    by_month = {m: s[s["MONTH"] == m].pivot_table(index="PRAC_CODE", columns="MIX", values="VALUE", aggfunc="sum")
                   .reindex(index=tables[m].index, columns=MIX_KEYS).fillna(0) for m in months}
    groups = web_group_mix(tables, by_month, months, {"icb": {settings.SITE_ICB}, "la": site_las})

    # Every role for the practices that can be picked (as roles_part())
    stems = list(dict.fromkeys(["GP", *C.GP_DEFINITIONS, *C.GP_ROLES, "NURSES", *C.NURSE_ROLES, "DPC",
                                *C.DPC_CATEGORIES, "ADMIN", *C.ADMIN_ROLES]))
    roles = (staff[staff["ROLE_STEM"].isin(stems) & staff["PRAC_CODE"].isin(site_codes)]
             .pivot_table(index=["PRAC_CODE", "ROLE_STEM"], columns=["MONTH", "MEASURE"], values="VALUE", aggfunc="sum")
             .reindex(columns=pd.MultiIndex.from_product([months, ["FTE", "HC"]])))

    w = WebWriter("workforce")
    used_icbs = last["ICB_CODE"].dropna().unique()
    w.write("national.json", {
        "meta": {"months": months, "minList": C.MIN_LIST,
                 "flagRules": [f"GP FTE (any kind) under {C.FLAG_MIN_GP_ALL_PER_10K:g} per 10,000 patients",
                               f"admin FTE under {C.FLAG_MIN_ADMIN_PER_10K:g} per 10,000 patients",
                               f"GP, nurse, DPC or admin over {C.FLAG_MAX_TIMES_MEDIAN:g} times that month's England median"],
                 "built": pd.Timestamp.now().strftime("%d %b %Y"),
                 "mixKeys": MIX_KEYS, "mixLayout": {sg: len(CATS[sg]) for sg in QGROUPS},
                 "roles": [[st, *role_lookup(st)] for st in stems],   # stem, group, name, category, level
                 # names for practices added together (config.GROUP_NAMES), e.g. [["L81015", "Y02578"], "BrisDoc"]
                 "groupNames": [[sorted(cs), name] for cs, name in C.GROUP_NAMES.items()],
                 "dates": data_dates(RAW_PRACTICE, months[-1][:7])},
        "practices": [[c, nice_name(last.at[c, "PRAC_NAME"]), last.at[c, "ICB_CODE"], la_code(last.at[c, "LA_NAME"]),
                       r3(last.at[c, "IMD2025_SCORE"])] for c in codes],
        # one name per ICB, as spelt in its newest month (the spelling has changed over time)
        "icbs": {k: [C.ICB_SHORT_NAMES.get(k, short_icb(n)), n] for k, n in
                 last.sort_values("MONTH").groupby("ICB_CODE")["ICB_NAME"].last().items() if k in used_icbs},
        "las": {la_code(n): [n, subjects.area_short_name(n), C.AREA_DESCRIPTIONS.get(n, f"the {n} local authority area")]
                for n in sorted(site_las)},
        "site": site,
        "grids": grids,
    })
    for (kind, key), rows in groups.items():
        w.write(f"groups/{kind if kind == 'england' else kind + '_' + file_key(key if kind == 'icb' else la_code(key))}.json", rows)

    mix_rows = {m: dict(zip(by_month[m].index, by_month[m].to_numpy().tolist())) for m in months}
    icb_rows = {m: tables[m]["ICB_CODE"].to_dict() for m in months}
    role_codes = set(roles.index.get_level_values(0))
    for c in site_codes:
        if c in role_codes:
            d = roles.loc[c].reindex(stems).to_numpy()
            role_data = [[[0 if pd.isna(d[r, 2 * k]) else r3(d[r, 2 * k]), 0 if pd.isna(d[r, 2 * k + 1]) else r3(d[r, 2 * k + 1])]
                          for r in range(len(stems))] for k in range(len(months))]
        else:
            role_data = [[[0, 0] for _ in stems] for _ in months]
        w.write(f"practice/{file_key(c)}.json", {
            "icb": [icb_rows[m].get(c) for m in months],
            "mix": [[r3(v) for v in mix_rows[m][c]] if c in mix_rows[m] else None for m in months],
            "roles": role_data,
        })
    print(f"Web data: {len(codes):,} practices, {len(site)} to pick from in {settings.SITE_ICB}, "
          f"{len(groups)} comparator groups; {months[0][:7]} to {months[-1][:7]}")
    w.finish()


# SECTION 5: Running it

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    subjects.add_arguments(p)
    p.add_argument("--web", action="store_true", help="write the website's data files (data/workforce/web/) "
                   "instead of the bundle (--practices, --la and --group-name are then ignored)")
    a = p.parse_args()
    prac, staff, _ = load_processed()
    months = sorted(prac["MONTH"].unique())
    if a.web:
        print(f"Building the web data for {len(months)} months ({months[0][:7]} to {months[-1][:7]})")
        return write_web(prac, staff, months)
    subjects.choose_from(a)
    print(f"Building the bundle for {len(months)} months ({months[0][:7]} to {months[-1][:7]})")
    tables, codes, idx, practices, grids, subject_list = practice_part(prac, staff, months)
    bundle = {
        "meta": {"months": months, "minList": C.MIN_LIST, "homeIcb": C.HOME_ICB,
                 "flagRules": [f"GP FTE (any kind) under {C.FLAG_MIN_GP_ALL_PER_10K:g} per 10,000 patients",
                               f"admin FTE under {C.FLAG_MIN_ADMIN_PER_10K:g} per 10,000 patients",
                               f"GP, nurse, DPC or admin over {C.FLAG_MAX_TIMES_MEDIAN:g} times that month's England median"],
                 "built": pd.Timestamp.now().strftime("%d %b %Y"), "labels": C.LABELS,
                 # when the newest month was published by NHS England, and when this bundle was made
                 "dates": data_dates(RAW_PRACTICE, months[-1][:7])},
        "practices": practices,          # [code, name, in the ICB, in the local authority, IMD 2025, ICB]
        "subjects": subject_list,
        "grids": grids,
        "mix": mix_part(tables, staff, months),
        "roles": roles_part(staff, months),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    print(f"Saved the bundle to {OUT} ({OUT.stat().st_size / 1e6:.1f} MB)")
    print("Next: run workforce/dashboards/benchmarking/build_dashboard.py")


if __name__ == "__main__":
    main()

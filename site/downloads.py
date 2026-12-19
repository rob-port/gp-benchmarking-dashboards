"""
The website's data downloads: for each topic, a zip of one CSV file and a README, for the Data page
Author: Rob Porteous
reads:  data/<topic>/web/national.json   (the same files the dashboards load)
output: site_out/downloads/<topic>.zip    (written by site/build.py)

Description:
The figures are the ones the dashboards show, taken from the same data files, so a download
always matches the site. One row per practice and month (QOF: per practice, year and measure).
1. Patients, appointments, workforce, telephony and patient feedback: every practice in England.
2. QOF: the practices in settings.SITE_ICB (the site doesn't keep every practice's QOF figures),
   with England's median and quartiles for each measure, to compare with.
A figure is blank where the dashboards leave it out (e.g. lists under 1,000 patients); each
README says when. Percentages are 0 to 100. The CSVs start with a byte-order mark, so Excel
reads the names correctly.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import datetime
from pathlib import Path

PCT = 4      # decimal places for percentages (e.g. 8.7623)
OTHER = 3    # and for everything else that isn't a count


def r(v, places=OTHER):
    return "" if v is None else round(v, places)


def pct(v):
    return "" if v is None else round(v * 100, PCT)


def icb_names(n: dict) -> dict:
    """{ICB code: name}, e.g. 'Bristol, North Somerset and South Gloucestershire'. The workforce
    file keeps [short name, 'NHS ... ICB'], so that's cut back to the same form."""
    return {k: (re.sub(r"^NHS | ICB$", "", v[1]) if isinstance(v, list) else v) for k, v in n["icbs"].items()}


def month(m: str) -> str:
    return m[:7]   # '2026-10-01' -> '2026-10'


# SECTION 1: One table per topic: (column headings, rows)

def patients(n: dict):
    icbs, rows = icb_names(n), []
    for m, mon in enumerate(n["months"]):
        for i, (code, name, icb) in enumerate(n["practices"]):
            L = n["list"][m][i]
            if L is None:
                continue
            u15, o65, age = n["under15"][m][i], n["over65"][m][i], n["ageSum"][m][i]
            ok = L >= n["rules"]["minList"]
            rows.append([code, name, icb or "", icbs.get(icb, ""), month(mon), L, "" if u15 is None else u15,
                         "" if o65 is None else o65, pct(u15 / L) if ok and u15 is not None else "",
                         pct(o65 / L) if ok and o65 is not None else "", r(age / L, 2) if ok and age is not None else ""])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Month", "List size", "Patients aged under 15",
             "Patients aged 65 and over", "Aged under 15 (%)", "Aged 65 and over (%)", "Average age (estimated)"], rows)


def appointments(n: dict):
    icbs, rows = icb_names(n), []
    for m, mon in enumerate(n["months"]):
        for i, (code, name, icb) in enumerate(n["practices"]):
            v = [n[k][m][i] for k in ("total", "rate", "dna", "same", "f2f")]
            if all(x is None for x in v):
                continue
            rows.append([code, name, icb or "", icbs.get(icb, ""), month(mon), "" if v[0] is None else v[0],
                         r(v[1], 2), pct(v[2]), pct(v[3]), pct(v[4])])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Month", "Appointments", "Appointments per 1,000 patients",
             "Did not attend (%)", "Booked same day (%)", "Face-to-face (%)"], rows)


def telephony(n: dict):
    icbs, rows = icb_names(n), []
    keys = ("calls", "rate", "answered", "quick", "missed", "ivr", "callback")
    for m, mon in enumerate(n["months"]):
        for i, (code, name, icb) in enumerate(n["practices"]):
            v = [n[k][m][i] for k in keys]
            if all(x is None for x in v):
                continue
            rows.append([code, name, icb or "", icbs.get(icb, ""), month(mon), "" if v[0] is None else v[0],
                         r(v[1], 2), *[pct(x) for x in v[2:]]])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Month", "Inbound calls", "Calls per 1,000 patients",
             "Answered (%)", "Answered within 2 minutes (% of answered)", "Missed (%)", "Ended in the phone menu (%)",
             "Callback requested (%)"], rows)


FFT_STATUS = {"s": "Figures", "*": "Fewer than 5 responses", "n": "No data"}


def feedback(n: dict):
    """One month's figures, as the dashboard shows them with 1 month chosen (rules: feedback measures.py)."""
    icbs, R, rows = icb_names(n), n["rules"], []
    for m, mon in enumerate(n["months"]):
        st = n["status"][m]
        for i, (code, name, icb) in enumerate(n["practices"]):
            if st[i] == "-":
                continue
            g = {k: n[k][m][i] for k in ("resp", "n", "vgood", "pos", "neg", "modes", "digital", "list")}
            share = lambda k: pct(g[k] / g["n"]) if g["n"] is not None and g["n"] >= R["minResponses"] else ""
            rate = (r(g["resp"] / g["list"] * 1000) if g["resp"] is not None and g["list"] is not None
                    and g["list"] >= R["minList"] else "")
            digital = pct(g["digital"] / g["modes"]) if g["modes"] is not None and g["modes"] >= R["minResponses"] else ""
            rows.append([code, name, icb or "", icbs.get(icb, ""), month(mon), FFT_STATUS[st[i]],
                         "" if g["list"] is None else g["list"], "" if g["resp"] is None else g["resp"], rate,
                         share("pos"), share("neg"), share("vgood"), digital])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Month", "Status", "Registered patients", "Responses",
             "Responses per 1,000 patients", "Positive (%)", "Negative (%)", "Very good (%)", "By text or online (%)"], rows)


QUALITY = ["Provided", "Partly estimated", "Fully estimated", "No data"]


def workforce(n: dict):
    """FTE as published, and the dashboards' ratios (per 10,000 registered patients, as in the
    workforce template's MEAS), worked out for practices with at least the minimum list."""
    icbs, G, rows = icb_names(n), n["grids"], []
    minimum = n["meta"]["minList"]
    per10k = lambda f, p: r(f / p * 10000) if f is not None and p else ""
    for m, mon in enumerate(n["meta"]["months"]):
        flags = G["flag"][m]
        for i, (code, name, icb, la, imd) in enumerate(n["practices"]):
            pts = G["pts"][m][i]
            fte = {k: G[k][m][i] for k in ("gpq", "trn", "loc", "nurse", "dpc", "admin")}
            if pts is None and all(v is None for v in fte.values()):
                continue
            ok = pts is not None and pts >= minimum
            gq = fte["gpq"]
            gp_all = None if gq is None else gq + (fte["trn"] or 0) + (fte["loc"] or 0)
            clin = None if gp_all is None or fte["nurse"] is None or fte["dpc"] is None else gp_all + fte["nurse"] + fte["dpc"]
            q = G["q"][m][i * 4:i * 4 + 4]
            ratios = ([per10k(gq, pts), r(pts / gq) if gq else "", per10k(fte["nurse"], pts), per10k(fte["dpc"], pts),
                       per10k(clin, pts), per10k(fte["admin"], pts)] if ok else [""] * 6)
            rows.append([code, name, icb or "", icbs.get(icb, ""), la or "", "" if imd is None else imd, month(mon),
                         "" if pts is None else pts, *[r(fte[k], 2) for k in ("gpq", "trn", "loc", "nurse", "dpc", "admin")],
                         *ratios, *[QUALITY[int(c)] for c in q], flags.get(str(i), "")])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Local authority code", "IMD 2025 score", "Month",
             "Registered patients", "GP FTE (qualified, excl. trainees and locums)", "GP trainee FTE", "GP locum FTE",
             "Nurse FTE", "Direct patient care FTE", "Admin and non-clinical FTE",
             "Qualified GP FTE per 10,000 patients", "Patients per qualified GP FTE", "Nurse FTE per 10,000 patients",
             "Direct patient care FTE per 10,000 patients", "Clinical FTE per 10,000 patients (all GPs, nurse, DPC)",
             "Admin FTE per 10,000 patients", "GP data", "Nurse data", "Direct patient care data", "Admin data",
             "Sense-check flag"], rows)


def qof(n: dict):
    icbs, rows = icb_names(n), []
    areas, inds = n["areas"], n["indicators"]
    kinds = {"points": "QOF points", "prev": "Prevalence", "ach": "Achievement", "pca": "PCAs"}
    def order(k):   # all of QOF, then each area: points, prevalence, then its indicators
        kind, _, code = k.partition(":")
        area = code if kind in ("points", "prev") else inds[code]["area"]
        return (bool(code), area, ["points", "prev", "ach", "pca"].index(kind), code)
    for y, year in enumerate(n["years"]):
        for k in sorted(n["measures"], key=order):
            M = n["measures"][k]
            kind, _, code = k.partition(":")
            area = code if kind in ("points", "prev") else inds[code]["area"]
            e = M["eng"][y]
            eng = [pct(e["q"][50]), pct(e["q"][25]), pct(e["q"][75]), e["n"]] if e else ["", "", "", ""]
            for i, (pc, name, icb) in enumerate(n["practices"]):
                c = M["n"][y][i]
                if not c:
                    continue
                ind = code if kind in ("ach", "pca") else ""
                rows.append([pc, name, icb, icbs.get(icb, ""), year, kinds[kind], area, areas.get(area, [""])[0] if area else "All of QOF",
                             ind, inds[ind]["desc"] if ind else "", c[0], c[1], pct(c[0] / c[1]), *eng])
    return (["Practice code", "Practice name", "ICB code", "ICB", "Year", "Measure", "Area code", "Area", "Indicator code",
             "Indicator", "Numerator", "Denominator", "Value (%)", "England median (%)", "England lower quartile (%)",
             "England upper quartile (%)", "Practices in England"], rows)


# SECTION 2: What each download says about itself (the README, and the Data page)

TABLES = {"patients": patients, "appointments": appointments, "workforce": workforce, "qof": qof, "telephony": telephony,
          "feedback": feedback}

ABOUT = {
    "patients": ("Patients registered at each practice in England, month by month, with the patients aged under 15 "
                 "and 65 and over.",
                 ["The shares and the average age are blank for practices with fewer than 1,000 registered patients "
                  "that month, as on the dashboard.",
                  "Average age (estimated): from the five-year age bands, each counted at its middle age."]),
    "appointments": ("Appointments at each practice in England, month by month: the number of appointments, appointments "
                     "per 1,000 registered patients, and the shares that were not attended, booked the same day and face "
                     "to face.",
                     ["A figure is blank where the dashboard leaves the practice out that month, as follows. Practice-months "
                      "with fewer than 100 appointments aren't included at all. Appointments per 1,000 patients is blank "
                      "for practices with fewer than 1,000 registered patients, or when it's outside 50 to 2,000. A share "
                      "is blank when more than 20% of the practice's appointments that month have an unknown value for it "
                      "(e.g. an unknown status, for the did-not-attend share).",
                      "The shares are of all the practice's appointments that month, including any with an unknown value.",
                      "Registered patients: that month's list size, or the nearest month's within two months."]),
    "workforce": ("General practice staff (full-time equivalent, FTE) at each practice in England, month by month, and "
                  "the dashboard's staff-per-patient ratios.",
                  ["The ratios are blank for practices with fewer than 1,000 registered patients.",
                   "GP data, Nurse data, Direct patient care data and Admin data say whether NHS England's figure for that "
                   "staff group was provided by the practice, partly or fully estimated, or missing. The dashboard leaves "
                   "estimated and flagged figures out of its comparisons unless you choose otherwise.",
                   "Sense-check flag: a figure the dashboard flags as unlikely (e.g. GP FTE under 1 per 10,000 patients).",
                   "Local authority: where the practice's postcode is (ONS Postcode Directory, via postcodes.io). "
                   "IMD 2025 score: the practice's deprivation score (OHID Fingertips)."]),
    "telephony": ("Calls into each practice in England on a cloud based phone system, month by month: inbound calls, "
                  "calls per 1,000 registered patients, and the shares answered, answered within 2 minutes, missed, ended "
                  "in the phone menu and with a callback requested.",
                  ["Only practices taking part in NHS England's collection are included, and practices on a phone account "
                   "shared with other practices aren't (their calls aren't published separately).",
                   "A practice-month is left out (all figures blank) with fewer than 250 inbound calls, or calls on fewer "
                   "than 15 weekdays. The shares are blank when the outcomes (menu, answered, missed, callback) are more "
                   "than 5% away from the inbound calls; calls per 1,000 patients for lists under 1,000 or outside 20 to "
                   "3,000.",
                   "Answered, missed, ended in the phone menu and callback requested are shares of inbound calls; answered "
                   "within 2 minutes is a share of answered calls (those that waited up to 120 seconds).",
                   "Phone systems are set up differently from practice to practice, so NHS England advises caution in "
                   "comparing practices. Missed calls include voicemails."]),
    "feedback": ("GP Friends and Family Test results for each practice in England, month by month: responses, responses "
                 "per 1,000 registered patients, and the shares of answers that were positive (very good or good), negative "
                 "(poor or very poor) and very good, and the share of responses collected by text message or online.",
                 ["Status: Figures; Fewer than 5 responses (NHS England publishes only the number of responses); or No "
                  "data (the practice sent none that month).",
                  "The shares are blank with fewer than 30 responses in the month (the dashboard can add 3 or 12 months "
                  "together instead), and responses per 1,000 patients for lists under 1,000.",
                  "By text or online is blank when the practice's collection methods don't add up to its responses (within "
                  "5%): some practices' are clearly wrong, e.g. all zero.",
                  "Registered patients: the list size in NHS England's FFT file.",
                  "Practices choose how and when to ask for feedback, and NHS England says the results aren't meant for "
                  "comparing providers: compare with care."]),
    "qof": ("Quality and Outcomes Framework results for each practice in {icb}, year by year: points achieved (all of QOF "
            "and each area), disease prevalence, and each indicator's achievement and personalised care adjustments "
            "(PCAs), with England's median and quartiles for comparison.",
            ["QOF points: points achieved over points available. Prevalence: patients on the register over the patients "
             "it counts. Achievement: patients who met the indicator over those it applies to (after PCAs). PCAs: "
             "patients taken out of the indicator over those it would otherwise apply to.",
             "Practices with fewer than 1,000 registered patients that year are left out, as on the dashboard.",
             "Only practices in {icb} are included; NHS England publishes every practice's results."]),
}


def readme(topic: str, title: str, n: dict, header: list[str], rows: int, credit: str, icb: str) -> str:
    about, notes = ABOUT[topic]
    periods = n.get("years") or n.get("months") or n["meta"]["months"]
    dates = n.get("dates") or n["meta"].get("dates") or {}
    lines = [title, "=" * len(title), "", about.format(icb=icb), "",
             f"Covers: {month(periods[0])} to {month(periods[-1])}",
             f"Rows: {rows:,} (one per practice and {'year and measure' if topic == 'qof' else 'month'})"]
    if dates.get("published"):
        lines.append(f"Newest data published by NHS England: {dates['published']}")
    lines += [f"File made: {datetime.now():%Y-%m-%d}", "", "Notes", "-----", *[f"- {x.format(icb=icb)}" for x in notes],
              "- Percentages are 0 to 100. " + ("QOF years run April to March." if topic == "qof" else "Months are YYYY-MM."),
              "", "Columns", "-------", *header, "", "Source and licence", "------------------", credit, ""]
    return "\n".join(lines)


def write_zip(topic: str, title: str, n: dict, out: Path, credit: str, icb: str) -> dict:
    """site_out/downloads/<topic>.zip: <topic>.csv and README.txt. Returns what the Data page shows."""
    header, rows = TABLES[topic](n)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    w.writerows(rows)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(f"{topic}.csv", "﻿" + buf.getvalue())
        z.writestr("README.txt", readme(topic, title, n, header, len(rows), credit, icb))
    return {"rows": len(rows), "bytes": out.stat().st_size, "about": ABOUT[topic][0].format(icb=icb)}

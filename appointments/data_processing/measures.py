"""
The appointments measures: the one place they're defined. step2_read_zips.py counts them,
step3_make_bundle.py works them out for every practice-month (and puts these definitions in
the bundle), and the benchmarking page uses the same definitions when the filters are on.

    total  appointments: all appointments in the month (any status, mode, wait)
    rate   appointments per 1,000 registered patients: all appointments (any status, mode,
           wait) / list size x 1,000
    dna    did not attend: appointments with APPT_STATUS "DNA" / all appointments
    same   booked on the same day: TIME_BETWEEN_BOOK_AND_APPT "Same Day" / all appointments
    f2f    face-to-face: APPT_MODE "Face-to-Face" / all appointments

A practice-month is left out of a measure's comparison when it breaks RULES.
"""

# The filter dimensions in the NHS file, with every value we know of, in the order the page
# shows them. A value not listed here is still counted (and shown at the end), with a note.
DIMS = {
    "APPT_MODE": ["Face-to-Face", "Telephone", "Video Conference/Online", "Home Visit", "Unknown"],
    "TIME_BETWEEN_BOOK_AND_APPT": ["Same Day", "1 Day", "2 to 7 Days", "8 to 14 Days", "15 to 21 Days",
                                   "22 to 28 Days", "More than 28 Days", "Unknown / Data Issue"],
    "APPT_STATUS": ["Attended", "DNA", "Unknown"],
    "HCP_TYPE": ["GP", "Other Practice staff", "Unknown"],
    "NATIONAL_CATEGORY": [                                   # the slot category
        "General Consultation Routine", "General Consultation Acute", "Clinical Triage", "Walk-in",
        "Planned Clinics", "Planned Clinical Procedure", "Unplanned Clinical Activity",
        "Structured Medication Review", "Home Visit", "Care Home Visit", "Patient contact during Care Home Round",
        "Care Home Needs Assessment & Personalised Care and Support Planning", "Social Prescribing Service",
        "Group Consultation and Group Education", "Service provided by organisation external to the practice",
        "Non-contractual chargeable work", "Care Related Encounter but does not fit into any other category",
        "Inconsistent Mapping", "Unmapped"],
}

# The share measures: which dimension, the value counted, and the values that count as
# "unknown" for the data-quality rule. Column names are those in all_practices_summary.csv.
SHARES = {
    "dna":  {"dim": "APPT_STATUS", "value": "DNA", "unknown": ["Unknown"], "count": "DNA", "unknownCount": "UNKNOWN_STATUS"},
    "same": {"dim": "TIME_BETWEEN_BOOK_AND_APPT", "value": "Same Day", "unknown": ["Unknown / Data Issue"],
             "count": "SAME_DAY", "unknownCount": "UNKNOWN_WAIT"},
    "f2f":  {"dim": "APPT_MODE", "value": "Face-to-Face", "unknown": ["Unknown"], "count": "F2F", "unknownCount": "UNKNOWN_MODE"},
}

# Practice-months that don't meet these are left out of the comparison groups
RULES = {
    "minList": 1_000,            # registered patients
    "minAppts": 100,             # appointments in the month
    "rateRange": (50, 2_000),    # appointments per 1,000 patients per month
    "maxUnknown": 0.20,          # share of appointments with an unknown status / wait / mode
}


def check_values(found: dict[str, set], where: str, skip: set[str] = frozenset()) -> None:
    """Stop if a value a measure counts is missing (NHS England has renamed it, and the measure
    would quietly become 0%); note values we haven't seen before. `skip`: dimensions the file
    doesn't have (e.g. APPT_STATUS before December 2022), so their measures aren't checked."""
    missing = [f"{m['dim']} '{v}'" for m in SHARES.values() for v in [m["value"], *m["unknown"]]
               if m["dim"] not in skip and v not in found.get(m["dim"], set())]
    if missing:
        raise SystemExit(f"{where}: no appointments with {', '.join(missing)}. NHS England may have renamed "
                         f"these values (seen: {', '.join(f'{d}: {sorted(found.get(d, []))}' for d in {m['dim'] for m in SHARES.values()})}). "
                         "Update appointments/data_processing/measures.py.")
    for dim, known in DIMS.items():
        new = sorted(v for v in found.get(dim, set()) if v not in known)
        if new:
            print(f"    note: {dim} has values not in measures.DIMS (counted, shown last on the page): {new}")

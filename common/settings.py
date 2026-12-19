"""
Settings every dashboard's update script uses unless it's told otherwise on the command line.
Change these here, not in the scripts, so scheduled runs need no options.
"""

# The practices the dashboards are about. The benchmark pages open on the first one and
# offer the others in their Practice drop-down (if they're in the same ICB).
PRACTICES = ["L81015", "Y02578"]   # Charlotte Keel Medical Practice, Broadmead Medical Centre

# How far back each topic's history goes. These are fixed months, not "the last N months",
# so the history grows by itself as new editions come out.
PATIENTS_SINCE = "2021-10"         # first "Patients Registered at a GP Practice" edition
APPOINTMENTS_SINCE = "2023-01"     # first month of appointments (per-practice files start Aug 2022, but before Dec 2022 have no DNAs)
WORKFORCE_MONTHS = 25              # workforce: this many monthly editions, counting back from the newest
QOF_SINCE = "2019-20"              # QOF: first financial year (when personalised care adjustments replaced exceptions)
TELEPHONY_SINCE = "2024-10"        # first month of cloud based telephony data (NHS England's historic files start here)
FEEDBACK_SINCE = "2025-01"         # first month of GP Friends and Family Test data (NHS England's FFT pages link from here)

# Local names. Anything not listed uses NHS England's and the ONS's own names.
GROUP_NAMES = {("L81015", "Y02578"): "BrisDoc"}    # workforce: the practices added together
ICB_SHORT_NAMES = {"QUY": "BNSSG"}                  # NHS Bristol, North Somerset and South Gloucestershire ICB
AREA_DESCRIPTIONS = {"Bristol, City of": "Bristol City Council's area"}   # workforce local comparator
NAME_SPELLINGS = {"Brisdoc": "BrisDoc"}             # spellings kept in practice and PCN names

# Stale data: an update fails (exit code 1) if the newest edition it can find is more than this
# many months before the current month. Normally the newest is 1 month back for patients and
# 2 for appointments and workforce, so these allow about a month's delay at NHS England.
MAX_LAG_MONTHS = {"patients": 2, "appointments": 3, "workforce": 3,
                  # telephony: each month comes out about 4 weeks after it ends, so normally 2 back
                  "telephony": 3,
                  # feedback (Friends and Family Test): each month comes out about 6 weeks after
                  # it ends, so normally 2 back
                  "feedback": 3,
                  # QOF is yearly: counted from the year's last month (March), and each year comes
                  # out in late summer, so normally 5 to 17 months back
                  "qof": 20}
# Revised files: the newest few editions' pages are checked on every run, and a file NHS England
# has replaced (e.g. ..._V2.zip) is downloaded again
RECHECK_EDITIONS = 2
# Workforce lookups (practice list, postcode to local authority, payments) are downloaded again
# when they're older than this
LOOKUP_MAX_AGE_DAYS = 31

# Scheduled runs: how long an update waits for another one that's using the data folder
# before giving up, and how many log files each dashboard keeps.
LOCK_WAIT_MINUTES = 180
LOGS_KEPT = 30

# The website (site/build.py). Its pages open on PRACTICES when no practices are picked.
# Only practices in SITE_ICB can be picked; the web data files keep the detail (the filters'
# breakdown, workforce's role files) for those practices only. Every practice in England is
# still in the comparisons, so the England medians and rankings are unchanged.
SITE_ICB = "QUY"                    # NHS Bristol, North Somerset and South Gloucestershire ICB
SITE_TITLE = "GP practice benchmarking"
# Counting visitors: the GoatCounter code (the "xyz" of xyz.goatcounter.com, from a free account
# at goatcounter.com), or None for no counting. GoatCounter sets no cookies and keeps nothing
# that identifies a visitor; the site also counts which practices are picked (codes only).
GOATCOUNTER = "gp-benchmarking"

"""
The telephony measures: the one place they're defined. step2_read_zips.py checks the NHS files
have what these count, step3_make_bundle.py works them out for every practice-month (and puts
these definitions in the bundle), and tests/test_telephony.py checks them against the raw files.

NHS England's metrics (in the files' Indicator column):
    CBT001  inbound calls
    CBT002  calls that ended in the automated menu (IVR), e.g. after a message
    CBT003  calls answered by practice staff (with how long the caller waited)
    CBT004  missed calls: the caller hung up while waiting, or left a voicemail (with the wait)
    CBT005  callbacks requested (a call back instead of waiting)
    CBT006  callbacks made
    CBT007  calls answered (with how long the call lasted)
For most practices CBT002 + CBT003 + CBT004 + CBT005 = CBT001.

The measures, for one practice and month:
    calls     inbound calls (CBT001)
    rate      inbound calls per 1,000 registered patients
    answered  answered by staff (CBT003) / inbound calls
    missed    missed (CBT004) / inbound calls
    ivr       ended in the automated menu (CBT002) / inbound calls
    callback  callback requested (CBT005) / inbound calls
    quick     answered within 2 minutes: answered calls that waited up to 120 seconds / answered
              calls (both from the Durations file's waits for CBT003), as in NHS England's
              headline "answered in under 2 minutes"

A practice-month is left out of a measure's comparison when it breaks RULES.
"""

INDICATORS = ["CBT001", "CBT002", "CBT003", "CBT004", "CBT005", "CBT006", "CBT007"]

# The Day and Time file's time bands, in order (any other band stops step 2)
BANDS = ["00:00-05:59", "06:00-07:59", "08:00-09:59", "10:00-11:59", "12:00-13:59", "14:00-15:59",
         "16:00-17:59", "18:00-18:29", "18:30-23:59"]

# The Durations file's buckets, in seconds: how long the caller waited (answered CBT003 and
# missed CBT004) and how long answered calls lasted (CBT007), in order
WAITS = ["0", "1_30", "31_60", "61_90", "91_120", "121_180", "181_240", "241_300", ">300"]
LENGTHS = ["0", "0_10", "11_30", "31_60", "61_90", "91_120", "121_180", "181_240", "241_300", ">300"]
BUCKETS = {"CBT003": WAITS, "CBT004": WAITS, "CBT007": LENGTHS}
QUICK = WAITS[:5]   # waited 2 minutes (120 seconds) or less

# The share measures: [counted indicator, of which indicator]
SHARES = {"answered": "CBT003", "missed": "CBT004", "ivr": "CBT002", "callback": "CBT005"}

# Practice-months that don't meet these are left out of the comparison groups
RULES = {
    "minCalls": 250,              # inbound calls in the month
    "minDays": 15,                # weekdays (Monday to Friday) with calls: leaves out practices that
                                  # joined part-way through the month or whose data has gaps
    "minList": 1_000,             # registered patients, for calls per 1,000
    "rateRange": (20, 3_000),     # inbound calls per 1,000 patients per month
    "maxGap": 0.05,               # the outcomes (IVR + answered + missed + callback) more than 5% away
                                  # from inbound calls: the shares are left out
    "minAnswered": 50,            # answered calls, for answered within 2 minutes
}


def bucket_col(indicator: str, bucket: str) -> str:
    """'CBT003', '121_180' -> 'CBT003_121_180'; '>300' -> 'CBT003_300plus'."""
    return f"{indicator}_{bucket.replace('>300', '300plus')}"


BUCKET_COLS = [bucket_col(k, b) for k, bs in BUCKETS.items() for b in bs]

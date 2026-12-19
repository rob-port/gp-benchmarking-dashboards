"""
The patient feedback (GP Friends and Family Test) measures: the one place they're defined.
step2_read_files.py checks the NHS files have the answers and collection methods named here,
step3_make_bundle.py adds the counts up, the page works the measures out for the months chosen
(the latest month, or the last 3 or 12 added together), and tests/test_feedback.py checks them
against the raw files.

The FFT question: "Overall, how was your experience of our service?" Answers:
    Very good, Good, Neither good nor poor, Poor, Very poor, Don't know

The measures, for one practice over the months chosen (counts added up over those months):
    responses  responses in the months
    rate       responses a month per 1,000 registered patients (the months it sent data)
    positive   (very good + good) / responses, as NHS England's "percentage positive"
    negative   (poor + very poor) / responses, as NHS England's "percentage negative"
    vgood      very good / responses
    digital    responses by text message or online (app / website) / responses with a collection
               method; only months whose collection methods add up to the responses (within
               RULES["maxModeGap"]) count, as some practices' figures are clearly wrong

A practice's figures are left out of a measure's comparison when they break RULES.
"""

# The answers, in the files' order (any other answer stops step 2)
ANSWERS = ["Very Good", "Good", "Neither Good nor Poor", "Poor", "Very Poor", "Don't Know"]
ANSWER_COLS = ["VGOOD", "GOOD", "NEITHER", "POOR", "VPOOR", "DONTKNOW"]
POSITIVE = ["VGOOD", "GOOD"]
NEGATIVE = ["POOR", "VPOOR"]

# How the responses were collected, in the files' order
MODES = ["Handwritten", "Telephone Call", "Tablet/Kiosk", "SMS/Text Message", "Smartphone App/Online", "Other"]
MODE_COLS = ["M_HAND", "M_PHONE", "M_TABLET", "M_SMS", "M_ONLINE", "M_OTHER"]
DIGITAL = ["M_SMS", "M_ONLINE"]

# A practice-month's status in the file
SUBMITTED = "s"     # figures published
SUPPRESSED = "*"    # fewer than 5 responses: only the number of responses is published
NO_DATA = "n"       # "no data": the practice didn't send any

RULES = {
    "minResponses": 30,     # responses in the months chosen, for the shares
    "minList": 1_000,       # registered patients, for responses per 1,000
    "maxModeGap": 0.05,     # a month's collection methods more than 5% away from its responses:
                            # left out of "text or online"
}

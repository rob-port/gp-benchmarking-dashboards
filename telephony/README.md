# Telephony

Built from NHS England's **Cloud Based Telephony Data in General Practice** (official statistics in development): daily counts of calls into practices on cloud based phone systems, sent by their phone suppliers. Each monthly edition holds one month. Months from October 2024 to September 2025 are on a separate "historic practice level data" page, one zip per month.

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: each month from `TELEPHONY_SINCE` (or `--since`). It gets the Day and Time zip, the Durations zip and the participation spreadsheet, or the historic zip for months before October 2025. That's about 25 MB a month. | `data/telephony/raw/` |
| 2 | `data_processing/step2_read_zips.py`: about 7 minutes. Calls on phone accounts shared by several practices ("Unassigned") are left out. | `processed/telephony_monthly.csv` (practice x month: each metric, weekdays with calls, wait and call-length buckets), `telephony_profile.csv.gz` (calls and missed calls by day of the week and time band), `telephony_participation.csv` (the newest participation list) |
| 3 | `data_processing/step3_make_bundle.py --practice <code> --choices <codes>` | `cleaned/benchmark_bundle.json` |

The dashboard is `dashboards/benchmarking/`, which builds `telephony_benchmark.html`. It compares inbound calls, calls per 1,000 patients, and the shares answered, answered within 2 minutes, missed, ended in the phone menu and callback requested, against the ICB and England. For the practices shown, it also has a heat map of when calls come in (and when they're missed), and how long callers waited compared with the comparison group's calls added up. It uses the patients list sizes and practice names, so its `update.py` also runs patients steps 1 and 2.

The measures and the fairness rules are defined once, in `data_processing/measures.py`. Step 2 stops if a metric, time band or wait bucket it counts is missing from a file, or there's one it doesn't know.

The figures match NHS England's headline numbers: for October 2026, 32,820,183 inbound calls, and 59.0% of answered calls answered within 2 minutes.

## Things to know about the data

- Taking part is voluntary (about 87% of practices by October 2026), and coverage grew as suppliers joined. Before July 2025 many fewer practices are in it.
- Before June 2025, 6–9% of practices' outcomes don't add up to their inbound calls. Those practice-months are left out of the shares.
- If a practice has no figures, the page says why, from the newest participation list: it hasn't agreed to take part, its supplier hasn't sent data, or its calls are on a phone account shared with other practices.
- Phone systems are set up very differently from practice to practice, so NHS England advises caution in comparing practices. Voicemails count as missed calls.

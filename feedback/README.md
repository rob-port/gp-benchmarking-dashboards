# Patient feedback

Built from NHS England's **Friends and Family Test (FFT) data** for GP practices. Each month NHS England publishes one spreadsheet with every practice's responses to "Overall, how was your experience of our service?" (very good to very poor, or don't know) and how the responses were collected. Practices send their figures to NHS England's CQRS each month.

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: each month from `FEEDBACK_SINCE` (or `--since`). The monthly pages are found from the links on NHS England's FFT data pages, because their addresses aren't all in the same pattern. About 1.5 MB a month. | `data/feedback/raw/` |
| 2 | `data_processing/step2_read_files.py`: about 15 seconds. Reads each file's "Practices" sheet. | `processed/feedback_monthly.csv` (practice x month: status, list size, responses, the six answers, the six collection methods) |
| 3 | `data_processing/step3_make_bundle.py --practice <code> --choices <codes>` | `cleaned/benchmark_bundle.json` |

The dashboard is `dashboards/benchmarking/`, which builds `feedback_benchmark.html`. It compares responses, responses per 1,000 patients, and the shares positive (very good or good), negative (poor or very poor), very good, and collected by text message or online, against the ICB and England. For the practices shown, it also has what patients said (all six answers) and how responses were collected, against all the comparison group's responses added up. A practice's month is often under 100 responses, so the page can add the last 3 or 12 months together (12 is the default). It uses the patients practice names and ICBs, so its `update.py` also runs patients steps 1 and 2. The list sizes are the FFT file's own.

The measures and the rules are defined once, in `data_processing/measures.py`. Step 2 stops if the answers or collection methods in a file aren't the ones it knows, or if the practices' answers don't add up to the file's own totals (they match exactly in every month so far).

## Things to know about the data

- About 1 practice in 5 sends no figures in a given month ("no data"), and about 200 a month have fewer than 5 responses, for which NHS England publishes only the number of responses.
- In the files, "-" means zero.
- Some practices' collection methods are clearly wrong (all zero, or far more than their responses), so a month only counts towards "by text or online" when its collection methods add up to its responses, within 5%.
- Practices choose how and when to ask for feedback (most now send a text after an appointment), so NHS England says the results aren't meant for comparing providers. The shares of answers are more comparable than the number of responses.
- Monthly editions from January 2025 are linked from NHS England's pages. Earlier months exist (back to 2022) but are only linked from the National Archives copy, so they aren't used.

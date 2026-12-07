# Appointments

Built from NHS England's **Appointments in General Practice**: practice-level CSVs, published monthly, with each zip covering 3 months.

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: zips from `APPOINTMENTS_SINCE` (or `--since`) | `data/appointments/raw/` |
| 2 | `data_processing/step2_read_zips.py`: about 17 minutes and 6 GB of memory; where months overlap, the newest publication wins | `processed/all_practices_summary.csv`, `all_practices_breakdown.csv.gz` (by mode, wait, status, staff type and slot category) |
| 3 | `data_processing/step3_make_bundle.py --practice <code> --choices <codes>` | `cleaned/benchmark_bundle.json` |

The dashboard is `dashboards/benchmarking/`, which builds `appointments_benchmark.html`. It shows the number of appointments, appointments per 1,000 patients, DNAs, and same-day and face-to-face shares, against the ICB and England, for one practice or both at once. For the ICB comparison, the figures can be filtered by mode, booking wait, status, staff type and slot category. It uses the patients list sizes, so its `update.py` also runs patients steps 1 and 2.

The measures (what each one counts), the fairness rules and the filter values are defined once, in `data_processing/measures.py`. Steps 2 and 3 use it, and step 3 puts the definitions in the bundle for the page. Step 2 stops if a value a measure counts (e.g. `DNA`) is missing from a file, and reports any counts that are not numbers.

# Patients

Built from NHS England's **Patients Registered at a GP Practice**: the monthly 5-year age group files, plus each edition's mapping file, which gives practice names, PCNs and ICBs.

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: editions from `PATIENTS_SINCE` (or `--start`) | `data/patients/raw/`, `raw/mapping/` |
| 2 | `data_processing/step2_read_files.py` | `processed/all_practices_list_size.csv`, `practice_lookup.csv` |
| 3 | `data_processing/step3_make_benchmark_bundle.py --practice <code> --choices <codes>` | `cleaned/patients_benchmark_bundle.json` |

The dashboard is `dashboards/benchmarking/`, which builds `patients_benchmark.html`. It shows list size, list size change and age profile against the ICB and England. The appointments benchmark also uses step 2's list sizes.

Each snapshot is dated by its edition month, not by the date written in the file, because some editions write that date day-first.

# Workforce

Built from NHS England's **General Practice Workforce** practice-level files and **Primary Care Network Workforce** files. The page compares practices' staffing with a local authority (Bristol for BrisDoc), their ICB and England.

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: the last `WORKFORCE_MONTHS` editions | `data/workforce/raw/practice/`, `raw/pcn/` |
| 2 | `data_processing/step2_get_lookups.py` | `data/workforce/lookups/` (see below) |
| 3 | `data_processing/step3_load.py`: turns the wide NHS file into long tables | `processed/practice_month.csv.gz`, `staff_long.csv.gz`, `pcn_staff.csv.gz` |
| 4 | `data_processing/step4_make_bundle.py` | `cleaned/workforce_bundle.json` |

The dashboard is `dashboards/benchmarking/`, which builds `workforce_benchmark.html`. Steps 3 and 4, and `update.py`, take `--practices`, `--la` and `--group-name`.

## Other files

- **`role_mapping.xlsx`:** which category each NHS staff role belongs to. Edit it in Excel. `config.py` checks it on every read. Roles NHS England adds later show as "Not yet grouped".
- **`common/settings.py`:** group, ICB and area short names (shared with the other dashboards).
- **`data_processing/config.py`:** the minimum list size, the data-quality levels and the sense-check flag rules.
- **`data_processing/subjects.py`:** works out each run's practices, ICB, PCN, local authority and labels.
- **`data_processing/practice_table.py`:** every practice's ratios, lookups and flags for a month.

## Lookups (step 2)

The practice list and the postcode lookup are downloaded again when they're over a month old (`LOOKUP_MAX_AGE_DAYS` in `common/settings.py`), so new and moved practices get a local authority.

| File | Source |
|---|---|
| `epraccur.csv` | NHS ODS practice list (main surgery postcode, status) |
| `practice_postcode_la.csv` | Local authority, LSOA and ward for each practice postcode, from postcodes.io (built on the ONS Postcode Directory) |
| `practice_imd2025.csv` | OHID Fingertips indicator 94240: the IMD 2025 score of each practice's registered population |
| `payments_<year>_practice.csv`, `_pcn.csv` | NHS Payments to General Practice (weighted lists). The newest published year is looked for once a month; `--payments-year` picks one. |

## Measures and rules

- **Ratios:** FTE per 10,000 registered patients for GPs, nurses, direct patient care, all clinical staff and admin, plus patients per GP FTE.
- **Headline GP figure:** qualified GPs, excluding trainees and locums (`TOTAL_GP_EXTGL_FTE`). The other GP definitions are shown alongside it.
- **Comparators:** medians and quartiles of practice ratios. The practice being viewed is left out of its own group.
- **Always left out:** practices under 1,000 patients.
- **Left out by default:** practices flagged as estimated or failing a sense check. The page has an option to include them.

## Adding local data

Reshape it into the `practice_month` and `staff_long` tables, and map its roles in `role_mapping.xlsx`. Steps 3 onwards then work unchanged.

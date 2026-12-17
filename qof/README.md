# QOF

Built from NHS England's yearly **Quality and Outcomes Framework (QOF)** raw data: one zip per financial year, holding every practice's achievement, disease registers, the indicator list and each practice's ICB. The file layouts and column names across years follow [Bennett Institute's QOF pipeline](https://github.com/bennettoxford/qof) (MIT licence).

| Step | Script | Writes |
|---|---|---|
| 1 | `data_processing/step1_download.py`: years from `QOF_SINCE` (or `--start`) | `data/qof/raw/<year>_*.zip` |
| 2 | `data_processing/step2_read_zips.py` | `processed/achievement.csv.gz`, `prevalence.csv.gz`, `indicators.csv`, `practices.csv` |
| 3 | `data_processing/step3_make_bundle.py --practice <code> --choices <codes>` | `cleaned/qof_bundle.json` (with `--web`: `web/national.json` for `SITE_ICB`) |

The dashboard is `dashboards/benchmarking/`, which builds `qof_benchmark.html`. For each year it shows:

- **points**: points achieved as a share of the points available, for all of QOF and for each clinical area;
- **prevalence**: patients on each disease register, as a share of the patients the register counts (e.g. aged 17 and over for diabetes);
- **achievement** for each indicator: patients who met it, as a share of those it applies to;
- **PCAs** for each indicator: patients taken out by personalised care adjustments, as a share of those it would otherwise apply to.

Practices with fewer than 1,000 patients are left out of the comparisons. Only the ICB's practices' own figures are stored. The England comparison is worked out in step 3: England's percentiles for each measure and year, and how many other practices in England are above and below each of the ICB's practices. The rank chart therefore shows England as one dot per percentile.

Things to know:

- QOF results come out each August or September for the year to March, so the stale-data limit (`MAX_LAG_MONTHS["qof"]`) is 20 months, counted from March.
- Indicators come and go, and their points change. A trend only covers the years an indicator code was in QOF. 2019-20 and 2020-21 were disrupted by COVID-19, and from 2025-26 many indicators carry no points.
- Indicator descriptions are only in the files from 2024-25. Older years use the newest description for the same code, or the clinical area's name if the code was retired earlier.
- Points available are the sum of the indicators' points. Practices exempt from some indicators (NHS England's revised maximum points) are not adjusted for.

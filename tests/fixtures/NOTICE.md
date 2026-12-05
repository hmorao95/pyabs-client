# Test fixtures: source and terms

**Source.** Except where noted below, these files are answers of the
Australian Bureau of Statistics (ABS) Data API
(https://data.api.abs.gov.au/rest), saved on 5 December 2026:

- `dataflows.json`: `dataflow/ABS` (SDMX-JSON), **trimmed** to six
  dataflows, without their links, annotations and descriptions.
- `structure_cpi.json`: `dataflow/ABS/CPI/latest?references=all`,
  **trimmed**: the category scheme and categorisations, links, the
  dataflow's description and the codes' annotations and descriptions are
  removed; each code list is cut to at most eight codes and each constraint
  dimension to at most six values.
- `constraints_cpi.json`:
  `dataflow/ABS/CPI/latest?references=contentconstraint`, **trimmed** the
  same way (links, the dataflow's annotations and description, values cut to
  six per dimension).
- `available_cpi.json`: `availableconstraint/ABS,CPI,2.0.0/1.10001.10.50+1.Q`,
  with its links removed.
- `cpi_quarterly.csv` and `cpi_quarterly_codes.csv`: the all-groups CPI for
  Australia and Sydney from 2025-Q3 (`format=csvfilewithlabels` and
  `format=csvfile`), whole.
- `no_records.txt`, `not_enough_keys.txt`, `no_dataflow.txt`,
  `no_structure.txt`: four error answers, whole.

**Adapted files.** `cpi_revised.csv` is `cpi_quarterly.csv` with one value
changed and one quarter added, to test revisions. `cpi_mixed.csv` uses the
same layout with made-up monthly and annual rows, units and multipliers; its
values are not ABS statistics.

**Terms.** ABS material is licensed under Creative Commons Attribution 4.0
International (https://creativecommons.org/licenses/by/4.0/); copyright
Commonwealth of Australia (https://www.abs.gov.au/website-privacy-copyright-and-disclaimer).
Credit: Australian Bureau of Statistics (2026) 'Consumer Price Index (CPI)'
Data by Theme [https://data.api.abs.gov.au/rest/data/ABS,CPI], accessed
5 December 2026. The files were trimmed or adapted as described above. They
are not covered by the MIT License of the code, and anyone reusing them must
keep this credit.

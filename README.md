# pyabs-client
*This project is independent and not affiliated with or endorsed by the Australian Bureau of Statistics (ABS).*
*It was built to make research data extraction from the Australian Bureau of Statistics (ABS) less burdensome and more reproducible: every request is rate-limited and logged.*

[![CI](https://github.com/hmorao95/pyabs-client/actions/workflows/ci.yml/badge.svg)](https://github.com/hmorao95/pyabs-client/actions/workflows/ci.yml)
[![Docs](https://github.com/hmorao95/pyabs-client/actions/workflows/docs.yml/badge.svg)](https://github.com/hmorao95/pyabs-client/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/pyabs-client.svg)](https://pypi.org/project/pyabs-client/)
[![GitHub release](https://img.shields.io/github/v/release/hmorao95/pyabs-client)](https://github.com/hmorao95/pyabs-client/releases)
[![Downloads](https://static.pepy.tech/badge/pyabs-client/month)](https://pepy.tech/projects/pyabs-client)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://img.shields.io/badge/mypy-checked-2a6db2.svg)](https://mypy-lang.org/)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![zizmor](https://img.shields.io/badge/%F0%9F%8C%88-zizmor-white?labelColor=white)](https://zizmor.sh/)
[![Keep a Changelog](https://img.shields.io/badge/changelog-Keep%20a%20Changelog-orange.svg)](https://keepachangelog.com)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](https://opensource.org/license/mit)

A small, typed Python wrapper for the
[Australian Bureau of Statistics (ABS) Data API](https://www.abs.gov.au/about/data-services/application-programming-interfaces-apis/data-api-user-guide).

The ABS publishes its statistics through a keyless SDMX 2.1 REST API
(`https://data.api.abs.gov.au/rest`, still in **beta**): prices, labour
force, national accounts, population, trade and some 1,200 other datasets.
Each dataset is a dataflow of the agency `ABS` (`CPI` is the Consumer Price
Index). Each series has a key, one code per dimension joined by dots: in the
CPI, `1.10001.10.50.Q` is the all-groups index (`1`, `10001`), original
(`10`), for Australia (`50`), quarterly (`Q`). This wrapper handles the
service's habits for you:

- Lists and searches the dataflows, a dataflow's dimensions in key order and
  the codes of any dimension or coded attribute. By default it lists only the
  codes that have data in that dataflow.
- **Builds keys** from a mapping of dimension values
  (`{"region": ["50", "1"], "freq": "Q"}`) and checks every code. A raw key
  string works too.
- Returns data as a **typed long frame**, one row per series and observation,
  with each code's label and every attribute. Period labels (`2024`,
  `2024-Q3`, `2024-07`, `2024-07-01`) become dates at the period start
  (for financial years see [below](#period-labels-and-dates)).
- Also offers a **wide frame** (one column per series) and the **tidy long
  shape** shared by these wrappers (`date`, the key's dimensions, `value`,
  `unit`), plus polars output.
- Tells **when a dataflow last changed** (`last_updated`) and what a
  dataflow or a key holds (`availability`), in one small request.
- Exports to CSV/Excel/Parquet/JSON and keeps a CSV current by re-fetching a
  two-year look-back window.
- Keeps to **one request a second**, refuses keys over the API's **5,000
  characters**, and turns the API's 30-second and 10 MB cut-offs into a clear
  error. Nothing is cached: every call goes to the service, and nothing is
  written to disk unless you export it.

No API key is needed (the ABS dropped keys on 29 November 2024; it only asks
users to register their interest).

**Beta service.** The ABS Data API is a beta: the ABS does not guarantee its
availability, and its endpoints and answers may change without notice.

## Quickstart

Install it from PyPI (Python 3.12 or newer).

```bash
pip install pyabs-client      # or: uv add pyabs-client
```

For polars output, install the `polars` extra:

```bash
pip install "pyabs-client[polars]"      # or: uv add "pyabs-client[polars]"
```

The import name is `pyabs` and the command is `pyabs-client`.

To work on the code instead, you need [git](https://git-scm.com/downloads) and
[uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/hmorao95/pyabs-client.git
cd pyabs-client
uv sync
```

In a uv project, run it with `uv run` (with pip, drop that prefix):

```bash
# Find a dataflow
uv run pyabs-client dataflows --search "price index"

# All-groups CPI, Australia and Sydney, quarterly since 2020, tidy, saved to outputs/
uv run pyabs-client data CPI 1.10001.10.50+1.Q --start 2020-Q1 --tidy --out cpi.csv
```

A bare output filename is written into an `outputs/` folder in the current
directory. Pass a path with a directory to write elsewhere.

## Usage from Python

```python
from pyabs import ABS

abs_ = ABS()

# What is there
abs_.dataflows(search="consumer price")  # agency, flow, version, name
abs_.dimensions("CPI")  # MEASURE, INDEX, TSEST, REGION, FREQ
abs_.codes("CPI", "region")  # codes with data in this dataflow
abs_.codes("CPI", "index", search="food", with_data=False)  # the whole code list

# Keys: a string, or dimension values (missing dimensions are wildcards)
abs_.build_key("CPI", {"measure": "1", "index": "10001", "region": ["50", "1"]})
# '1.10001..50+1.'

# Data: the long frame, one row per series and observation
cpi = abs_.data("CPI", "1.10001.10.50+1.Q", start="2020-Q1")

# Several series side by side, or the tidy shape
wide = abs_.data("CPI", "1.10001.10.50+1.Q", start="2020", wide=True)
tidy = abs_.data("CPI", "1.10001.10.50.Q", last_n=8, tidy=True)

# Skip the download when nothing changed
stamp = abs_.last_updated("CPI")  # Timestamp('2026-11-25 01:00:00+0000', tz='UTC')
abs_.availability("CPI")  # update time, observation count, periods, codes with data
abs_.availability("CPI", "1.10001.10.50+1.Q")  # what one key holds

# Export and incremental update
abs_.to_parquet("cpi.parquet", "CPI", "1.10001.10.50+1.Q")
abs_.update_csv("cpi.csv", "CPI", "1.10001.10.50+1.Q", tidy=True)
```

A dataflow can be named `CPI` (the agency is always `ABS`), `ABS,CPI` or
`ABS,CPI,2.0.0` (a pinned version). A key string goes out as a single
request. A key given as a mapping also needs the dataflow's structure: one
extra request the first time a client sees the dataflow.

In a key string an empty part is a wildcard and `+` joins alternatives:
`1.10001.10.50+1.Q`; `all` (or no key) asks for every series, which on a
large dataflow can pass the API's time or size limit (the client logs a
warning). Codes are matched exactly; a mapping key is checked against the
code lists, with a hint when only the case differs.

## Data

### Period labels and dates

`date` is the first day of the period that the label names in the calendar.
`time_period` keeps the ABS's label.

| Frequency | Label | `date` |
|---|---|---|
| annual | `2025` | 2025-01-01 |
| half-yearly | `2026-S1` | 2026-01-01 |
| quarterly | `2025-Q3` | 2025-07-01 |
| monthly | `2025-12` | 2025-12-01 |
| weekly | `2026-W43` | 2026-10-19 (the ISO week's Monday) |
| daily | `2026-11-03` | 2026-11-03 |

**Financial years.** Some dataflows, often with `_FY` in their id, hold years
from July to June under a plain year, and `date` is then 1 January of that
label, not the first day of the year. The ABS names these years in two ways:

| Dataflow | Label | Year | Begins | `date` |
|---|---|---|---|---|
| `ABS_NOM_VISA_FY` (overseas migration by visa) | `2023` | 2022-23 | 1 July 2022 | 2023-01-01 |
| `TRADE_SERV_CNTRY_FY` (trade in services by country) | `2024` | 2024-25 | 1 July 2024 | 2024-01-01 |

So the date is half a year late in the first and half a year early in the
second, and the two must not be joined on `date`. Look up at the ABS which year
a label means before you join such data with others. The long shape keeps the
label and every attribute the ABS sends; the tidy and wide shapes have the date
only.

`start` and `end` take the same labels (or a `datetime.date`); both are
inclusive, and a coarser label covers its whole period: `end="2025"` includes
2025-Q4 and 2025-12. `parse_period(label)` does the conversion on its own.
Other dates are taken if they can be read in one way (`20261103`,
`2026-11-03T00:00`, `30/11/2026`); `01/11/2026` is refused, since it can be 1
November or 11 January.

### Units

ABS dataflows carry `UNIT_MEASURE` (an attribute: `IN` index numbers, `PCT`
percent, `AUD` Australian dollars) and, in some dataflows, `UNIT_MULT` (a
power of ten: `6` is millions). The values are as published, not scaled. The
tidy `unit` folds the two codes together: `AUD millions`, `IN`. The long
frame keeps both codes and their labels.

## Output shapes

### Long output (the default)

One row per series and observation, sorted by key, then date. The columns
use the ABS's ids in lower case:

| Column | Holds |
|---|---|
| `key` | the dimension codes joined by dots, `1.10001.10.50.Q` |
| `measure`, `measure_label`, ... | each dimension's code and label, as text |
| `time_period` | the period label as published |
| `date` | the period start (`datetime64[ns]`) |
| `obs_value` | float |
| `unit_measure`, `unit_measure_label`, `obs_status`, ... | each attribute's code and label, as text |

`labels=False` asks for the codes only (`format=csvfile`), a smaller answer.

### Wide output

`wide=True` gives `date` plus one float column per series key.

### Tidy output

`tidy=True` returns the long shape shared by these wrappers:

| Column | Holds |
|---|---|
| `date` | the period start (`datetime64[ns]`) |
| the key's dimensions | `measure`, `index`, `tsest`, `region`, `freq` (string codes) |
| `value` | float |
| `unit` | `UNIT_MEASURE` with `UNIT_MULT` folded in (`AUD millions`), or `<NA>` |

Rows are sorted by the dimensions, then date.

### Polars

With the extra installed (`pyabs-client[polars]`), `as_polars=True` on `data`
returns a `polars.DataFrame` in any shape.

### Incremental updates

`update_csv(path, flow, key, ...)` keeps a CSV of the long or tidy shape.

- The first run writes the full extract (from `start`, if given). A file
  without rows counts as no file.
- Later runs re-fetch a look-back window. It starts `lookback_days` (730 by
  default, two calendar years) before the earliest of the series' last stored
  dates, so a series that lags the others is re-read too; in a file with
  projections it starts that long before today. Seasonally adjusted series are
  revised at every release. Pass `start` to choose the window yourself, or a
  larger `lookback_days` for older revisions.
- **Series new to the file**, which the ABS added under an open key or you
  added to the key, are read from the file's first date in a second request,
  once. With a `start` of your own there is no second request, and one warning
  in the log names them. A new series that ended before the window is not
  noticed; a run with `start` at the file's first date adds it.
- **A new reference year or base period** changes every value of a series, and
  the ABS keeps the key. Chain volumes (real GDP in `ANA_AGG`) move to a new
  reference year with each September quarter. `update_csv` then reads the
  file's whole range again in a second request and says so in a warning. See
  below for how it notices, and what it misses.
- Rows are upserted on the series key and date (in the tidy shape, the
  dimensions and date). A file with nothing to change is left untouched.
- The file is sorted by the key and has the same bytes on every run. Use the
  same shape and `labels` setting on every run: a stored file with other
  columns raises `wrapkit.incremental.SchemaChangeError` instead of mixing
  rows.

How a new reference period is noticed. The CPI and other indexes carry a
`base_period` code, which the long shape keeps; there, and for `unit_measure`
and `unit_mult` (`unit` in the tidy shape), a code that a series did not have
before is enough. `ANA_AGG` has no such column, and the tidy shape leaves
`base_period` out, so there the values that were read again are compared with
the stored ones:

- **They moved by one factor:** three or more agree with it to a tenth of the
  change, or seven or more to half of the change, if that is at least one per
  cent (the ABS often revises the last years in the same release). The file's
  whole range is read again.
- **They only moved in the same direction** (three or more, or fewer by at
  least one per cent). That is a new reference period with large revisions, or
  revisions alone. The series is read again from the file's first date, which
  is right in both cases.

These changes are missed, without a message:

- one of up to 0.1 per cent, or of less than one per cent when only one or two
  dates are read again (a small `lookback_days`);
- one in a release that revised any of these values in the other direction by
  at least as much, or changed its sign;
- one that the values read again do not show, because they are all zero or
  because rounding hides it in half of them or more. That can happen to a
  change of less than about four units of the last digit.

If you know of a new reference year, run once with `start` at the file's first
date.

With a `start` or `end` of your own that would leave stored rows in the old
reference period, `update_csv` raises `ValueError` and leaves the file as it
is; the message gives the run that repairs it. If the values only moved in the
same direction, the rows are stored and a warning names the series and that
run.

Each run is one data request, or two in the cases above. To save it, check
`last_updated()` first and run the update only when the dataflow changed since
your last run:

```python
last_run = pd.Timestamp("2026-11-01", tz="UTC")  # kept by your script
if abs_.last_updated("CPI") > last_run:
    abs_.update_csv("cpi.csv", "CPI", "1.10001.10.50+1.Q", tidy=True)
```

It returns only the new or revised rows. Use the same key and filters on
every run. `new_observations(existing, flow, key, ...)` returns that delta
for a DataFrame or CSV path without writing anything. It sends one request;
with a `start`, warnings name series that are new, or that are or may be in
another reference period, whose earlier rows it does not fetch. Pass the path
if you can: in a DataFrame made by `pandas.read_csv`, a code such as `01` has
become the number 1, and its rows count as new or revised.

## Request limits

The ABS publishes no request rate. The
[troubleshooting page](https://www.abs.gov.au/about/data-services/application-programming-interfaces-apis/data-api-user-guide/troubleshooting)
of the Data API user guide (read 5 December 2026) states three limits:

- a **maximum response time of 30 seconds**: a longer query gets HTTP 504
  "Endpoint request timed out";
- a **maximum response size of 10 MB**: a larger answer gets HTTP 504 or 500;
- a **maximum dataKey length of 5,000 characters**: a longer key gets
  HTTP 400.

This client handles them as follows:

- **One request a second.** With no published rate, the client picks a
  conservative one, defined as `pyabs.ABS_LIMIT` (`RateLimit(requests_per_second=1)`,
  throttle key `data.api.abs.gov.au`). Every request counts, structure
  queries and retries included. All clients in one Python process share this
  budget; separate processes do not coordinate.
- To slow down, pass a lower rate: `ABS(requests_per_second=0.2)` sends one
  request every five seconds. `None` (the default) or `0` means the limit's
  rate; the throttle cannot be turned off. Asking for more raises
  `pyabs.RateLimitError` when the client is built.
- There is no daily quota, so wrapkit's `QuotaExhausted` never applies here.
- **Keys over 5,000 characters** (`pyabs.MAX_KEY_LENGTH`) are refused with a
  `ValueError` before anything is sent. Split the codes over several calls,
  or use a wildcard.
- **Time-outs and oversized answers.** A 500 or 504 answer (and a 502, 503 or
  dropped connection) is retried once by default (`max_retries=1`), after a
  back-off and its turn under the limit; a query that timed out will likely
  time out again, so the client does not keep trying. If a data query still
  gets a 500 or 504, the client raises `pyabs.QueryTooLargeError`, which
  explains the 30-second and 10 MB limits and asks for a narrower key or
  period. The client does **not** split queries automatically: how best to
  split (by period, by code) depends on the dataflow, and splitting silently
  would multiply requests. Fetch in parts with `start`/`end` or narrower keys.
- **`all` can time out.** Asking for every series of a dataflow (`all`, or
  no key) logs a warning: on a large dataflow it can pass either limit.
- A 429 (not seen) is never retried: it raises `pyabs.ABSError` at once.
- The gateway answers HTTP 403 ("Missing Authentication Token", or a
  "Request blocked" page) to requests without a User-Agent header. The client
  always sends one (and `Accept-Encoding: gzip`), and raises
  `pyabs.BlockedError` if the gateway refuses a request anyway.

**No cache, by design.** The client keeps no copy of answers on disk (the
owner's rule for these wrappers); the dataflow list and structures are
remembered in memory for the life of a client only. Use `last_updated()` to
skip unchanged dataflows and `update_csv()` to keep your own copy current.

## Errors

- A key that matches nothing (HTTP 404 `NoRecordsFound`) returns an empty
  frame with the columns that every answer has, and an export writes only the
  header.
- A key with the wrong number of dimensions comes back as HTTP 403 with
  "Not enough key values in query"; it is not a ban. An unknown dataflow is a
  404. Both raise `pyabs.ABSError` with the service's one-line reason.
- A data query that times out or is too large raises
  `pyabs.QueryTooLargeError` (a subclass of `ABSError`); see above.

## Command line

Every method of the CLI is a subcommand; run `uv run pyabs-client --help`.

```bash
uv run pyabs-client dataflows --search "labour force"
uv run pyabs-client dimensions CPI
uv run pyabs-client codes CPI region
uv run pyabs-client codes CPI index --search food --all-codes
uv run pyabs-client build-key CPI --dims "measure=1;index=10001;region=50+1;freq=Q"
uv run pyabs-client last-updated CPI
uv run pyabs-client availability CPI
uv run pyabs-client availability CPI 1.10001.10.50+1.Q

uv run pyabs-client data CPI 1.10001.10.50.Q --start 2024-Q1 --end 2024-Q4
uv run pyabs-client data CPI 1.10001.10.50+1.Q --wide --out cpi.xlsx
uv run pyabs-client data CPI 1.10001.10.50.Q --last-n 1 --no-labels

uv run pyabs-client update-csv cpi.csv CPI 1.10001.10.50+1.Q --start 2000-Q1 --tidy
```

`--dims` takes `DIMENSION=CODE` pairs separated by `;`; several codes of one
dimension are joined by `+`, and a dimension named twice is refused. Printed
long frames show the key, period, value, status, unit and multiplier; `--out`
writes every column and picks the format from the suffix (`.csv`, `.xlsx`,
`.parquet`, `.json`). A failed command prints a one-line `Error: ...` and
exits with code 1.

## Logging

The library logs to the `pyabs` logger and stays silent until you attach a
handler. Requests and throttle sleeps go out at `DEBUG`; retries after a 5xx
answer and requests for `all` at `WARNING`; one summary line per fetch,
export or incremental update at `INFO`.

```python
import logging

logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("pyabs").setLevel(logging.INFO)
```

On the command line, two flags work with any command (before or after it):

```bash
# Colored log lines on stderr; stdout keeps only the command's output
uv run pyabs-client data CPI 1.10001.10.50.Q --start 2024-Q1 --log-level info

# Also append a full DEBUG log with timestamps (bare names go to outputs/)
uv run pyabs-client update-csv cpi.csv CPI 1.10001.10.50.Q --log-file abs.log
```

`--log-level` takes `debug`, `info`, `warning` (the default, which keeps the
CLI quiet) or `error`. When a command fails, the full traceback goes to the log
(visible with `--log-level debug`, always kept in `--log-file`).

## Layout

<!-- docs-layout-start -->

The package follows the [layout shared by every wrapkit-based
wrapper](https://github.com/hmorao95/wrapkit#wrapper-layout): `client.py` is
the only module that makes HTTP requests and `cli.py` holds the command line
and its entry point `pyabs.cli:cli`.

```text
src/pyabs/
  __init__.py          Public package interface for `pyabs`.
  __main__.py          Run the command-line interface as `python -m pyabs`.
  cli.py               The python-fire command line of `pyabs`.
  client.py            The client for the Australian Bureau of Statistics (ABS)
                       Data API.
  exceptions.py        Exceptions raised by `pyabs`.
  files.py             Result files, written whole or not at all, beside the file
                       they replace.
  frames.py            DataFrame helpers: reading the CSV answers, typing, the
                       tidy and wide shapes.
  incremental.py       Incremental updates: the look-back window and the upsert
                       behind `update_csv`.
  keys.py              Dataflow references and series keys: building and
                       checking them.
  models.py            Records of `pyabs`: `Availability` and the parsed
                       structure.
  periods.py           SDMX time periods: parsing labels, period starts,
                       lengths and bounds.
  structure.py         Parsing the SDMX-JSON structure and availability
                       messages.
tests/
  conftest.py          Shared pytest fixtures.
  fakes.py             The fake ABS service and HTTP stubs shared by the tests.
  test_cli.py          Tests for `pyabs.cli`: the Fire commands, errors and
                       logging.
  test_client.py       Tests for `pyabs.client`: dataflows, structure,
                       availability, data, HTTP.
  test_files.py        Tests for `pyabs.files`: the rights, mode and link of the
                       file written, and refused files.
  test_frames.py       Tests for `pyabs.frames`: the CSV columns, units, wide,
                       tidy and polars shapes.
  test_incremental.py  Tests for `pyabs.incremental`: `update_csv` and
                       `new_observations`.
  test_init.py         Tests for the package interface: versions.
  test_keys.py         Tests for `pyabs.keys`: dataflow references and series
                       keys.
  test_live.py         Live smoke test against the real ABS Data API (opt in
                       with `-m live`).
  test_main.py         Tests for `python -m pyabs` and the console-script entry
                       point.
  test_periods.py      Tests for `pyabs.periods`: period labels, starts and
                       bounds.
  test_structure.py    Tests for `pyabs.structure`: parsing structure messages
                       and constraints.
  test_update_history.py  Tests for the second request of `update_csv`: series
                       that are new or in another reference period.
  fixtures/            Recorded or synthetic answers; NOTICE.md gives their
                       source.
docs/                  Sphinx site.
```

<!-- docs-layout-end -->

## Development

```bash
uv sync
uv run pytest               # network-mocked tests + coverage
uv run pytest -m live       # one smoke test against the real API (1 request)
```

Full quality gate (mirrors CI):

```bash
uv run ruff check . && uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests   # docstring coverage >= 95%
uv run mypy
uv run ty check
uv run pytest
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html
```

pyabs-client requires Python 3.12 or newer. In a clone, `uv sync` uses Python 3.12,
set in `.python-version` (uv downloads it if needed). CI runs the checks on
3.12 and the tests on 3.12 and 3.13.

## Documentation

A Sphinx documentation site lives under `docs/`: installation, a usage guide,
the package layout, the API reference generated from the docstrings and the
changelog. CI builds it on every push and pull request
([Docs workflow](https://github.com/hmorao95/pyabs-client/actions/workflows/docs.yml),
warnings are errors) and publishes it to
<https://hmorao95.github.io/pyabs-client/> from `main`. To build it locally:

```bash
uv sync --group docs
uv run sphinx-build -W --keep-going -b html docs docs/_build/html
```

## Citation

If you use this wrapper, please cite it (see `CITATION.cff` in the source distribution):

> Morão, H. (2026). *pyabs-client* (v0.2.0) [Software].
> https://github.com/hmorao95/pyabs-client

Please also credit the data as the ABS asks (below).

## Data and terms

The MIT License (`LICENSE` in the source distribution) covers this code only, not the data.

Data: [Australian Bureau of Statistics](https://www.abs.gov.au/), ABS Data
API. Under the ABS's
[privacy, copyright and disclaimer](https://www.abs.gov.au/website-privacy-copyright-and-disclaimer)
page (release 13/04/2026, read 5 December 2026):

- The copyright in ABS material is owned by the Commonwealth of Australia.
- ABS material is licensed under
  [Creative Commons Attribution 4.0 International (CC BY 4.0)](https://creativecommons.org/licenses/by/4.0/),
  with the exception of the Commonwealth Coat of Arms, the ABS logo, trade
  marks, unit record data (microdata), content supplied by third parties, and
  sub-brands and artwork. Those exceptions are not under CC BY 4.0: content
  supplied by third parties keeps its owner's terms, so check a dataset's
  source notes before reusing it.
- Credit the ABS. The ABS's
  [How to cite ABS sources](https://www.abs.gov.au/attribution)
  gives this form for the Data API:

  > Australian Bureau of Statistics (Year of publication) 'Title of ABS Data
  > API table' Data by Theme [URL], accessed DD Month YYYY.

  For example: Australian Bureau of Statistics (2026) 'Consumer Price Index
  (CPI)' Data by Theme
  [https://data.api.abs.gov.au/rest/data/ABS,CPI/1.10001.10.50.Q], accessed
  5 December 2026.
- Mark material you have changed (transformed, or combined with other data)
  as modified, for example "Based on ABS data".

The test fixtures are small ABS answers, trimmed, plus two adapted files,
under CC BY 4.0; see `tests/fixtures/NOTICE.md` in the source repository.
This project is not affiliated with or endorsed by the ABS.

# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com),
and this project adheres to [Semantic Versioning](https://semver.org).

## [Unreleased]

## [0.3.0] - 2026-12-26

### Fixed

- `update_csv` no longer joins two reference years in one series. When the ABS
  moves the reference year of a chain volume series (real GDP, with each
  September quarter) or the base period of an index, every value changes under
  the same key, but only the last two years were read again. The older rows
  kept the old prices, with a false jump in between and no message (since
  0.1.0). The file's whole range is now read again in a second request, with a
  warning; with a `start` or `end` that would leave older rows behind,
  `update_csv` raises `ValueError` and leaves the file as it is. A series whose
  values all moved in the same direction is read again as well, since large
  revisions can hide the change. The README says how a change is noticed and
  what is missed. **Files to fetch again:** none is known today. The last
  change of GDP's reference year, of 2 December 2026, is older than this
  package. If you go on using 0.2.0 or earlier, do it after each such change:
  run `update_csv` once with `start` at the file's first date. You recognise a
  mixed file by a jump in the growth rate about two years before the update,
  or, for an index in the long shape, by two `base_period` codes under one key.
- A series that is new to the file is stored with its whole history. When the
  ABS added a region or an item under an open key, or you added a code to the
  key, `update_csv` stored its last two years only, without a message (since
  0.1.0). It is now read from the file's first date in a second request, once.
  With a `start` of your own, one warning names the new series. **Files to
  repair:** those kept with an open key, or whose key has grown. You recognise
  them by a series whose first date is later than that of the others, about two
  years before the update that added it. Run `update_csv` once with `start` at
  the file's first date, or earlier.
- The look-back of `update_csv` goes back by calendar years. When it crossed a
  29 February it started on 2 January, one day after the first day of the
  oldest annual, quarterly or monthly period. No file has to be fetched again
  for this.
- The look-back of a file with projections counts from today. It counted from
  the last projected year, so that only the last years of the projection were
  read again (since 0.1.0). **Files to fetch again:** those with dates in the
  future. Run `update_csv` once with `start` at the file's first date.
- `update_csv(..., tidy=True)` can update the CPI and any other dataflow with a
  dimension `INDEX`, the README's own example. The first run worked, and the
  next one with a new or revised quarter stopped with a `KeyError` (only
  between 0.2.0 and this version, never on PyPI). The cause is in wrapkit's
  `update_frame` (0.11.0 to 0.11.8), so `update_csv` takes its steps one by
  one, as in 0.2.0. No file has to be fetched again.
- `--dims "REGION=50;REGION=1"` is refused, with the form to use
  (`REGION=50+1`). The last code replaced the first without a message (since
  0.1.0). A mapping that names one dimension in two spellings (`region` and
  `REGION`) is refused too. **Files to fetch again:** those made with a
  repeated name. You recognise them by the first of its codes missing from the
  dimension's column. A file kept with `update-csv` is completed by one run
  with the right `--dims`.
- `new_observations` against a DataFrame made by `pandas.read_csv` no longer
  returns every row as revised. pandas reads a code such as the CPI's base
  period `25` as a number, which was not equal to the text the ABS sends. The
  values returned were right, and `update_csv` was not affected.
- An export of a key without observations writes a header (`key`,
  `time_period`, `date`, `obs_value`; tidy: `date`, `value`, `unit`). It wrote
  a single line break, on which `update_csv` stopped with "No columns to parse
  from file"; a tidy one stopped with an error about its columns.
  `update_csv` and `new_observations` now take any file without rows, also one
  left by an older version, as a first run. `data` returns the same columns
  when nothing matches; it returned a frame without columns.
- The README and the docstrings said that `date` is the first day of the
  period. That is not so for years from July to June, which get 1 January of
  their label: half a year late in `ABS_NOM_VISA_FY` (`2023` is 2022-23) and
  half a year early in `TRADE_SERV_CNTRY_FY` (`2024` is 2024-25). The dates
  stay as they were; the texts now say what they mean. No file has to be
  fetched again, but check any join on `date` with such data.
- Files written on Windows take the rights of their folder. `to_csv`,
  `to_excel`, `to_parquet`, `to_json`, `update_csv` and `--out` left a file
  that only its owner and administrators could open, which matters in a shared
  folder (since 0.2.0). To repair such a file, write it again. An existing file
  now keeps its mode (Linux, macOS), a symbolic link goes on pointing to the
  file that is replaced, and a file that is read-only or open in another
  program is refused before the request. A device or a pipe such as
  `/dev/stdout` is written to; it stopped with an error, or was replaced by a
  file if you were allowed to.

### Changed

- `start` and `end` also take dates that can be read in one way (`20261103`,
  `2026-11-03T00:00:00Z`, `2026/11/03`, `30/11/2026`, a numpy date). The
  message for a date with two readings (`01/11/2026`), which was refused
  before too, gives both. `pandas.NaT` is refused; it was sent to the ABS.
- The first file that `update_csv` writes is sorted by the key (series key and
  date; in the tidy shape the dimensions and date), as later runs already were.
- `update_csv` refuses a stored file with other columns than the fetched rows,
  with `wrapkit.incremental.SchemaChangeError`, also a `ValueError`. Labels
  switched on or off used to be merged into a mixed file.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`). Nothing changes for users of
  this package.

## [0.2.0] - 2026-12-19

The first release on PyPI (`pip install pyabs-client`).

### Changed

- The first release on PyPI. Publishing a GitHub release now builds the
  package and uploads it to PyPI as `pyabs-client` (Trusted Publishing, from
  the release tag only, after checking that the tag and the package versions
  agree); there is no manual trigger. The docs are published to
  <https://hmorao95.github.io/pyabs-client/> from `main`, instead of only
  being built in CI. CI runs the tests on Python 3.12 and 3.13 (the
  classifiers claim both) and spell-checks `docs/` too. The README installs
  with `pip install pyabs-client` and gains the GitHub release,
  Downloads and pre-commit badges and a note that the project is
  independent of the ABS.
- "Data and terms" says that material changed from ABS data must be marked
  as modified (for example "Based on ABS data"), and links "How to cite ABS
  sources" to its current address, <https://www.abs.gov.au/attribution>.
- Every import carries a comment on what the module uses it for, and every
  docstring summary starts with "This module", "This class", "This method" or
  "This function".
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client
  receives is now recorded with its time and hashes, and the client can record
  and replay snapshots of the raw answers. Files written through
  `wrapkit.io.write_frame` are now the same bytes on every run and operating
  system (CSV with `\n` line endings).
- Require wrapkit 0.9 (`wrapkit>=0.9,<0.10`).
- Require wrapkit 0.8 (`wrapkit>=0.8,<0.9`).
- `ABS` is built on wrapkit's `BaseClient` (`wrapkit.client`), which now
  provides the session handling, the User-Agent, the timeout, the throttle
  and the retries; this needs wrapkit 0.7 (`wrapkit>=0.7,<0.8`). The
  constructor, methods, return values, exceptions and their messages, log
  lines, `repr`, the rate limit and the CLI are unchanged. Small
  differences:
  - the client gains `close()` and `with` support (closing only a session it
    created), and `base_url`, `user_agent` and `retries` attributes;
    `session` is now a read-only property;
  - the User-Agent is sent with each request rather than set on the session,
    and names the installed version (`pyabs-client/0.2.0`; it said `0.1`); a
    session passed in keeps a User-Agent of its own, as before, but one with
    only the `python-requests` default now sends the client's;
  - a connection error is re-raised as the same `requests` exception type,
    without the original chained to it.
- Require wrapkit 0.7 (`wrapkit>=0.7,<0.8`).
- Require wrapkit 0.6 (`wrapkit>=0.6,<0.7`), whose `write_frame`
  refuses Excel output to a `.xls` name instead of writing an `.xlsx`
  workbook under it.
- Code moved from `core.py` to the standard wrapper layout: `cli.py` (the
  Fire CLI, `main()` and the new console-script entry point `cli()`),
  `client.py` (`ABS`, `BASE_URL`, `ABS_LIMIT`), `exceptions.py` (`ABSError`,
  `QueryTooLargeError`, `BlockedError`, `RateLimitError`), `models.py`
  (`Availability`), `periods.py` (`parse_period`), `keys.py` (`KeySpec`,
  `build_key`, `MAX_KEY_LENGTH`), `structure.py`, `frames.py` and
  `incremental.py`; `__version__` is set in `__init__.py`. The console
  script now targets `pyabs.cli:cli`. Public imports from `pyabs` are
  unchanged. The docs gain Installation and Usage pages, taken from the
  README, and the tests are split into one `test_<module>.py` per module.
- Renamed to `pyabs-client` (was `abs-api`): the PyPI distribution and the repository (and the console command, where it carried the old name). The import package is unchanged.
- Published to PyPI as `pyabs-client`; wrapkit now comes from PyPI.
- **Breaking:** Python 3.12 is now the minimum supported version (3.10 reached
  end of life in October 2026); 3.10 and 3.11 users keep the last release that
  supports them (0.1.0).
- Lock refreshed; soupsieve 4.x (security fixes).
- `KeySpec` is written as a PEP 604 union.
- Pre-commit hooks are pinned to commit SHAs, with ruff and codespell at the
  versions in `uv.lock`. New hooks check `pyproject.toml`
  (validate-pyproject), that `uv.lock` is current (uv-lock) and the GitHub
  workflows (zizmor, actionlint, check-github-workflows). The end-of-file
  hook leaves the recorded plain-text answers in `tests/fixtures/` as they
  are.
- An `.editorconfig` and a pull-request template are added.

### Security

- Workflow actions are pinned to commit SHAs, and `actions/checkout` no
  longer leaves the job's GitHub token in the checkout
  (`persist-credentials: false`); no job pushes. The CI workflow's token is
  read-only (`permissions: contents: read`), and in the docs workflow only
  the deploy job may write to Pages.
- Dependabot proposes only releases at least seven days old (`cooldown`);
  security updates are not delayed.
- wrapkit is now required at `>=0.5,<0.6` (was `>=0.4,<0.5`, locked at
  0.4.0), for the security fixes in its 0.4.1. `to_excel` and `--out` with
  an `.xlsx` file wrote text from the API that starts with `=`, in a cell
  or a column name, as a live formula, which ran when the file was opened;
  it is now stored as text. A CLI error outside the expected ones now
  prints its traceback masked like the log and exits 1, instead of
  reaching Python's own handler.

## [0.1.0] - 2026-12-05

### Added

- `ABS` client for the ABS Data API (beta, `data.api.abs.gov.au/rest`, no
  key): `dataflows` (with search), `dimensions` and `codes` (by default only
  the codes with data in the dataflow), `build_key` (codes checked against
  the code lists), `data`, `availability` (of a dataflow, from its content
  constraint in force, or of a key, from `availableconstraint`) and
  `last_updated`, the `to_csv`/`to_excel`/`to_parquet`/`to_json` writers,
  `new_observations` and `update_csv`.
- Dataflows named as `ID`, `ABS,ID` or `ABS,ID,VERSION`; keys as strings or
  mappings of dimension values (`build_key`, `KeySpec`). Structure queries
  use SDMX-JSON; data use SDMX-CSV.
- The typed long frame (key, each dimension's code and label, `time_period`,
  `date` at the period start, `obs_value`, each attribute's code and label),
  `labels=False` for codes only, a wide frame and the tidy shape (`date`, the
  key's dimensions, `value`, and `unit` with `UNIT_MULT` folded in); polars
  output (`as_polars=True`, `polars` extra).
- `ABS_LIMIT`: one request a second (no published rate), shared by every
  client in the process; a faster `requests_per_second` raises
  `RateLimitError`.
- `MAX_KEY_LENGTH`: keys over 5,000 characters are refused before sending;
  `QueryTooLargeError` for data queries that still get HTTP 500 or 504 after
  one retry (the API's 30-second and 10 MB limits); a warning for `all`.
- `BlockedError` for the API gateway's 403; `ABSError` for other error
  answers. "No records" answers are empty frames.
- Incremental CSV updates (long or tidy) that re-fetch a look-back window
  (`lookback_days`, 730 by default) and upsert.
- python-fire CLI (`abs-api`) with `dataflows`, `dimensions`, `codes`,
  `build-key`, `availability`, `last-updated`, `data` and `update-csv`.
- No response cache: nothing is stored on disk unless exported.
- Shared plumbing from [wrapkit](https://github.com/hmorao95/wrapkit) v0.3.1.
- Network-mocked test suite on trimmed ABS answers, one opt-in live test,
  Sphinx docs.

[Unreleased]: https://github.com/hmorao95/pyabs-client/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/hmorao95/pyabs-client/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/hmorao95/pyabs-client/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/hmorao95/pyabs-client/releases/tag/v0.1.0

# Agent guide

Instructions for AI coding agents working in this repository. Human contributors
may find it useful too.

## What this is

`pyabs-client` is a small, typed Python wrapper for the Australian Bureau of
Statistics (ABS) Data API, a beta SDMX 2.1 REST web service
(`https://data.api.abs.gov.au/rest`). The import package is `pyabs`. It
mirrors the design of [`oecd-api`](https://github.com/hmorao95/oecd-api)
(another SDMX wrapper, whose SDMX-CSV reader this one shares): one client
class (`ABS`), typed pandas DataFrames with an opt-in tidy shape and polars
output, CSV/Excel/Parquet/JSON export, incremental CSV updates and a
python-fire CLI. There is no response cache.

Layout:

- `src/pyabs/`: the package.
  - `__init__.py`: re-exports the public API and holds `__version__`.
  - `__main__.py`: only enables `python -m pyabs` (runs `cli.cli`).
  - `cli.py`: the Fire CLI (`_Cli`, `main()`) and the console-script entry
    point `cli()`.
  - `client.py`: the `ABS` client (a subclass of wrapkit's `BaseClient`), the
    only module that makes HTTP requests, with the error texts and the
    constants (`BASE_URL`, `ABS_LIMIT`).
  - `exceptions.py`: `ABSError`, `QueryTooLargeError`, `BlockedError`, and
    wrapkit's `RateLimitError`, re-exported.
  - `files.py`: writing a result file whole, beside the one it replaces
    (wrapkit's `write_frame` makes the file; see the docstring for why it is
    copied).
  - `models.py`: `Availability` and the parsed structure records.
  - `periods.py`: `parse_period`, period starts, lengths and bounds.
  - `keys.py`: `KeySpec`, `build_key`, `MAX_KEY_LENGTH`, dataflow references
    and the key checks.
  - `structure.py`: parsing the SDMX-JSON structure and constraint messages.
  - `frames.py`: reading the CSV answers, typing, the wide and tidy shapes.
  - `incremental.py`: the helpers behind `update_csv` / `new_observations`.
- `tests/`: network-mocked pytest suite, one `test_<module>.py` per module,
  plus `test_update_history.py` (the second request of `update_csv`) and
  `test_live.py` (one test marked `live`). `fakes.py` holds the fake
  ABS service and HTTP stubs; `conftest.py` the shared fixtures.
  `tests/fixtures/` holds small ABS answers, trimmed, and two adapted files
  (see its `NOTICE.md`; ABS material is CC BY 4.0).
- `docs/`: Sphinx site (the Docs workflow builds it; the site deploys to
  GitHub Pages, https://hmorao95.github.io/pyabs-client/, from `main`).
- `outputs/`: default destination for CLI extracts (contents gitignored).

Shared plumbing comes from [`wrapkit`](https://github.com/hmorao95/wrapkit),
a PyPI dependency (`wrapkit>=0.11,<0.12`): the client base class
(`wrapkit.client.BaseClient`: the session, `close` and `with`, the
User-Agent, the base URL, the timeout, the throttle and the retries); the
package logger and CLI log handlers; the tidy frame and
polars conversion; the incremental helpers; the file writer, the Fire
helpers and the `main()` runner. Fix shared bugs there, release it to PyPI, then
bump the requirement here.

`ABS` declares its settings as `BaseClient` class attributes (`ABS_LIMIT`,
the throttle key, the 5xx-only `RetryPolicy`, the logger, `ABSError`;
`force_user_agent` stays off, so a caller's session keeps a User-Agent of
its own) and overrides one documented hook, `_check` (gateway blocks and
HTTP errors, leaving a 404 `NoRecordsFound` to `_request`). It exposes no
`cache_dir`, so wrapkit's cache stays off.

What stays here: the period-label parser, dataflow-reference and key
handling (with the 5,000-character check), the SDMX-JSON structure and
constraint parsers, the SDMX-CSV reader (`_columns`, `_typed`), the wide and
tidy reshapes and unit label, the look-back update, the ABS error handling
(gateway 403, 500/504 on big queries, 429) and the CLI.

## Setup

```bash
uv sync
uv run pyabs-client --help
```

No API key is needed, and the test suite needs no network.

## Quality gate (must pass before every commit)

CI runs exactly these; run them locally first:

```bash
uv run ruff check .
uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests         # docstring coverage >= 95%
uv run mypy                                             # strict
uv run ty check
uv run pytest                                           # also checks pyproject == CITATION == README
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html
```

`uv run pytest` also enforces test coverage >= 95% (`fail_under` in
`[tool.coverage.report]`). CI runs the checks on Python 3.12 and the tests on
3.12 and 3.13. The docs build (warnings are errors) runs in
`.github/workflows/docs.yml`; the site deploys to GitHub Pages
(https://hmorao95.github.io/pyabs-client/) from `main`.

`uv run pytest -m live` runs one smoke test against the real API (one
request); CI does not.

Do not weaken the gate to make it pass. Fix the code, or if a rule is genuinely
wrong for a case, add a narrowly-scoped ignore with a comment explaining why.

`uvx pre-commit run --all-files` runs the hooks in `.pre-commit-config.yaml`
(install them once with `uvx pre-commit install`). Besides the file checks,
ruff, codespell, mypy and ty, they check `pyproject.toml`
(validate-pyproject), that `uv.lock` matches it (uv-lock), and the workflows
(zizmor, actionlint, check-github-workflows). mypy and ty run through
`uv run`, at the locked versions; every other hook is pinned to a commit SHA.
Update them with `uvx pre-commit autoupdate --freeze`, then set ruff and
codespell back to the versions in `uv.lock` if it moved them past those.

`.python-version` pins the local environment to Python 3.12, the supported
floor. CI runs the checks there by setting `UV_PYTHON` for the job. Keep that
variable.

## The API, as found

Checked live on 5 December 2026 with about twenty small, sequential
requests.

### Limits and terms

- **No published request rate.** The user guide's troubleshooting page
  (read 2026-12-05) states a 30 s maximum response time (HTTP 504 "Endpoint
  request timed out"), a 10 MB maximum response (HTTP 504 or 500) and a
  5,000-character maximum dataKey (HTTP 400).
- `ABS_LIMIT = RateLimit(requests_per_second=1)` with throttle key
  `data.api.abs.gov.au`, a conservative choice (wrapkit README rule for
  providers without a published number). Keep every request behind it.
  Keep live exploration to a handful of requests; the test suite never
  touches the network.
- Keys over `MAX_KEY_LENGTH` (5,000) are refused client-side. A 500/504 on a
  data path is retried once (`max_retries=1` by default), then raises
  `QueryTooLargeError` with advice to narrow the key or period. There is no
  automatic splitting, by design (see the README). `all` logs a warning.
- No API key since 29 November 2024 (register of interest only).
- The gateway (API Gateway behind CloudFront) answers **403** without a
  User-Agent: "Missing Authentication Token" or a CloudFront "Request
  blocked" HTML page. The client always sends one (and `Accept-Encoding:
  gzip`); `_is_blocked` turns that 403 into `BlockedError`.
- Beta: availability is not guaranteed and the service may change.
- Data: CC BY 4.0 with exceptions (Coat of Arms, ABS logo, trade marks,
  microdata, third-party content, sub-brands and artwork); see the README.

### Endpoints

- **Dataflow list:** `dataflow/ABS` with Accept
  `application/vnd.sdmx.structure+json` (SDMX-JSON 2.0, from Fusion
  Registry): 1,228 dataflows; `detail=allstubs` is 46 kB gzipped. Every
  dataflow belongs to the agency `ABS`, so a bare id needs no lookup.
- **Structure:** `dataflow/ABS/{id}/latest?references=all` (33 kB gzipped
  for CPI) brings the dataflow, its DSD, concept schemes, code lists and two
  "actual" data constraints, `CR_A_{id}` and `CR_B_{id}` (release slots),
  each with `validFrom`, `validTo` once replaced, the `obs_count`
  annotation, codes with data and the time range. `_current_constraint`
  picks the one in force (started, not ended; else the latest to start).
  `validFrom` has no zone; it is read as UTC.
- **Constraints only:** `dataflow/ABS/{id}/latest?references=contentconstraint`
  (3 kB). `contentconstraint/ABS/CR_A_CPI` works too, but cannot tell which
  slot is current. `actualconstraint/...` answers 500 (an HTML page).
- **`availableconstraint/{ABS,ID}/{key}`** works (tested live): an
  autogenerated "Actual" constraint (`agencyID` SDMX, id `CC`) with
  `obs_count`, codes and time range for that key, no `validFrom`.
- **Dimensions:** `dataStructureComponents.dimensionList.dimensions` with
  `position`; code lists and concepts are URNs
  (`urn:...Codelist=ABS:CL_FREQ(1.0.0)`, `...Concept=ABS:CS_COMMON(1.0.0).FREQ`).
  CPI: MEASURE, INDEX, TSEST, REGION, FREQ.
- **Data:** `data/ABS,{id}[,{version}]/{key}`; `all` for everything. Keys
  need exactly one part per dimension.
  - `format=csvfilewithlabels` is SDMX-CSV 2.0 (as at the OECD):
    `STRUCTURE`, `STRUCTURE_ID`, `STRUCTURE_NAME`, `ACTION`, then every
    component followed by its label column.
  - `format=csvfile` (and `format=csv`) is SDMX-CSV 1.0: `DATAFLOW`, then
    the components. Accept `application/vnd.sdmx.data+csv;labels=both` gives
    `CODE: Label` cells, harder to parse; not used.
  - `lastNObservations` works; rows come newest first, so the client sorts.
  - `detail` and `dimensionAtObservation` are not exposed: the flat CSV
    has no observation dimension, and the client always wants observations.

### Errors (plain text bodies)

- **404 `NoRecordsFound`:** nothing matches the key. Empty frame.
- **403 `Not enough key values in query, expecting 5 got 2`:** wrong number
  of key parts. Not a block.
- **404 `Could not find Dataflow and/or DSD related with this data request`:**
  unknown dataflow (data). **404 `No Results Found`:** unknown structure.
- **429:** not seen. Never retried.

## Conventions

- **Docstrings**: Google style with typed `Args:` / `Returns:` / `Raises:`;
  `interrogate` and the ruff `D`/`DOC` rules enforce this.
- **Typing**: `mypy --strict` and `ty` must pass; annotate everything.
- **Exceptions**: assign the message to a `msg` variable, then `raise` (ruff
  `EM`). Service errors are `ABSError` (a `RuntimeError`).
- **HTTP**: every request goes through the single `ABS._request` choke
  point, which sends it with `BaseClient._send` (the throttle, the retries
  and `_check`: gateway blocks, oversized queries and error messages) and
  handles the headers, decoding and "no records" (`missing_ok`). Tests
  mock that method (or put a fake session underneath); never hit the network
  in the default test run.
- **No caching**: never store API answers on disk; do not add a response
  cache. The only memos are in-memory, per client: the dataflow list and the
  structures.
- **Imports**: this package never imports fire directly; wrapkit's CLI helpers
  import it lazily.

## Tests

- Feed the fake service in `tests/fakes.py` (`FakeAbs.request`, which
  routes paths to fixtures and treats unknown data paths as "no records"; it
  ignores `startPeriod`, so assert on the parameters sent) by monkeypatching
  `ABS._request` (the `client` fixture), or pass a `FakeSession`.
- `tests/conftest.py` loads `wrapkit.testing` (`pytest_plugins`); its
  autouse `sleeps` fixture records wrapkit's sleeps (`wrapkit_sleeps`) and
  clears the shared throttle state (`wrapkit_fresh_throttles`), so the
  spacing costs nothing in tests.
- New fixtures: keep them small, credit the ABS and list them in
  `tests/fixtures/NOTICE.md`, saying whether they were trimmed or adapted.
- CLI tests drive fire directly: `fire.Fire(cli._Cli, command=[...])`.
- Add tests for every new behavior; keep coverage healthy.

## Citation and data terms

Keep `CITATION.cff` and the README citation in step with each release (the
author e-mail is the GitHub no-reply address), and keep the README "Data and
terms" section true: the MIT License covers the code only, the ABS's CC BY 4.0
terms and credit line are stated, and nothing that the ABS's terms forbid
redistributing is committed or shipped in the package.

## Writing for human readers

- Code comments, docstrings, docs, changelog entries, commit messages and PR
  descriptions are read later by someone who was not in the session that
  wrote them. Write for that person.
- Describe the final code and what you verified, not what you tried. Start
  with the behaviour a user sees, or the problem being fixed, then the
  implementation. Name functions, files and parameters as they are spelled
  in the code.
- Leave out rejected approaches, intermediate edits, the tools and local
  commands you used, branch or draft status and the history of the session,
  unless the reader needs them to understand the change.
- A PR description says what changed and why. It does not list the checks CI
  runs; it does mention what a reviewer cannot see from CI, such as a run
  against the live service or a decision about the data terms.
- Keep existing comments that are still useful; change them only when the
  change makes them wrong.
- Before you finish, reread each text you changed as a reader who has none of
  the session's context.

## Code review

- Review thoroughly: report bugs, regressions, missing or weak tests, unclear
  code, needless complexity and anything that departs from this guide.
- Number the findings and order them from most to least severe. Give the file
  and line for each, and say whether it blocks the merge.
- Review the change itself: leave pre-existing problems in code it does not
  touch out of the review, and do not hold human authors to rules meant only
  for agents (committing as the repo owner, for example).

## Git and releases

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), open a PR, and squash-merge
  once CI is green.
- **Commit as the repo owner.** Do not skip hooks or bypass signing.
- **Releasing** (SemVer):
  1. Move the `[Unreleased]` changelog items under a new version.
  2. Bump the version in `pyproject.toml`, `CITATION.cff`, `__version__` in
     `src/pyabs/__init__.py`, the README citation and `uv.lock` (`uv lock`).
  3. Commit, push and wait for CI.
  4. Run `git tag -a vX.Y.Z` and `gh release create vX.Y.Z`.
- A published GitHub release publishes to PyPI as `pyabs-client`:
  `.github/workflows/publish.yml` (uv build + `uv publish` via PyPI Trusted
  Publishing, no token) runs on `release: published`, from the release tag, and
  first checks that the tag, `pyproject`, `CITATION` and `__version__` versions
  agree. It needs the `pypi` environment and the PyPI trusted publisher.

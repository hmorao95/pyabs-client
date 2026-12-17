"""
The client for the Australian Bureau of Statistics (ABS) Data API.

The ABS publishes its statistics (prices, labour force, national accounts,
population, trade and some 1,200 other datasets) through the ABS Data API, a
beta SDMX 2.1 REST web service at ``https://data.api.abs.gov.au/rest``. Data
are grouped in dataflows owned by the agency ``ABS`` (``CPI`` is the
Consumer Price Index), each series is addressed by a dot-separated key with
one code per dimension of the dataflow's data structure (``1.10001.10.50.Q``
is the all-groups CPI for Australia, quarterly), and structure queries
describe the dimensions and their code lists. No key is needed.

This module hides that behind a small, typed client. :class:`ABS`:

  * lists the dataflows (:meth:`~ABS.dataflows`), a dataflow's dimensions
    (:meth:`~ABS.dimensions`) and the codes of a dimension or attribute
    (:meth:`~ABS.codes`), by default only the codes that have data,
  * builds series keys from a mapping of dimension values
    (:meth:`~ABS.build_key`), checking every code,
  * fetches data into a typed long DataFrame, one row per series and
    observation with every code's label and every attribute
    (:meth:`~ABS.data`), or a wide one (``wide=True``), or the tidy long
    shape shared with the other wrappers (``tidy=True``),
  * tells when a dataflow was last updated and what a key holds
    (:meth:`~ABS.last_updated`, :meth:`~ABS.availability`),
  * writes CSV/Excel/Parquet/JSON and keeps a CSV current by re-fetching a
    look-back window and upserting (:meth:`~ABS.update_csv`),
  * keeps to one request a second, refuses keys over the API's 5,000
    characters and stores nothing on disk unless you export it.

This module is the only one that makes HTTP requests. Periods, keys, the
structure messages, the data frames and the incremental helpers live in
:mod:`pyabs.periods`, :mod:`pyabs.keys`, :mod:`pyabs.structure`,
:mod:`pyabs.frames` and :mod:`pyabs.incremental`; the command line is in
:mod:`pyabs.cli`.

Data source (no API key needed):
    https://www.abs.gov.au/about/data-services/application-programming-interfaces-apis/data-api-user-guide

Example:
    >>> from pyabs import ABS
    >>> abs_ = ABS()
    >>> abs_.data("CPI", "1.10001.10.50.Q", start="2024-Q1")
    >>> abs_.data("CPI", {"measure": "1", "index": "10001", "region": ["50", "1"]})
    >>> abs_.last_updated("CPI")

Command line:
    pyabs-client dataflows --search "price index"
    pyabs-client data CPI 1.10001.10.50.Q --start 2024-Q1 --out cpi.csv
    pyabs-client update-csv cpi.csv CPI 1.10001.10.50.Q --tidy
"""

from __future__ import annotations

import json  # Structure messages are SDMX-JSON.
import numbers  # Accepts numpy integers where ints are.
from collections.abc import Mapping  # Keys and code lists.
from pathlib import Path  # Cross-platform paths for the outputs.
from typing import TYPE_CHECKING, Any, Literal, overload, override

import pandas as pd  # The tabular data type returned throughout.
from wrapkit.client import BaseClient
from wrapkit.frames import as_polars as _to_polars
from wrapkit.http import RateLimit, RetryPolicy
from wrapkit.incremental import read_existing, select_new
from wrapkit.io import write_frame
from wrapkit.log import package_logger

from pyabs.exceptions import ABSError, BlockedError, QueryTooLargeError
from pyabs.frames import _to_tidy, _to_wide, _typed
from pyabs.incremental import (
    _LOOKBACK_DAYS,
    _apply_update,
    _checked,
    _key_value,
    _lookback_start,
    _no_wide,
    _numeric,
)
from pyabs.keys import _AGENCY, _check_length, _Flow, _flow, _key_text, build_key
from pyabs.periods import _bound, _period_after, parse_period
from pyabs.structure import (
    _availability,
    _check_codes,
    _concept_name,
    _current_constraint,
    _find_component,
    _json,
    _parse_dataflows,
    _parse_structure,
)

if TYPE_CHECKING:
    import datetime as dt
    from collections.abc import Sequence

    import polars as pl
    import requests
    from wrapkit.io import FrameFormat

    from pyabs.keys import KeySpec
    from pyabs.models import Availability, _Structure


# Package name, also the logger name.
_PACKAGE = "pyabs"

# Distribution name, for the polars install hint.
_DIST = "pyabs-client"

#: Root of the ABS Data API (beta).
BASE_URL = "https://data.api.abs.gov.au/rest"

# The user guide's troubleshooting page, where the API's limits are stated.
_TROUBLESHOOTING_PAGE = (
    "https://www.abs.gov.au/about/data-services/application-programming-interfaces-apis/"
    "data-api-user-guide/troubleshooting"
)

#: The request limit this client keeps to. The ABS publishes no request
#: rate, only a 30-second response time, a 10 MB answer and a 5,000-character
#: key, so the client picks a conservative one request a second. Every
#: client in the process shares it.
ABS_LIMIT = RateLimit(
    requests_per_second=1,
    source=(
        "no published rate; ABS Data API user guide troubleshooting page "
        "states 30 s / 10 MB / 5,000-char limits (read 2026-12-05); "
        "conservative choice"
    ),
)

# Throttle key: every client in the process shares one request budget.
_THROTTLE_KEY = "data.api.abs.gov.au"

# Accept header of structure queries (SDMX-JSON 2.0).
_STRUCTURE_JSON = "application/vnd.sdmx.structure+json"

# Retries: server errors and dropped connections only. A 429 (not seen) would
# mean the service wants fewer requests: retrying would not help. The
# constructor's ``max_retries`` sets the count.
_RETRY_POLICY = RetryPolicy(statuses=frozenset({500, 502, 503, 504}))

# The body of a 404 that means "the query matched nothing".
_NO_RECORDS = "NoRecordsFound"

# What the client advises when the gateway gives up on a data query.
_TOO_LARGE_ADVICE = (
    "The ABS Data API stops a query after 30 seconds (HTTP 504 'Endpoint "
    "request timed out') and refuses answers over 10 MB (HTTP 504 or 500). "
    "Narrow the key (fewer codes, fewer wildcards; 'all' asks for the whole "
    "dataflow) or the period (start/end), and fetch the rest in further "
    f"calls. See {_TROUBLESHOOTING_PAGE}"
)

# The package logger. As a library it only emits records; the NullHandler keeps
# them silent until an application (or the CLI) attaches a handler.
_log = package_logger(_PACKAGE)


def _error_text(resp: requests.Response) -> str:
    """
    Extract a short error message from an ABS error answer.

    The service answers errors in plain text (``NoRecordsFound``, ``Not
    enough key values in query, expecting 5 got 2``); the gateway in JSON
    (``{"message": "Endpoint request timed out"}``) or as an HTML page.

    Args:
        resp (requests.Response): The failed answer.

    Returns:
        str: The message.
    """
    text = resp.content.decode("utf-8-sig", errors="replace").strip()
    if text.startswith("{"):
        try:
            body = json.loads(text)
        except ValueError:
            body = None
        if isinstance(body, dict) and body.get("message"):
            return str(body["message"])[:300]
    if text.startswith("<"):
        return f"{resp.reason or 'error'} (an HTML error page)"
    return text[:300] or resp.reason or "no details"


def _no_records(resp: requests.Response) -> bool:
    """
    Tell whether an answer is the service's "the query matched nothing".

    Args:
        resp (requests.Response): An answer.

    Returns:
        bool: True for a 404 whose message starts with ``NoRecordsFound``.
    """
    return resp.status_code == 404 and _error_text(resp).startswith(_NO_RECORDS)  # ruff: ignore[magic-value-comparison] - HTTP 404


def _http_error(resp: requests.Response, path: str) -> ABSError:
    """
    Build the error of a refused request, with advice where it helps.

    Args:
        resp (requests.Response): The failed answer.
        path (str): The path requested.

    Returns:
        ABSError: :class:`QueryTooLargeError` for a data query that timed out
        or was too large (HTTP 500 or 504), otherwise :class:`ABSError`.
    """
    msg = f"ABS API error (HTTP {resp.status_code}) for {path}: {_error_text(resp)}"
    if resp.status_code in {500, 504} and path.startswith("data/"):
        return QueryTooLargeError(f"{msg}. {_TOO_LARGE_ADVICE}")
    if resp.status_code == 429:  # ruff: ignore[magic-value-comparison] - HTTP 429
        msg += ". The ABS asks for fewer requests; wait before trying again."
    return ABSError(msg)


def _is_blocked(resp: requests.Response) -> bool:
    """
    Tell whether the API gateway refused a request before the service saw it.

    Args:
        resp (requests.Response): An answer.

    Returns:
        bool: True for a 403 that is the gateway's ("Missing Authentication
        Token", or the content-delivery network's HTML "Request blocked"
        page), not the service's own plain-text reason.
    """
    if resp.status_code != 403:  # ruff: ignore[magic-value-comparison] - HTTP 403
        return False
    head = resp.content[:4000].decode("utf-8", errors="replace")
    return "Missing Authentication Token" in head or head.lstrip().startswith("<")


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
class ABS(BaseClient):
    """
    Client for the ABS Data API (beta).

    One instance lists dataflows, describes their dimensions and codes, builds
    series keys and pulls data into typed DataFrames. Network access and
    retries are handled internally; every call goes to the service and no
    answer is stored on disk. No API key is needed.

    The ABS publishes no request rate, so the client sends at most one
    request a second (:data:`ABS_LIMIT`). The API stops a query after 30
    seconds and refuses answers over 10 MB: a data query that hits either
    raises :class:`QueryTooLargeError`, asking for a narrower key or period.

    The session (closed by :meth:`close` or a ``with`` block when the client
    created it), the User-Agent, the timeout, the throttle and the retries
    come from :class:`wrapkit.client.BaseClient`.

    Args:
        timeout (float): Per-request timeout in seconds.
        requests_per_second (float | None): Rate of network requests.
            ``None`` or ``0`` means :data:`ABS_LIMIT`, one a second; a slower
            rate is allowed, a faster one raises :class:`RateLimitError`. It
            cannot be turned off. Every client in the process shares one
            budget.
        max_retries (int): Retries after a 5xx answer or a dropped
            connection, with exponential back-off (each retry also waits its
            turn under the limit). One by default: a query that timed out
            will likely time out again.
        session (requests.Session | None): Optional pre-configured session.
    """

    distribution = _DIST
    project_url = "https://github.com/hmorao95/pyabs-client"
    default_base_url = BASE_URL
    default_timeout = 60.0
    rate_limit = ABS_LIMIT
    throttle_key = _THROTTLE_KEY
    retry_policy = _RETRY_POLICY
    logger = _log
    error_class = ABSError
    # The API gateway refuses requests without a User-Agent (HTTP 403). The
    # client's is sent unless a caller's session has one of its own
    # (force_user_agent stays False).

    def __init__(
        self,
        timeout: float = 60.0,
        requests_per_second: float | None = None,
        max_retries: int = 1,
        session: requests.Session | None = None,
    ) -> None:
        """
        Initialise the client; performs no network access.

        Args:
            timeout (float): Per-request timeout in seconds.
            requests_per_second (float | None): Rate of network requests;
                ``None`` or ``0`` for :data:`ABS_LIMIT`. A faster rate raises
                :class:`RateLimitError` (from the throttle).
            max_retries (int): Retries for 5xx answers and transport errors.
            session (requests.Session | None): Optional pre-built HTTP session.
        """
        super().__init__(
            timeout=timeout,
            requests_per_second=requests_per_second,
            max_retries=max_retries,
            session=session,
        )
        # Per-client, in-memory memos of the dataflow list and structure
        # messages (reference metadata); nothing is written to disk.
        self._flows: pd.DataFrame | None = None
        self._structures: dict[tuple[str, str, str | None], _Structure] = {}

    # ------------------------------------------------------------------ #
    # HTTP
    # ------------------------------------------------------------------ #
    @override
    def _check(self, resp: requests.Response, label: str) -> None:
        """
        Raise for a gateway block or an HTTP error, except "no records".

        A 404 ``NoRecordsFound`` means that the query matched nothing;
        :meth:`_request` decides whether that is an error.

        Args:
            resp (requests.Response): The answer.
            label (str): The path requested.

        Raises:
            BlockedError: If the API gateway refused the request.
            ABSError: For another error status (:class:`QueryTooLargeError`
                for a data query that timed out or was too large).
        """  # ruff: ignore[docstring-extraneous-exception] - built by _http_error
        if _is_blocked(resp):
            msg = (
                f"The ABS API gateway refused {label} (HTTP 403: "
                f"{_error_text(resp)}). It refuses requests without a "
                "User-Agent header and paths it does not serve; check the "
                "session's headers and the path."
            )
            raise BlockedError(msg)
        if resp.status_code >= 400 and not _no_records(resp):  # ruff: ignore[magic-value-comparison] - HTTP error statuses
            error = _http_error(resp, label)
            raise error

    def _request(
        self,
        path: str,
        params: Sequence[tuple[str, str]] = (),
        *,
        missing_ok: bool = False,
        structure: bool = False,
    ) -> str:
        """
        Perform one GET below :data:`BASE_URL` and return the body as text.

        Waits its turn under :data:`ABS_LIMIT`, calls the service (retrying
        5xx answers and dropped connections) and turns an HTTP error into a
        short message (:meth:`_check`). Nothing is stored on disk.

        Args:
            path (str): Path below the base URL, e.g. ``"dataflow/ABS"``.
            params (Sequence[tuple[str, str]]): Query parameters.
            missing_ok (bool): Answer ``""`` when the service says no data
                matched (a 404 ``NoRecordsFound``), instead of raising.
            structure (bool): Ask for an SDMX-JSON structure message.

        Returns:
            str: The body.

        Raises:
            ABSError: If the service answers "no records" and ``missing_ok``
                is off (a gateway block raises :class:`BlockedError`, a data
                query that timed out or was too large
                :class:`QueryTooLargeError`, from :meth:`_check`).
        """  # ruff: ignore[docstring-extraneous-exception] - built by _http_error
        headers = {"Accept-Encoding": "gzip"}
        if structure:
            headers["Accept"] = _STRUCTURE_JSON
        resp = self._send("GET", path, params=list(params), headers=headers, label=path)
        if resp.status_code >= 400:  # ruff: ignore[magic-value-comparison] - HTTP error statuses
            # Only a 404 NoRecordsFound gets past _check.
            if missing_ok:
                _log.debug("No records for %s", path)
                return ""
            error = _http_error(resp, path)
            raise error
        return resp.content.decode("utf-8-sig", errors="replace")

    # ------------------------------------------------------------------ #
    # Browsing
    # ------------------------------------------------------------------ #
    def dataflows(self, search: str | None = None) -> pd.DataFrame:
        """
        List the dataflows of the ABS Data API.

        The list (about 1,200 dataflows) is fetched once per client.

        Args:
            search (str | None): Keep the dataflows whose agency, id or name
                contains this text, ignoring case.

        Returns:
            pd.DataFrame: Columns ``[agency, flow, version, name]``.
        """
        if self._flows is None:
            text = self._request(
                f"dataflow/{_AGENCY}", [("detail", "allstubs")], structure=True
            )
            self._flows = _parse_dataflows(text)
        flows = self._flows
        if search:
            needle = search.strip().lower()
            text_cols = flows["agency"] + " " + flows["flow"] + " " + flows["name"]
            flows = flows[
                text_cols.str.lower().str.contains(needle, regex=False).to_numpy()
            ]
        return flows.reset_index(drop=True)

    def _structure(self, flow: str | _Flow) -> _Structure:
        """
        Fetch (once per client) a dataflow's structure with its references.

        One request brings the data structure, the concept names, the code
        lists and the "actual" content constraints (the codes with data).

        Args:
            flow (str | _Flow): The dataflow.

        Returns:
            _Structure: The parsed structure.
        """
        ref = flow if isinstance(flow, _Flow) else _flow(flow)
        memo = (ref.agency, ref.id, ref.version)
        if memo not in self._structures:
            text = self._request(
                f"dataflow/{ref.structure_path()}",
                [("references", "all")],
                structure=True,
            )
            self._structures[memo] = _parse_structure(text, ref)
        return self._structures[memo]

    def dimensions(self, flow: str) -> pd.DataFrame:
        """
        Describe a dataflow's key: its dimensions in order.

        Args:
            flow (str): The dataflow, ``CPI`` or ``ABS,CPI``.

        Returns:
            pd.DataFrame: Columns ``[position, dimension, name, codelist,
            codes, with_data]``: the dimension id, its concept name, its code
            list, the number of codes in the list and the number of them that
            have data in this dataflow (``<NA>`` when the ABS sends no
            availability).
        """
        spec = self._structure(flow)
        avail = spec.availability.codes if spec.availability else None
        frame = pd.DataFrame(
            [
                {
                    "position": d.position,
                    "dimension": d.id,
                    "name": _concept_name(spec, d),
                    "codelist": d.codelist[1] if d.codelist else None,
                    "codes": len(spec.codelists.get(d.codelist, {})) if d.codelist else 0,
                    "with_data": len(avail.get(d.id, ())) if avail is not None else None,
                }
                for d in spec.dimensions
            ],
            columns=["position", "dimension", "name", "codelist", "codes", "with_data"],
        )  # fmt: skip
        frame["with_data"] = frame["with_data"].astype("Int64")
        return frame

    def codes(
        self,
        flow: str,
        dimension: str,
        search: str | None = None,
        *,
        with_data: bool = True,
    ) -> pd.DataFrame:
        """
        List the codes of a dimension (or a coded attribute such as ``UNIT_MEASURE``).

        Args:
            flow (str): The dataflow.
            dimension (str): A dimension or attribute id, ignoring case.
            search (str | None): Keep the codes whose code or name contains
                this text, ignoring case.
            with_data (bool): Keep only the codes that have data in this
                dataflow (code lists can hold codes a dataflow does not use).
                Attributes, and dataflows without availability, list every
                code.

        Returns:
            pd.DataFrame: Columns ``[code, name]``.

        Raises:
            ValueError: If the dataflow has no such dimension or attribute, or
                it is not coded.
        """
        spec = self._structure(flow)
        found = _find_component(spec, dimension)
        if found.codelist is None:
            msg = f"{spec.flow.id}'s {found.id} is free text, without a code list."
            raise ValueError(msg)
        listing = spec.codelists.get(found.codelist, {})
        frame = pd.DataFrame(list(listing.items()), columns=["code", "name"])
        avail = spec.availability.codes.get(found.id) if spec.availability else None
        if with_data and avail is not None:
            frame = frame[frame["code"].isin(avail).to_numpy()]
        if search:
            needle = search.strip().lower()
            text = frame["code"].str.lower() + " " + frame["name"].str.lower()
            frame = frame[text.str.contains(needle, regex=False).to_numpy()]
        return frame.reset_index(drop=True)

    def build_key(self, flow: str, values: Mapping[str, Any] | None = None) -> str:
        """
        Build a series key for a dataflow from dimension values.

        Reads the dimension order from the dataflow's structure (one request,
        then remembered) and checks every code against the dimension's code
        list; see :func:`build_key`.

        Args:
            flow (str): The dataflow.
            values (Mapping[str, Any] | None): Dimension id (any case) to a
                code, ``+``-joined codes, a list of codes or ``None``; missing
                dimensions are wildcards.

        Returns:
            str: The key, such as ``1.10001..50+1.``.
        """
        spec = self._structure(flow)
        key = build_key([d.id for d in spec.dimensions], values or {})
        _check_codes(spec, key)
        return _check_length(key)

    def _target(self, flow: str, key: KeySpec) -> tuple[_Flow, str]:
        """
        Resolve a dataflow and a key argument.

        The structure is fetched only for a mapping of dimension values.

        Args:
            flow (str): The dataflow.
            key (KeySpec): A key string, a mapping or ``None``.

        Returns:
            tuple[_Flow, str]: The dataflow and the key.
        """
        ref = _flow(flow)
        if isinstance(key, Mapping):
            return ref, self.build_key(flow, key)
        text = _key_text(key) if key is not None else "all"
        if text == "all":
            _log.warning(
                "%s: asking for every series ('all'); on a large dataflow this "
                "can pass the API's 30 s or 10 MB limit. Narrow the key or the "
                "period if it fails.",
                ref.id,
            )
        return ref, _check_length(text)

    # ------------------------------------------------------------------ #
    # Availability
    # ------------------------------------------------------------------ #
    def availability(self, flow: str, key: KeySpec = None) -> Availability:
        """
        Ask what a dataflow, or a key of it, holds.

        Without a key: one small request for the dataflow's "actual" content
        constraints, never remembered; the one in force gives the update
        time (``validFrom``), observation count, period range and codes with
        data. With a key: one ``availableconstraint`` request, which the
        service computes for that key; it has no update time.

        Args:
            flow (str): The dataflow.
            key (KeySpec): A key string or mapping, or ``None`` for the whole
                dataflow.

        Returns:
            Availability: Update time (UTC, or ``None`` for a key),
            observation count, first and last period, and the codes with data
            per dimension.

        Raises:
            ABSError: If the ABS sends no availability.
        """
        ref = _flow(flow)
        if key is None:
            text = self._request(
                f"dataflow/{ref.structure_path()}",
                [("references", "contentconstraint")],
                structure=True,
            )
        else:
            ref, text_key = self._target(flow, key)
            text = self._request(
                f"availableconstraint/{ref.data_ref()}/{text_key}", structure=True
            )
        found = _current_constraint(_json(text))
        if found is None:
            msg = f"The ABS sent no availability for {ref.text()}."
            raise ABSError(msg)
        avail = _availability(found)
        return avail._replace(updated=None) if key is not None else avail

    def last_updated(self, flow: str) -> pd.Timestamp | None:
        """
        Return when a dataflow's data last changed.

        Compare it with the time of your last download and skip the download
        when nothing changed (see :meth:`availability`).

        Args:
            flow (str): The dataflow.

        Returns:
            pd.Timestamp | None: The update time (UTC), or ``None`` when the
            ABS gives none.
        """
        return self.availability(flow).updated

    # ------------------------------------------------------------------ #
    # Data
    # ------------------------------------------------------------------ #
    def _fetch_long(
        self,
        flow: str,
        key: KeySpec = None,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        first_n: int | None = None,
        last_n: int | None = None,
        labels: bool = True,
    ) -> pd.DataFrame:
        """
        Run one data query and return the typed long frame.

        Args:
            flow (str): The dataflow.
            key (KeySpec): The series key.
            start (str | dt.date | None): Inclusive first period.
            end (str | dt.date | None): Inclusive last period.
            first_n (int | None): At most this many observations per series,
                from the first.
            last_n (int | None): At most this many observations per series,
                from the latest.
            labels (bool): Ask for the labels of the codes as well.

        Returns:
            pd.DataFrame: The rows.

        Raises:
            ValueError: For a bad bound, a start after the end or a bad count.
        """
        lo, hi = _bound(start, "start"), _bound(end, "end")
        # The end covers its whole period: 2024-07 to 2024 is a valid range.
        if lo and hi and parse_period(lo) >= _period_after(hi):
            msg = f"start={start!r} is after end={end!r}."
            raise ValueError(msg)
        firsts, lasts = _count(first_n, "first_n"), _count(last_n, "last_n")
        ref, text_key = self._target(flow, key)
        params = [("format", "csvfilewithlabels" if labels else "csvfile")]
        for name, value in (
            ("startPeriod", lo),
            ("endPeriod", hi),
            ("firstNObservations", firsts),
            ("lastNObservations", lasts),
        ):
            if value is not None:
                params.append((name, value))
        body = self._request(
            f"data/{ref.data_ref()}/{text_key}", params, missing_ok=True
        )
        frame, _ = _typed(body)
        _log.info("%s/%s: fetched %d rows", ref.id, text_key, len(frame))
        return frame

    @overload
    def data(
        self,
        flow: str,
        key: KeySpec = ...,
        start: str | dt.date | None = ...,
        end: str | dt.date | None = ...,
        *,
        first_n: int | None = ...,
        last_n: int | None = ...,
        labels: bool = ...,
        wide: bool = ...,
        tidy: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def data(
        self,
        flow: str,
        key: KeySpec = ...,
        start: str | dt.date | None = ...,
        end: str | dt.date | None = ...,
        *,
        first_n: int | None = ...,
        last_n: int | None = ...,
        labels: bool = ...,
        wide: bool = ...,
        tidy: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def data(
        self,
        flow: str,
        key: KeySpec = None,
        start: str | dt.date | None = None,
        end: str | dt.date | None = None,
        *,
        first_n: int | None = None,
        last_n: int | None = None,
        labels: bool = True,
        wide: bool = False,
        tidy: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """
        Fetch data of a dataflow into a DataFrame.

        The default (long) frame has one row per series and observation:
        ``key`` (the dimension codes joined by dots, ``1.10001.10.50.Q``),
        each dimension's code and its label (``region``, ``region_label``,
        ...), the raw ``time_period`` label, ``date`` (the first day of the
        period), ``obs_value`` (float) and each attribute's code and label
        (``unit_measure``, ``obs_status``, ``base_period``, ...), all as text
        under the ABS's ids in lower case. Rows are sorted by key, then date.

        ``wide=True`` pivots to ``date`` plus one column per series key;
        ``tidy=True`` returns the long shape shared with the other wrappers:
        ``date``, the key's dimensions, ``value`` and ``unit``
        (``UNIT_MEASURE`` with ``UNIT_MULT`` folded in: ``AUD millions``).

        A query that matches nothing returns an empty frame. Both period
        bounds are inclusive; a coarser label covers its whole period
        (``end="2024"`` includes 2024-Q4 and 2024-12).

        Each call is one request; a mapping key adds one structure request
        the first time a client sees the dataflow. The API stops a query
        after 30 seconds and refuses answers over 10 MB; such a query raises
        :class:`QueryTooLargeError`. Keep keys narrow: ``all`` (or no key)
        asks for the whole dataflow and can time out.

        Args:
            flow (str): The dataflow: ``CPI`` (the agency is ``ABS``),
                ``ABS,CPI`` or ``ABS,CPI,2.0.0`` (a pinned version).
            key (KeySpec): A key string (``1.10001.10.50+1.Q``; empty parts
                are wildcards, ``+`` joins alternatives; at most 5,000
                characters), a mapping of dimension values (``{"measure":
                "1", "region": ["50", "1"]}``, checked against the code lists)
                or ``None`` for every series of the dataflow.
            start (str | dt.date | None): Inclusive first period.
            end (str | dt.date | None): Inclusive last period.
            first_n (int | None): At most this many observations per series,
                counting from the first.
            last_n (int | None): At most this many observations per series,
                counting back from the latest.
            labels (bool): Include the label columns; ``False`` asks for the
                codes only (a smaller answer).
            wide (bool): Return one column per series.
            tidy (bool): Return the tidy long shape.
            as_polars (bool): Return a polars DataFrame (needs the ``polars``
                extra).

        A bad argument raises ``ValueError``; an error answer from the service
        raises :class:`ABSError`.

        Returns:
            pd.DataFrame | pl.DataFrame: The observations.

        Raises:
            ValueError: If both ``wide`` and ``tidy`` are asked for.
        """
        if wide and tidy:
            msg = "Pick one of wide=True and tidy=True."
            raise ValueError(msg)
        frame = self._fetch_long(
            flow, key, start, end, first_n=first_n, last_n=last_n, labels=labels
        )
        if tidy:
            frame = _to_tidy(frame)
        elif wide:
            frame = _to_wide(frame)
        return _to_polars(frame, _DIST) if as_polars else frame

    def _fetch(
        self, flow: str, key: KeySpec, kwargs: Mapping[str, Any]
    ) -> pd.DataFrame:
        """
        Run :meth:`data` for a pandas result, ignoring ``as_polars``.

        Args:
            flow (str): The dataflow.
            key (KeySpec): The key.
            kwargs (Mapping[str, Any]): Further :meth:`data` arguments.

        Returns:
            pd.DataFrame: The rows.
        """
        options = {k: v for k, v in kwargs.items() if k != "as_polars"}
        return self.data(flow, key, **options, as_polars=False)

    # ------------------------------------------------------------------ #
    # Export
    # ------------------------------------------------------------------ #
    def _write(
        self,
        path: str | Path,
        fmt: FrameFormat,
        flow: str,
        key: KeySpec,
        kwargs: Mapping[str, Any],
    ) -> Path:
        """
        Fetch with :meth:`data` and write the result.

        Args:
            path (str | Path): Destination.
            fmt (FrameFormat): Output format.
            flow (str): The dataflow.
            key (KeySpec): The key.
            kwargs (Mapping[str, Any]): Further :meth:`data` arguments.

        Returns:
            Path: The path written.
        """
        frame = self._fetch(flow, key, kwargs)
        written = write_frame(frame, path, fmt)
        _log.info("Wrote %d rows to %s", len(frame), written)
        return written

    def to_csv(
        self, path: str | Path, flow: str, key: KeySpec = None, **kwargs: Any
    ) -> Path:
        """
        Fetch with :meth:`data` and write a CSV.

        Args:
            path (str | Path): Destination ``.csv`` path.
            flow (str): The dataflow.
            key (KeySpec): The key.
            **kwargs (Any): Further :meth:`data` arguments.

        Returns:
            Path: The path written.
        """
        return self._write(path, "csv", flow, key, kwargs)

    def to_excel(
        self, path: str | Path, flow: str, key: KeySpec = None, **kwargs: Any
    ) -> Path:
        """
        Fetch with :meth:`data` and write an Excel workbook (sheet ``data``).

        Args:
            path (str | Path): Destination ``.xlsx`` path.
            flow (str): The dataflow.
            key (KeySpec): The key.
            **kwargs (Any): Further :meth:`data` arguments.

        Returns:
            Path: The path written.
        """
        return self._write(path, "excel", flow, key, kwargs)

    def to_parquet(
        self, path: str | Path, flow: str, key: KeySpec = None, **kwargs: Any
    ) -> Path:
        """
        Fetch with :meth:`data` and write a Parquet file.

        Args:
            path (str | Path): Destination ``.parquet`` path.
            flow (str): The dataflow.
            key (KeySpec): The key.
            **kwargs (Any): Further :meth:`data` arguments.

        Returns:
            Path: The path written.
        """
        return self._write(path, "parquet", flow, key, kwargs)

    def to_json(
        self, path: str | Path, flow: str, key: KeySpec = None, **kwargs: Any
    ) -> Path:
        """
        Fetch with :meth:`data` and write JSON records (ISO dates).

        Args:
            path (str | Path): Destination ``.json`` path.
            flow (str): The dataflow.
            key (KeySpec): The key.
            **kwargs (Any): Further :meth:`data` arguments.

        Returns:
            Path: The path written.
        """
        return self._write(path, "json", flow, key, kwargs)

    # ------------------------------------------------------------------ #
    # Incremental update
    # ------------------------------------------------------------------ #
    def new_observations(
        self,
        existing: pd.DataFrame | str | Path,
        flow: str,
        key: KeySpec = None,
        *,
        include_revisions: bool = True,
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Fetch only the observations missing from an already-extracted set.

        The file-free building block behind :meth:`update_csv`: it fetches with
        :meth:`data` and returns the rows whose key (series key and date; in
        the tidy shape the dimensions and date) is not in ``existing``, plus,
        with ``include_revisions``, rows whose values have since changed. Pass
        ``start`` to limit the fetch.

        Args:
            existing (pd.DataFrame | str | Path): The prior extract (long or
                tidy), or a path to its CSV (a missing file counts as empty).
            flow (str): The dataflow.
            key (KeySpec): The key.
            include_revisions (bool): Also return revised rows.
            **kwargs (Any): Further :meth:`data` arguments (``start``,
                ``tidy``, ...); not ``wide``.

        Returns:
            pd.DataFrame: The new (and revised) rows.
        """
        tidy = bool(kwargs.get("tidy"))
        _no_wide(kwargs)
        fresh = self._fetch(flow, key, kwargs)
        if fresh.empty:
            return fresh
        keys, values = _key_value(fresh, tidy=tidy)
        prior = read_existing(existing, fresh, _numeric(values))
        if len(prior.columns):  # an empty DataFrame() means nothing stored yet
            source = (
                "The existing extract"
                if isinstance(existing, pd.DataFrame)
                else existing
            )
            _checked(prior, source, tidy=tidy)
        new = select_new(
            fresh, prior, keys, values, include_revisions=include_revisions
        )
        _log.info("%s: %d new/revised rows versus the existing extract", flow, len(new))
        return new

    def update_csv(
        self,
        path: str | Path,
        flow: str,
        key: KeySpec = None,
        *,
        lookback_days: int = _LOOKBACK_DAYS,
        **kwargs: Any,
    ) -> pd.DataFrame:
        """
        Incrementally update a CSV with new and revised observations.

        On the first run the full extract is written. Later runs re-fetch a
        look-back window: from ``lookback_days`` (730 by default) before the
        earliest of the series' last stored dates. The rows are upserted on
        the key (series key and date; in the tidy shape the dimensions and
        date): new rows are appended, changed values overwrite stale ones,
        and stored history is kept. An unchanged file is left untouched. An
        explicit ``start`` replaces the look-back. Use the same key and
        filters on every run.

        Each run is one data request. To save it when nothing changed, check
        :meth:`last_updated` first.

        Args:
            path (str | Path): CSV to create or update in place.
            flow (str): The dataflow.
            key (KeySpec): The key.
            lookback_days (int): Days re-fetched before the earliest of the
                series' last stored dates.
            **kwargs (Any): Further :meth:`data` arguments (``start``,
                ``end``, ``tidy``, ``labels``, ...); not ``wide``.

        Returns:
            pd.DataFrame: The rows newly added or revised; empty when the file
            was already up to date.
        """
        path = Path(path)
        tidy = bool(kwargs.get("tidy"))
        _no_wide(kwargs)
        options = {k: v for k, v in kwargs.items() if k not in {"tidy", "as_polars"}}
        stored = path.exists() and path.stat().st_size > 0
        if stored and options.get("start") is None:
            options["start"] = _lookback_start(path, lookback_days, tidy=tidy)
        long = self.data(flow, key, **options)
        fresh = _to_tidy(long) if tidy else long
        if not stored:
            if fresh.empty:
                _log.info("Nothing to write to %s", path)
                return fresh
            write_frame(fresh, path, "csv")
            _log.info("Created %s with %d rows", path, len(fresh))
            return fresh
        return _apply_update(path, fresh, tidy=tidy)


def _count(value: int | None, name: str) -> str | None:
    """
    Check an observation count.

    Args:
        value (int | None): The count.
        name (str): The argument name.

    Returns:
        str | None: The count as text, or ``None``.

    Raises:
        ValueError: If the count is not a positive whole number.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Integral) or value < 1:
        msg = f"{name} must be a positive whole number, got {value!r}."
        raise ValueError(msg)
    return str(int(value))

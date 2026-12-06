"""Unit tests for :mod:`pyabs`.

The tests never touch the network: a small in-memory ABS service answers the
client with SDMX-JSON structure messages and SDMX-CSV answers trimmed from
the live service (``tests/fixtures``, see its ``NOTICE.md``). It is fed to
the client by monkeypatching :meth:`ABS._request` (the single HTTP choke
point), or a fake ``requests.Session`` is put underneath it.
"""

from __future__ import annotations

import builtins
import datetime as dt
import json
import logging
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import fire
import numpy as np
import pandas as pd
import polars as pl
import pytest
import requests

from pyabs import (
    ABS,
    ABS_LIMIT,
    BASE_URL,
    MAX_KEY_LENGTH,
    ABSError,
    BlockedError,
    QueryTooLargeError,
    RateLimitError,
    build_key,
    core,
    parse_period,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

FIXTURES = Path(__file__).parent / "fixtures"

CPI = "ABS,CPI"
CPI_KEY = "1.10001.10.50+1.Q"
_DIMS = ["MEASURE", "INDEX", "TSEST", "REGION", "FREQ"]


def _load(name: str) -> str:
    """Read one fixture as text."""
    return (FIXTURES / name).read_text("utf-8")


# --------------------------------------------------------------------------- #
# A fake ABS service
# --------------------------------------------------------------------------- #
class FakeAbs:
    """An in-memory stand-in for the ABS Data API."""

    def __init__(self) -> None:
        """Set up the fake."""
        self.data: dict[str, str] = {
            f"data/{CPI}/{CPI_KEY}": "cpi_quarterly.csv",
            f"data/{CPI}/1.10001.10.50.M+A": "cpi_mixed.csv",
        }
        self.revised = False
        self.calls: list[tuple[str, dict[str, str], bool]] = []

    def data_calls(self) -> list[tuple[str, dict[str, str]]]:
        """The data requests so far."""
        return [(p, q) for p, q, _ in self.calls if p.startswith("data/")]

    def request(
        self,
        path: str,
        params: Any = (),
        *,
        missing_ok: bool = False,
        structure: bool = False,
    ) -> str:
        """Answer one request like the service would."""
        query = dict(params)
        self.calls.append((path, query, structure))
        if path == "dataflow/ABS":
            return _load("dataflows.json")
        if path in {"dataflow/ABS/CPI/latest", "dataflow/ABS/CPI/2.0.0"}:
            if query.get("references") == "contentconstraint":
                return _load("constraints_cpi.json")
            return _load("structure_cpi.json")
        if path.startswith("availableconstraint/ABS,CPI/"):
            return _load("available_cpi.json")
        if path in self.data:
            name = self.data[path]
            if self.revised and name == "cpi_quarterly.csv":
                name = "cpi_revised.csv"
            if query.get("format") == "csvfile" and name == "cpi_quarterly.csv":
                name = "cpi_quarterly_codes.csv"
            return _load(name)
        if path.startswith("data/") and missing_ok:
            return ""
        msg = f"ABS API error (HTTP 404) for {path}: Could not find Dataflow"
        raise ABSError(msg)


@pytest.fixture(autouse=True)
def _close_cli_log_handlers() -> Iterator[None]:
    """Remove the handlers a CLI run attached, so no log file stays open."""
    yield
    logger = logging.getLogger("pyabs")
    for handler in list(logger.handlers):
        if getattr(handler, core._CLI_HANDLER_FLAG, False):
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(logging.NOTSET)


@pytest.fixture
def fake() -> FakeAbs:
    """The fake service behind the ``client`` fixture."""
    return FakeAbs()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, fake: FakeAbs) -> ABS:
    """A client answered by the fake service."""
    monkeypatch.setattr(
        ABS,
        "_request",
        lambda self, path, params=(), *, missing_ok=False, structure=False: (
            fake.request(path, params, missing_ok=missing_ok, structure=structure)
        ),
    )
    return ABS()


# --------------------------------------------------------------------------- #
# Periods
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("2025", "2025-01-01"),
        ("2025-A1", "2025-01-01"),
        ("2026-S1", "2026-01-01"),
        ("2026-s2", "2026-07-01"),
        ("2024-Q3", "2024-07-01"),
        ("2025-12", "2025-12-01"),
        ("2025-M03", "2025-03-01"),
        ("2026-W43", "2026-10-19"),
        ("2026-11-03", "2026-11-03"),
    ],
)
def test_parse_period(label: str, expected: str) -> None:
    """Each frequency's label maps to the first day of its period."""
    assert parse_period(label) == pd.Timestamp(expected)


@pytest.mark.parametrize("label", ["2024-13", "2024Q2", "2025-W53", "2024-02-30", "24"])
def test_parse_period_rejects(label: str) -> None:
    """Labels that are not periods are rejected."""
    with pytest.raises(ValueError, match="Cannot parse period"):
        parse_period(label)


def test_bounds() -> None:
    """Bounds keep their labels; dates become ISO days."""
    assert core._bound(None, "start") is None
    assert core._bound(" 2024-q2 ", "start") == "2024-Q2"
    assert core._bound(dt.date(2024, 6, 3), "start") == "2024-06-03"
    assert (
        core._bound(dt.datetime(2024, 6, 3, 15, 0, tzinfo=dt.UTC), "end")
        == "2024-06-03"
    )
    with pytest.raises(ValueError, match=r"end='June' is not a period"):
        core._bound("June", "end")
    assert core._period_after("2024-Q4") == pd.Timestamp("2025-01-01")


# --------------------------------------------------------------------------- #
# Dataflows and keys
# --------------------------------------------------------------------------- #
def test_flow_references() -> None:
    """Bare ids belong to ABS; AGENCY,ID and AGENCY,ID,VERSION; case is kept."""
    bare = core._flow("CPI")
    assert bare == core._Flow("ABS", "CPI", None)
    assert bare.data_ref() == "ABS,CPI"
    assert bare.structure_path() == "ABS/CPI/latest"
    assert core._flow(" ABS , CPI ").text() == CPI
    pinned = core._flow("ABS,CPI,2.0.0")
    assert pinned.version == "2.0.0"
    assert pinned.data_ref() == "ABS,CPI,2.0.0"
    assert pinned.structure_path() == "ABS/CPI/2.0.0"
    assert core._flow("ABS,CPI,latest").version is None
    with pytest.raises(ValueError, match="is not a dataflow reference"):
        core._flow("ABS/CPI")


def test_build_key() -> None:
    """Keys follow the dimension order; missing dimensions are wildcards."""
    assert build_key(_DIMS, {"region": ["50", "1"], "Measure": "1"}) == "1...50+1."
    assert build_key(_DIMS, {"freq": "Q", "tsest": None}) == "....Q"
    assert build_key(_DIMS, {"index": 10001, "tsest": np.int64(10)}) == ".10001.10.."
    assert build_key(_DIMS, {}) == "...."
    with pytest.raises(ValueError, match=r"Unknown dimension\(s\) STATE"):
        build_key(_DIMS, {"state": "1"})


def test_key_text_and_length() -> None:
    """Key strings lose blanks; 'all' means every series; long keys are refused."""
    assert core._key_text(" 1.10001.10.50.Q ") == "1.10001.10.50.Q"
    assert core._key_text("") == "all"
    assert core._key_text("ALL") == "all"
    with pytest.raises(ValueError, match="is not a series key"):
        core._key_text("1/../Q")
    ok = "1" * MAX_KEY_LENGTH
    assert core._check_length(ok) == ok
    with pytest.raises(ValueError, match=r"5,001 characters.*at most 5,000"):
        core._check_length(ok + "1")


def test_long_key_never_sent(client: ABS, fake: FakeAbs) -> None:
    """A key over 5,000 characters is refused before any request."""
    regions = "+".join(str(i) for i in range(2000))
    with pytest.raises(ValueError, match="at most 5,000"):
        client.data(CPI, f"1.10001.10.{regions}.Q")
    assert fake.calls == []


def test_dataflows(client: ABS, fake: FakeAbs) -> None:
    """The dataflow list, with search, fetched once."""
    flows = client.dataflows()
    assert list(flows.columns) == ["agency", "flow", "version", "name"]
    assert len(flows) == 6
    cpi = flows[flows["flow"].eq("CPI").to_numpy()].iloc[0]
    assert cpi["agency"] == "ABS"
    assert cpi["version"] == "2.0.0"
    assert cpi["name"] == "Consumer Price Index (CPI)"
    assert client.dataflows("consumer price")["flow"].tolist() == ["CPI", "CPI_M"]
    assert fake.calls == [("dataflow/ABS", {"detail": "allstubs"}, True)]


def test_dimensions(client: ABS, fake: FakeAbs) -> None:
    """Dimensions in key order, with concept names and code counts."""
    dims = client.dimensions("CPI")
    assert dims["dimension"].tolist() == _DIMS
    assert dims["position"].tolist() == list(range(1, 6))
    assert dims.iloc[3].to_dict() == {
        "position": 4,
        "dimension": "REGION",
        "name": "Region",
        "codelist": "CL_CPI_REGION",
        "codes": 5,
        "with_data": 6,
    }
    client.dimensions(CPI)  # the same dataflow: remembered
    assert fake.calls == [("dataflow/ABS/CPI/latest", {"references": "all"}, True)]


def test_structure_parts(client: ABS) -> None:
    """The DSD, code list versions and the constraint in force."""
    spec = client._structure(CPI)
    assert spec.name == "Consumer Price Index (CPI)"
    assert spec.dimensions[3].codelist == ("ABS", "CL_CPI_REGION", "1.1.0")
    assert [a.id for a in spec.attributes][:2] == ["UNIT_MEASURE", "OBS_STATUS"]
    assert spec.availability is not None
    # CR_B_CPI (from 2026-11-25) replaced CR_A_CPI, which ended that day.
    assert spec.availability.updated == pd.Timestamp("2026-11-25T01:00:00Z")


def test_codes(client: ABS) -> None:
    """Codes with data by default; every code on request; attributes too."""
    assert client.codes(CPI, "index")["code"].tolist() == ["131181"]
    assert len(client.codes(CPI, "INDEX", with_data=False)) == 4
    assert client.codes(CPI, "region", search="syd")["name"].tolist() == ["Sydney"]
    assert "IN" in client.codes(CPI, "unit_measure")["code"].tolist()
    with pytest.raises(ValueError, match="has no dimension 'state'"):
        client.codes(CPI, "state")
    with pytest.raises(ValueError, match="free text"):
        client.codes(CPI, "obs_comment")


def test_client_build_key_checks_codes(client: ABS) -> None:
    """Codes are checked against the code lists, with a hint for case."""
    assert client.build_key(CPI, {"region": ["50", "1"], "freq": "Q"}) == "...50+1.Q"
    with pytest.raises(ValueError, match=r"'q' is not a code.*Did you mean 'Q'"):
        client.build_key(CPI, {"freq": "q"})
    with pytest.raises(ValueError, match="'99' is not a code of CPI's REGION"):
        client.build_key(CPI, {"region": "99"})
    spec = client._structure(CPI)
    core._check_codes(spec._replace(codelists={}), "X.X.X.X.X")


def test_structure_errors() -> None:
    """Messages without the dataflow or a data structure are errors."""
    text = _load("structure_cpi.json")
    with pytest.raises(ABSError, match="sent no dataflow ABS,LF"):
        core._parse_structure(text, core._flow("LF"))
    message = json.loads(text)
    message["data"]["dataStructures"] = []
    with pytest.raises(ABSError, match="no data structure"):
        core._parse_structure(json.dumps(message), core._flow("CPI"))
    with pytest.raises(ABSError, match="not JSON"):
        core._json("NoRecordsFound")
    with pytest.raises(ABSError, match="not an SDMX-JSON message"):
        core._json("[1, 2]")
    assert core._json('{"meta": {}}') == {}


def test_helpers_fallbacks() -> None:
    """URNs, names, concepts and timestamps fall back sensibly."""
    assert core._urn("urn:x.Codelist=ABS:CL_FREQ(1.0.0)") == (
        "ABS",
        "CL_FREQ",
        "1.0.0",
        "",
    )
    assert core._urn("urn:x.Concept=ABS:CS_COMMON(1.0.0).FREQ")[3] == "FREQ"
    assert core._urn(None) == ("", "", "", "")
    assert core._name({"name": "Plain"}) == "Plain"
    assert core._name({"id": "ID"}) == "ID"
    spec = core._parse_structure(_load("structure_cpi.json"), core._flow("CPI"))
    other = spec.dimensions[3]._replace(concept=("ELSEWHERE", "REGION"))
    assert core._concept_name(spec, other) == "Region"
    unknown = spec.dimensions[0]._replace(id="ZZ", concept=("X", "ZZ"))
    assert core._concept_name(spec, unknown) == "ZZ"
    assert core._timestamp(None) is None
    assert core._timestamp("not a time") is None
    assert core._timestamp("2026-01-02T03:00:00+01:00") == pd.Timestamp(
        "2026-01-02T02:00:00Z"
    )
    bare = core._component({"id": "X"})
    assert bare == core._Component("X", None, None, ("", "X"))


def test_current_constraint_choice() -> None:
    """In force beats ended or not yet started; else the latest to start."""
    old = {"id": "A", "role": "Actual", "validFrom": "2020-01-01T00:00:00",
           "validTo": "2020-06-01T00:00:00"}  # fmt: skip
    now = {"id": "B", "role": "Actual", "validFrom": "2021-01-01T00:00:00"}
    future = {"id": "C", "role": "Actual", "validFrom": "2999-01-01T00:00:00"}
    allowed = {"id": "D", "role": "Allowed"}
    pick = core._current_constraint
    assert pick({"dataConstraints": [old, now, future, allowed]}) == now
    assert pick({"dataConstraints": [old, future]}) == future
    assert pick({"contentConstraints": [{"id": "E", "type": "Actual"}]}) is not None
    assert pick({"dataConstraints": [allowed]}) is None
    empty = core._availability({"id": "X"})
    assert empty == core.Availability("", None, None, None, None, {})


# --------------------------------------------------------------------------- #
# Availability
# --------------------------------------------------------------------------- #
def test_availability(client: ABS, fake: FakeAbs) -> None:
    """The constraint in force: update time, count, range and codes."""
    avail = client.availability("CPI")
    assert avail.flow == CPI
    assert avail.updated == pd.Timestamp("2026-11-25T01:00:00Z")
    assert avail.observations == 369098
    assert avail.start == pd.Timestamp("1948-07-01")
    assert avail.end == pd.Timestamp("2026-10-31")
    assert "50" in avail.codes["REGION"]
    assert "TIME_PERIOD" not in avail.codes
    assert client.last_updated(CPI) == avail.updated
    assert [c[:2] for c in fake.calls] == [
        ("dataflow/ABS/CPI/latest", {"references": "contentconstraint"}),
    ] * 2


def test_availability_of_a_key(client: ABS, fake: FakeAbs) -> None:
    """A key's availability is computed by the service, without update time."""
    avail = client.availability(CPI, CPI_KEY)
    assert avail.updated is None
    assert avail.observations == 626
    assert avail.codes["REGION"] == ("1", "50")
    assert fake.calls[-1] == (f"availableconstraint/{CPI}/{CPI_KEY}", {}, True)


def test_availability_missing(client: ABS, monkeypatch: pytest.MonkeyPatch) -> None:
    """No actual constraint is an error; a structure without one has no counts."""
    text = _load("constraints_cpi.json").replace('"Actual"', '"Allowed"')
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: text)
    with pytest.raises(ABSError, match="no availability"):
        ABS().availability(CPI)
    structure = _load("structure_cpi.json").replace('"Actual"', '"Allowed"')
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: structure)
    abs_ = ABS()
    assert abs_.dimensions(CPI)["with_data"].isna().all()
    assert len(abs_.codes(CPI, "index")) == 4  # every code without availability


# --------------------------------------------------------------------------- #
# Data
# --------------------------------------------------------------------------- #
def test_data_long_frame(client: ABS, fake: FakeAbs) -> None:
    """The long frame: key, codes and labels, period, date, value, attributes."""
    frame = client.data(CPI, CPI_KEY, start="2025-Q3")
    assert list(frame.columns[:5]) == [
        "key",
        "measure",
        "measure_label",
        "index",
        "index_label",
    ]
    assert "time_period_label" not in frame.columns
    assert frame["key"].iloc[0] == "1.10001.10.1.Q"
    assert frame["region_label"].iloc[0] == "Sydney"
    aus = frame[frame["region"].eq("50").to_numpy()]
    assert aus["time_period"].tolist() == [
        "2025-Q3",
        "2025-Q4",
        "2026-Q1",
        "2026-Q2",
        "2026-Q3",
    ]
    assert aus["date"].iloc[0] == pd.Timestamp("2025-07-01")
    assert frame["obs_value"].dtype == "float64"
    assert aus["obs_value"].iloc[-1] == pytest.approx(103.64)
    assert frame["unit_measure_label"].iloc[0] == "Index Numbers"
    assert frame["base_period_label"].iloc[0] == "Sep 2025 = 100.0"
    assert frame["obs_status"].isna().all()
    assert fake.data_calls() == [
        (
            f"data/{CPI}/{CPI_KEY}",
            {"format": "csvfilewithlabels", "startPeriod": "2025-Q3"},
        )
    ]
    assert len(fake.calls) == 1  # a key string: one request


def test_data_codes_only(client: ABS, fake: FakeAbs) -> None:
    """labels=False asks for csvfile (SDMX-CSV 1.0) and has no label columns."""
    frame = client.data("CPI", CPI_KEY, labels=False)
    assert not any(c.endswith("_label") for c in frame.columns)
    assert list(frame.columns[:3]) == ["key", "measure", "index"]
    assert len(frame) == 10
    assert fake.data_calls()[0][1] == {"format": "csvfile"}


def test_data_mapping_key(client: ABS, fake: FakeAbs) -> None:
    """A mapping fetches the structure once, then the data."""
    values = {"measure": "1", "index": "10001", "tsest": "10",
              "region": ["50", "1"], "freq": "Q"}  # fmt: skip
    assert len(client.data("CPI", values)) == 10
    client.data("CPI", values)
    assert [c[0] for c in fake.calls] == [
        "dataflow/ABS/CPI/latest",
        f"data/{CPI}/{CPI_KEY}",
        f"data/{CPI}/{CPI_KEY}",
    ]


def test_data_pinned_version_and_counts(client: ABS, fake: FakeAbs) -> None:
    """A pinned version goes into the path; counts become parameters."""
    fake.data[f"data/{CPI},2.0.0/{CPI_KEY}"] = "cpi_quarterly.csv"
    client.data(
        f"{CPI},2.0.0", CPI_KEY, end="2026", first_n=cast("int", np.int64(2)), last_n=3
    )
    assert fake.data_calls()[-1] == (
        f"data/{CPI},2.0.0/{CPI_KEY}",
        {
            "format": "csvfilewithlabels",
            "endPeriod": "2026",
            "firstNObservations": "2",
            "lastNObservations": "3",
        },
    )


def test_data_all_series_warns(
    client: ABS, fake: FakeAbs, caplog: pytest.LogCaptureFixture
) -> None:
    """No key asks for 'all' with a warning; nothing matching is empty."""
    with caplog.at_level(logging.WARNING, logger="pyabs"):
        assert client.data(CPI).empty
    assert "can pass the API's 30 s or 10 MB limit" in caplog.text
    assert fake.data_calls()[-1][0] == f"data/{CPI}/all"
    assert client.data(CPI, "1.10001.10.99.Q", tidy=True).empty
    assert client.data(CPI, "1.10001.10.99.Q", wide=True).columns.tolist() == ["date"]


def test_data_argument_errors(client: ABS) -> None:
    """Bad bounds, counts and shapes are refused before any request."""
    with pytest.raises(ValueError, match="is after end"):
        client.data(CPI, CPI_KEY, start="2025-02", end="2025-01")
    with pytest.raises(ValueError, match="first_n must be a positive whole number"):
        client.data(CPI, CPI_KEY, first_n=0)
    with pytest.raises(ValueError, match="last_n must be a positive whole number"):
        client.data(CPI, CPI_KEY, last_n=True)
    with pytest.raises(ValueError, match="Pick one of wide"):
        client.data(CPI, CPI_KEY, wide=True, tidy=True)
    assert not client.data(CPI, CPI_KEY, start="2025-07", end="2026").empty


def test_mixed_frequencies_units(client: ABS) -> None:
    """Months and years; a quoted label with a comma; a missing value."""
    frame = client.data(CPI, "1.10001.10.50.M+A")
    assert frame["key"].tolist() == [
        "1.10001.10.50.A",
        "1.10001.10.50.M",
        "1.10001.10.50.M",
    ]
    assert frame["date"].tolist() == [
        pd.Timestamp("2025-01-01"),
        pd.Timestamp("2026-04-01"),
        pd.Timestamp("2026-05-01"),
    ]
    assert frame["obs_status_label"].iloc[2] == "Preliminary, subject to revision"
    assert np.isnan(frame["obs_value"].iloc[0])
    tidy = client.data(CPI, "1.10001.10.50.M+A", tidy=True)
    assert tidy.columns.tolist() == [
        "date",
        *[d.lower() for d in _DIMS],
        "value",
        "unit",
    ]
    assert tidy["unit"].tolist() == ["PCT x 10^5", "AUD millions", "AUD millions"]


def test_wide_and_tidy(client: ABS) -> None:
    """Wide: one column per key; tidy: the shared long shape."""
    wide = client.data(CPI, CPI_KEY, wide=True)
    assert wide.columns.tolist() == ["date", "1.10001.10.1.Q", "1.10001.10.50.Q"]
    assert len(wide) == 5
    tidy = client.data(CPI, CPI_KEY, tidy=True)
    assert set(tidy["unit"]) == {"IN"}
    assert tidy["region"].tolist()[:5] == ["1"] * 5
    assert str(tidy["region"].dtype) == "string"


def test_unit_label() -> None:
    """UNIT_MEASURE with UNIT_MULT folded in."""
    assert core._unit_label("AUD", "0") == "AUD"
    assert core._unit_label("AUD", float("nan")) == "AUD"
    assert core._unit_label("AUD", "9") == "AUD billions"
    assert core._unit_label(None, "6") is pd.NA
    assert core._unit_label(pd.NA, "6") is pd.NA


def test_tidy_without_unit_columns() -> None:
    """A frame without unit columns gets an empty unit."""
    frame = pd.DataFrame(
        {"key": ["A"], "region": ["A"], "time_period": ["2024"],
         "date": [pd.Timestamp("2024-01-01")], "obs_value": [1.0]}
    )  # fmt: skip
    assert core._to_tidy(frame)["unit"].isna().all()
    assert core._dimension_columns(pd.DataFrame()) == []


def test_csv_header_errors() -> None:
    """A body that is not SDMX-CSV is an error; an empty one is empty."""
    with pytest.raises(ABSError, match="not SDMX-CSV"):
        core._typed("a,b\n1,2\n")
    assert core._typed("")[0].empty
    header_only = _load("cpi_quarterly.csv").splitlines()[0] + "\n"
    frame, dims = core._typed(header_only)
    assert frame.empty
    assert dims == [d.lower() for d in _DIMS]


def test_polars_output(client: ABS) -> None:
    """as_polars returns a polars frame."""
    frame = client.data(CPI, CPI_KEY, tidy=True, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.height == 10


def test_polars_missing_gives_hint(
    client: ABS, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without polars, the error names the extra."""
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "polars":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match=r"pyabs-client\[polars\]"):
        client.data(CPI, CPI_KEY, as_polars=True)


# --------------------------------------------------------------------------- #
# HTTP layer
# --------------------------------------------------------------------------- #
class FakeResponse:
    """A minimal stand-in for :class:`requests.Response`."""

    def __init__(
        self, status: int, text: str = "", headers: dict[str, str] | None = None
    ) -> None:
        """Set up the fake."""
        self.status_code = status
        self.text = text
        self.content = text.encode("utf-8")
        self.reason = "Reason"
        self.headers: dict[str, str] = headers or {}


class FakeSession:
    """Answers GETs from a queue of responses and records the calls."""

    def __init__(self, *responses: FakeResponse) -> None:
        """Set up the fake."""
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.headers: dict[str, str] = {}

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        """Return the next queued response."""
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


def _session_client(session: FakeSession, **kwargs: Any) -> ABS:
    """Build a client on a fake session (the throttle's sleeps are recorded)."""
    return ABS(session=cast("requests.Session", session), **kwargs)


def test_request_headers_decoding_and_no_cache() -> None:
    """User-Agent, gzip and the JSON Accept are sent; nothing is cached."""
    body = "﻿STRUCTURE,X\nDATAFLOW,Ngunnawal\n"
    session = FakeSession(FakeResponse(200, body), FakeResponse(200, "{}"))
    abs_ = _session_client(session)
    params = [("format", "csvfile")]
    assert abs_._request("data/X/all", params) == body[1:]
    call = session.calls[0]
    assert call["url"] == f"{BASE_URL}/data/X/all"
    assert call["params"] == params
    assert call["timeout"] == pytest.approx(60.0)
    assert call["headers"]["Accept-Encoding"] == "gzip"
    assert "pyabs-client" in call["headers"]["User-Agent"]  # the session had none
    assert "Accept" not in call["headers"]
    abs_._request("dataflow/ABS", structure=True)
    assert (
        session.calls[1]["headers"]["Accept"] == "application/vnd.sdmx.structure+json"
    )


def test_default_session() -> None:
    """The default client's session sends the package User-Agent."""
    abs_ = ABS()
    assert "pyabs-client" in str(abs_.session.headers["User-Agent"])
    assert repr(abs_) == "ABS(timeout=60.0)"


def test_no_records_is_empty() -> None:
    """A 404 NoRecordsFound is empty with missing_ok, an error without."""
    nothing = _load("no_records.txt")
    session = FakeSession(FakeResponse(404, nothing), FakeResponse(404, nothing))
    abs_ = _session_client(session)
    assert not abs_._request("data/X/Y", missing_ok=True)
    with pytest.raises(ABSError, match=r"HTTP 404\) for data/X/Y: NoRecordsFound$"):
        abs_._request("data/X/Y")


def test_http_errors_are_short() -> None:
    """Error answers become one short line, with advice where it helps."""
    session = FakeSession(
        FakeResponse(404, _load("no_dataflow.txt")),
        FakeResponse(403, _load("not_enough_keys.txt")),
        FakeResponse(404, _load("no_structure.txt")),
        FakeResponse(429, "Too Many Requests"),
        FakeResponse(500, "<!DOCTYPE html><html></html>"),
        FakeResponse(400, '{"message": "Bad request"}'),
        FakeResponse(400, "{not json"),
        FakeResponse(502, ""),
    )
    abs_ = _session_client(session, max_retries=0)
    with pytest.raises(ABSError, match="Could not find Dataflow"):
        abs_._request("data/ABS,X/all", missing_ok=True)
    with pytest.raises(ABSError, match=r"HTTP 403.*expecting 5 got 2$"):
        abs_._request("data/ABS,CPI/1.10001")
    with pytest.raises(ABSError, match="No Results Found"):
        abs_._request("dataflow/ABS/NOPE/latest", structure=True)
    with pytest.raises(ABSError, match="asks for fewer requests"):
        abs_._request("data/ABS,CPI/all")
    with pytest.raises(ABSError, match=r"HTTP 500\).*an HTML error page") as info:
        abs_._request("actualconstraint/ABS/CR_A_CPI")
    assert not isinstance(info.value, QueryTooLargeError)
    with pytest.raises(ABSError, match=r"Bad request$"):
        abs_._request("data/ABS,CPI/all")
    with pytest.raises(ABSError, match=r"not json$"):
        abs_._request("data/ABS,CPI/all")
    with pytest.raises(ABSError, match=r"HTTP 502\).*Reason"):
        abs_._request("data/ABS,CPI/all")


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(504, '{"message": "Endpoint request timed out"}'),
        FakeResponse(500, "<html>Internal Server Error</html>"),
    ],
)
def test_too_large_is_retried_once_then_explained(
    response: FakeResponse, sleeps: list[float]
) -> None:
    """A 504 or 500 on data is retried once, then advises a narrower query."""
    session = FakeSession(response, response)
    with pytest.raises(QueryTooLargeError, match="Narrow the key") as info:
        _session_client(session)._request("data/ABS,CPI/all")
    assert "30 seconds" in str(info.value)
    assert len(session.calls) == 2  # max_retries=1 by default


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(403, '{"message":"Missing Authentication Token"}'),
        FakeResponse(403, "<HTML><TITLE>ERROR</TITLE>Request blocked.</HTML>"),
    ],
)
def test_gateway_block_is_a_clear_error(response: FakeResponse) -> None:
    """The gateway's 403 is raised at once and names the User-Agent."""
    session = FakeSession(response)
    with pytest.raises(BlockedError, match="User-Agent"):
        _session_client(session)._request("data/X/Y")
    assert len(session.calls) == 1


def test_a_plain_403_is_not_a_block() -> None:
    """The service's own 403 (wrong number of key values) is a normal error."""
    resp = FakeResponse(403, _load("not_enough_keys.txt"))
    assert not core._is_blocked(cast("requests.Response", resp))
    assert not core._is_blocked(cast("requests.Response", FakeResponse(200, "<x>")))


def test_server_errors_are_retried_but_429_is_not(sleeps: list[float]) -> None:
    """A 503 is retried (each attempt throttled); a 429 is raised at once."""
    session = FakeSession(FakeResponse(503, "busy"), FakeResponse(200, "ok"))
    assert _session_client(session)._request("data/X/Y") == "ok"
    assert len(session.calls) == 2
    limited = FakeSession(FakeResponse(429, "slow down"), FakeResponse(200, "ok"))
    with pytest.raises(ABSError, match="HTTP 429"):
        _session_client(limited, max_retries=2)._request("data/X/Y")
    assert len(limited.calls) == 1


def test_rate_limit_default_and_ceiling() -> None:
    """One a second by default; slower is kept, faster raises."""
    assert ABS_LIMIT.requests_per_second == 1
    assert ABS_LIMIT.interval == pytest.approx(1.0)
    assert "no published rate" in ABS_LIMIT.source
    assert "2026-12-05" in ABS_LIMIT.source
    assert ABS()._throttle.interval == pytest.approx(1.0)
    assert ABS(requests_per_second=0.5)._throttle.interval == pytest.approx(2.0)
    with pytest.raises(RateLimitError, match="exceeds the provider's limit"):
        ABS(requests_per_second=2.0)


@pytest.mark.parametrize("rate", [None, 0])
def test_rate_limit_cannot_be_disabled(rate: float | None) -> None:
    """``None`` and ``0`` mean the limit's rate, not "no throttle"."""
    assert ABS(requests_per_second=rate)._throttle.interval == pytest.approx(1.0)


def test_every_request_waits_on_shared_throttle(sleeps: list[float]) -> None:
    """Every request, structure or data, waits; clients share one budget."""
    first = FakeSession(FakeResponse(200, "a"))
    second = FakeSession(FakeResponse(200, "b"), FakeResponse(200, "c"))
    assert _session_client(first)._request("dataflow/ABS", structure=True) == "a"
    assert not sleeps  # the first request never waits
    other = _session_client(second)
    assert other._request("dataflow/ABS/CPI/latest", structure=True) == "b"
    assert other._request("data/X/all") == "c"
    assert len(sleeps) == 2
    assert all(s == pytest.approx(1.0, abs=0.1) for s in sleeps)


# --------------------------------------------------------------------------- #
# Writers and incremental updates
# --------------------------------------------------------------------------- #
def test_writers(client: ABS, tmp_path: Path) -> None:
    """CSV, Excel, Parquet and JSON."""
    assert client.to_csv(tmp_path / "a.csv", CPI, CPI_KEY).exists()
    assert client.to_excel(tmp_path / "a.xlsx", CPI, CPI_KEY, tidy=True).exists()
    assert client.to_parquet(tmp_path / "a.parquet", CPI, CPI_KEY, wide=True).exists()
    path = client.to_json(tmp_path / "a.json", CPI, CPI_KEY, as_polars=True)
    records = json.loads(path.read_text("utf-8"))
    assert records[0]["region"] == "1"


def test_new_observations(client: ABS, fake: FakeAbs, tmp_path: Path) -> None:
    """Only new and revised rows come back."""
    prior = client.data(CPI, CPI_KEY)
    assert client.new_observations(prior, CPI, CPI_KEY).empty
    fake.revised = True
    new = client.new_observations(prior, CPI, CPI_KEY)
    assert sorted(new["time_period"]) == ["2026-Q3", "2026-Q4"]
    only_new = client.new_observations(prior, CPI, CPI_KEY, include_revisions=False)
    assert only_new["time_period"].tolist() == ["2026-Q4"]
    tidy = client.new_observations(tmp_path / "none.csv", CPI, CPI_KEY, tidy=True)
    assert len(tidy) == 11
    assert client.new_observations(prior, CPI, "1.10001.10.99.Q").empty
    with pytest.raises(ValueError, match="no 'value' column"):
        client.new_observations(prior, CPI, CPI_KEY, tidy=True)


def test_update_csv_lookback(client: ABS, fake: FakeAbs, tmp_path: Path) -> None:
    """Create, then re-fetch a look-back window and upsert."""
    path = tmp_path / "cpi.csv"
    assert len(client.update_csv(path, CPI, CPI_KEY, start="2025-Q3")) == 10
    assert fake.data_calls()[-1][1]["startPeriod"] == "2025-Q3"
    assert client.update_csv(path, CPI, CPI_KEY).empty  # nothing changed
    # The earliest last stored date is 2026-07-01; 730 days before it.
    assert fake.data_calls()[-1][1]["startPeriod"] == "2024-07-01"
    fake.revised = True
    changed = client.update_csv(path, CPI, CPI_KEY, lookback_days=30)
    assert fake.data_calls()[-1][1]["startPeriod"] == "2026-06-01"
    assert sorted(changed["time_period"]) == ["2026-Q3", "2026-Q4"]
    stored = pd.read_csv(path, dtype=str)
    assert len(stored) == 11
    revised = stored[
        stored["key"].eq("1.10001.10.50.Q") & stored["time_period"].eq("2026-Q3")
    ]
    assert revised["obs_value"].tolist() == ["103.9"]


def test_update_csv_tidy_and_errors(client: ABS, tmp_path: Path) -> None:
    """Tidy extracts; shape mismatches; empty answers; bad look-backs."""
    path = tmp_path / "tidy.csv"
    assert len(client.update_csv(path, CPI, CPI_KEY, tidy=True)) == 10
    assert client.update_csv(path, CPI, CPI_KEY, tidy=True).empty
    with pytest.raises(ValueError, match="no 'obs_value' column; is it a long extract"):
        client.update_csv(path, CPI, CPI_KEY)
    with pytest.raises(ValueError, match="not wide=True"):
        client.update_csv(path, CPI, CPI_KEY, wide=True)
    with pytest.raises(TypeError, match="whole number of days"):
        client.update_csv(path, CPI, CPI_KEY, tidy=True, lookback_days=cast("int", 1.5))
    with pytest.raises(ValueError, match="zero or more"):
        client.update_csv(path, CPI, CPI_KEY, tidy=True, lookback_days=-1)
    empty = tmp_path / "empty.csv"
    assert client.update_csv(empty, CPI, "1.10001.10.99.Q").empty
    assert not empty.exists()
    assert client.update_csv(path, CPI, "1.10001.10.99.Q", tidy=True).empty


def test_lookback_start_without_dates(tmp_path: Path) -> None:
    """A stored file without dates gives no start."""
    path = tmp_path / "x.csv"
    path.write_text("date,region,value,unit\n,50,1,IN\n", "utf-8")
    assert core._lookback_start(path, 10, tidy=True) is None


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
@pytest.fixture
def cli(client: ABS, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """The CLI class, building the fake-backed client, run from ``tmp_path``."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(core, "ABS", lambda: client)
    return core._Cli


def test_cli_browsing(cli: Any) -> None:
    """Dataflows, dimensions, codes, keys and availability."""
    assert "Consumer Price Index (CPI)" in fire.Fire(cli, command=["dataflows"])
    assert "WPI" in fire.Fire(cli, command=["dataflows", "--search", "wage"])
    assert "CL_CPI_REGION" in fire.Fire(cli, command=["dimensions", "CPI"])
    assert "Sydney" in fire.Fire(
        cli, command=["codes", "CPI", "region", "--search", "syd"]
    )
    assert "Garments" not in fire.Fire(
        cli, command=["codes", "CPI", "index", "--search", "food"]
    )
    assert "Food" in fire.Fire(
        cli, command=["codes", "CPI", "index", "--search", "food", "--all-codes"]
    )
    key = fire.Fire(cli, command=["build-key", "CPI", "--dims", "region=50+1;freq=Q"])
    assert key == "...50+1.Q"
    text = fire.Fire(cli, command=["availability", "CPI"])
    assert "last updated  2026-11-25T01:00:00+00:00" in text
    assert "observations  369098" in text
    assert "periods       1948-07-01 to 2026-10-31" in text
    assert "REGION        6 codes" in text
    keyed = fire.Fire(cli, command=["availability", "CPI", CPI_KEY])
    assert "last updated  -" in keyed
    by_dims = fire.Fire(cli, command=["availability", "CPI", "--dims", "region=50"])
    assert "observations  626" in by_dims
    assert (
        fire.Fire(cli, command=["last-updated", "CPI"]) == "2026-11-25T01:00:00+00:00"
    )


def test_cli_availability_text_without_values() -> None:
    """Missing fields print as dashes; long code lists are cut."""
    avail = core.Availability(
        flow="A,B", updated=None, observations=None, start=None, end=None,
        codes={"X": tuple(f"C{i}" for i in range(15))},
    )  # fmt: skip
    text = core._availability_text(avail)
    assert "periods       - to -" in text
    assert text.endswith("C11 ...")


def test_cli_last_updated_unknown(cli: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """Constraints without validFrom print 'unknown'."""
    message = json.loads(_load("constraints_cpi.json"))
    for constraint in message["data"]["dataConstraints"]:
        constraint.pop("validFrom")
        constraint.pop("validTo", None)
    text = json.dumps(message)
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: text)
    monkeypatch.setattr(core, "ABS", ABS)
    assert fire.Fire(core._Cli, command=["last-updated", "CPI"]) == "unknown"


def test_cli_data(cli: Any, tmp_path: Path, fake: FakeAbs) -> None:
    """Data in each shape, printed or written."""
    text = fire.Fire(cli, command=["data", CPI, CPI_KEY, "--start", "2025-Q3"])
    assert "obs_value" in text
    assert "region_label" not in text  # only the main columns are printed
    assert fake.data_calls()[-1][1]["startPeriod"] == "2025-Q3"
    assert "IN" in fire.Fire(cli, command=["data", CPI, CPI_KEY, "--tidy"])
    assert "1.10001.10.50.Q" in fire.Fire(cli, command=["data", CPI, CPI_KEY, "--wide"])
    fire.Fire(
        cli,
        command=["data", "CPI", "--dims", "measure=1;index=10001;tsest=10;region=50+1;freq=Q",
                 "--last-n", "1", "--no-labels"],
    )  # fmt: skip
    assert fake.data_calls()[-1] == (
        f"data/{CPI}/{CPI_KEY}",
        {"format": "csvfile", "lastNObservations": "1"},
    )
    status = fire.Fire(cli, command=["data", CPI, CPI_KEY, "--out", "cpi.csv"])
    assert status.endswith(f"-> {Path('outputs') / 'cpi.csv'}")
    assert len(pd.read_csv(tmp_path / "outputs" / "cpi.csv")) == 10
    assert (
        fire.Fire(cli, command=["data", CPI, "1.10001.10.99.Q"]) == "No observations."
    )


def test_cli_update_csv(cli: Any, fake: FakeAbs) -> None:
    """update-csv creates, then reports nothing new."""
    command = ["update-csv", "cpi.csv", CPI, CPI_KEY, "--start", "2025-Q3", "--tidy"]
    assert fire.Fire(cli, command=command) == (
        f"Wrote 10 new/revised rows -> {Path('outputs') / 'cpi.csv'}"
    )
    again = ["update-csv", "cpi.csv", CPI, CPI_KEY, "--lookback-days", "31", "--tidy"]
    assert fire.Fire(cli, command=again).startswith("Wrote 0 new/revised rows")
    assert fake.data_calls()[-1][1] == {
        "format": "csvfilewithlabels",
        "startPeriod": "2026-05-31",
    }


def test_dims_parsing() -> None:
    """The --dims argument."""
    assert core._dims(None) is None
    assert core._dims("REGION=50+1; measure = 1;;") == {
        "REGION": "50+1",
        "measure": "1",
    }
    with pytest.raises(ValueError, match="DIMENSION=CODE pairs"):
        core._dims("REGION")


def test_main_turns_errors_into_exit_code(
    cli: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An expected error prints one line and exits 1."""
    monkeypatch.setattr(
        sys, "argv", ["pyabs-client", "data", CPI, CPI_KEY, "--start", "June"]
    )
    with pytest.raises(SystemExit) as excinfo:
        core.main()
    assert excinfo.value.code == 1
    assert "Error: start='June' is not a period" in capsys.readouterr().err


def test_main_runs_and_logs_to_file(
    cli: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The log file collects the fetch summary."""
    monkeypatch.setattr(
        sys,
        "argv",
        ["x", "data", CPI, CPI_KEY, "--log-file", "run.log", "--log-level", "info"],
    )
    core.main()
    log = (tmp_path / "outputs" / "run.log").read_text("utf-8")
    assert f"CPI/{CPI_KEY}: fetched 10 rows" in log


def test_main_columns() -> None:
    """The printed columns of the long shape."""
    frame = pd.DataFrame(
        columns=["key", "region", "time_period", "date", "obs_value", "unit_mult"]
    )
    assert core._main_columns(frame) == ["key", "time_period", "obs_value", "unit_mult"]


# --------------------------------------------------------------------------- #
# Packaging
# --------------------------------------------------------------------------- #
def test_version_matches_citation() -> None:
    """The version in pyproject.toml, CITATION.cff and the README agree."""
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text("utf-8")
    citation = (root / "CITATION.cff").read_text("utf-8")
    readme = (root / "README.md").read_text("utf-8")
    version = pyproject.split('version = "', 1)[1].split('"', 1)[0]
    assert f'version: "{version}"' in citation
    assert f"(v{version})" in readme


# --------------------------------------------------------------------------- #
# Live smoke test (opt in with -m live)
# --------------------------------------------------------------------------- #
@pytest.mark.live
def test_live_cpi() -> None:
    """Live: the last two quarters of the all-groups CPI for Australia (1 request)."""
    frame = ABS().data(CPI, "1.10001.10.50.Q", last_n=2, tidy=True)
    assert len(frame) == 2
    assert frame["region"].tolist() == ["50", "50"]
    assert frame["date"].is_monotonic_increasing
    assert set(frame["unit"]) == {"IN"}
    assert frame["value"].notna().all()

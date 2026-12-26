"""
This module tests :mod:`pyabs.client`: dataflows, structure, availability, data, HTTP.

The tests never touch the network: a small in-memory ABS service (``fakes.py``)
answers the client with SDMX-JSON structure messages and SDMX-CSV answers
trimmed from the live service (``tests/fixtures``, see its ``NOTICE.md``). It is
fed to the client by monkeypatching :meth:`ABS._request` (the single HTTP choke
point), or a fake ``requests.Session`` is put underneath it.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import json  # For decoding structure bodies
import logging  # For capturing retry warnings
from pathlib import Path  # For the temporary file paths
from typing import Any, cast  # For loose values and casts

import numpy as np  # For numpy counts and NaN checks
import pandas as pd  # For the expected timestamps
import pytest  # For monkeypatching, log capture and raises
import requests  # For the response and session types

from fakes import (
    CPI,  # For the CPI dataflow
    CPI_KEY,  # For a CPI series key
    DIMS,  # For the CPI dimensions
    FakeAbs,  # For the fake service type
    load,  # For reading fixtures
)
from pyabs import (
    ABS,  # For the client under test
    ABS_LIMIT,  # For the request limit
    BASE_URL,  # For the API root
    ABSError,  # For the service error
    BlockedError,  # For the gateway-block error
    QueryTooLargeError,  # For the too-large-query error
    RateLimitError,  # For the rate-limit error
)
from pyabs import client as client_module  # For the gateway-block check
from pyabs import structure as structure_module  # For the code checks


def test_long_key_never_sent(client: ABS, fake: FakeAbs) -> None:
    """This function checks that a key over 5,000 characters is refused before any request."""
    regions = "+".join(str(i) for i in range(2000))
    with pytest.raises(ValueError, match="at most 5,000"):
        client.data(CPI, f"1.10001.10.{regions}.Q")
    assert fake.calls == []


def test_dataflows(client: ABS, fake: FakeAbs) -> None:
    """This function checks the dataflow list, with search, fetched once."""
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
    """This function checks the dimensions in key order, with concept names and code counts."""
    dims = client.dimensions("CPI")
    assert dims["dimension"].tolist() == DIMS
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
    """This function checks the DSD, code list versions and the constraint in force."""
    spec = client._structure(CPI)
    assert spec.name == "Consumer Price Index (CPI)"
    assert spec.dimensions[3].codelist == ("ABS", "CL_CPI_REGION", "1.1.0")
    assert [a.id for a in spec.attributes][:2] == ["UNIT_MEASURE", "OBS_STATUS"]
    assert spec.availability is not None
    # CR_B_CPI (from 2026-11-25) replaced CR_A_CPI, which ended that day.
    assert spec.availability.updated == pd.Timestamp("2026-11-25T01:00:00Z")


def test_codes(client: ABS) -> None:
    """This function checks that codes with data come by default, every code on request, and attributes too."""
    assert client.codes(CPI, "index")["code"].tolist() == ["131181"]
    assert len(client.codes(CPI, "INDEX", with_data=False)) == 4
    assert client.codes(CPI, "region", search="syd")["name"].tolist() == ["Sydney"]
    assert "IN" in client.codes(CPI, "unit_measure")["code"].tolist()
    with pytest.raises(ValueError, match="has no dimension 'state'"):
        client.codes(CPI, "state")
    with pytest.raises(ValueError, match="free text"):
        client.codes(CPI, "obs_comment")


def test_client_build_key_checks_codes(client: ABS) -> None:
    """This function checks that codes are checked against the code lists, with a hint for case."""
    assert client.build_key(CPI, {"region": ["50", "1"], "freq": "Q"}) == "...50+1.Q"
    with pytest.raises(ValueError, match=r"'q' is not a code.*Did you mean 'Q'"):
        client.build_key(CPI, {"freq": "q"})
    with pytest.raises(ValueError, match="'99' is not a code of CPI's REGION"):
        client.build_key(CPI, {"region": "99"})
    spec = client._structure(CPI)
    structure_module._check_codes(spec._replace(codelists={}), "X.X.X.X.X")


def test_availability(client: ABS, fake: FakeAbs) -> None:
    """This function checks the constraint in force: update time, count, range and codes."""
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
    """This function checks that a key's availability is computed by the service, without update time."""
    avail = client.availability(CPI, CPI_KEY)
    assert avail.updated is None
    assert avail.observations == 626
    assert avail.codes["REGION"] == ("1", "50")
    assert fake.calls[-1] == (f"availableconstraint/{CPI}/{CPI_KEY}", {}, True)


def test_availability_missing(client: ABS, monkeypatch: pytest.MonkeyPatch) -> None:
    """This function checks that no actual constraint is an error; a structure without one has no counts."""
    text = load("constraints_cpi.json").replace('"Actual"', '"Allowed"')
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: text)
    with pytest.raises(ABSError, match="no availability"):
        ABS().availability(CPI)
    structure = load("structure_cpi.json").replace('"Actual"', '"Allowed"')
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: structure)
    abs_ = ABS()
    assert abs_.dimensions(CPI)["with_data"].isna().all()
    assert len(abs_.codes(CPI, "index")) == 4  # every code without availability


def test_data_long_frame(client: ABS, fake: FakeAbs) -> None:
    """This function checks the long frame: key, codes and labels, period, date, value, attributes."""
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
    """This function checks that labels=False asks for csvfile (SDMX-CSV 1.0) and has no label columns."""
    frame = client.data("CPI", CPI_KEY, labels=False)
    assert not any(c.endswith("_label") for c in frame.columns)
    assert list(frame.columns[:3]) == ["key", "measure", "index"]
    assert len(frame) == 10
    assert fake.data_calls()[0][1] == {"format": "csvfile"}


def test_data_mapping_key(client: ABS, fake: FakeAbs) -> None:
    """This function checks that a mapping fetches the structure once, then the data."""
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
    """This function checks that a pinned version goes into the path; counts become parameters."""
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
    """This function checks that no key asks for 'all' with a warning; nothing matching is empty."""
    with caplog.at_level(logging.WARNING, logger="pyabs"):
        assert client.data(CPI).empty
    assert "can pass the API's 30 s or 10 MB limit" in caplog.text
    assert fake.data_calls()[-1][0] == f"data/{CPI}/all"
    assert client.data(CPI, "1.10001.10.99.Q", tidy=True).empty
    assert client.data(CPI, "1.10001.10.99.Q", wide=True).columns.tolist() == ["date"]


@pytest.mark.parametrize(
    ("options", "header"),
    [
        ({}, b"key,time_period,date,obs_value\n"),
        ({"tidy": True}, b"date,value,unit\n"),
        ({"wide": True}, b"date\n"),
    ],
)
def test_export_without_observations(
    client: ABS, tmp_path: Path, options: dict[str, bool], header: bytes
) -> None:
    """This function checks that a key without observations gives a file with a header."""
    path = client.to_csv(tmp_path / "a.csv", CPI, "1.10001.10.99.Q", **options)
    assert path.read_bytes() == header
    assert pd.read_csv(path).empty
    for write, name in (
        (client.to_excel, "a.xlsx"),
        (client.to_parquet, "a.parquet"),
        (client.to_json, "a.json"),
    ):
        assert write(tmp_path / name, CPI, "1.10001.10.99.Q", **options).exists()


def test_start_after_end_keeps_a_good_file(
    client: ABS, fake: FakeAbs, tmp_path: Path
) -> None:
    """This function checks that a start after the end is refused before anything is written."""
    path = client.to_csv(tmp_path / "a.csv", CPI, CPI_KEY)
    written, asked = path.read_bytes(), len(fake.data_calls())
    writers = (client.to_csv, client.to_excel, client.to_parquet, client.to_json)
    for write in (*writers, client.update_csv):
        with pytest.raises(ValueError, match="is after end="):
            write(path, CPI, CPI_KEY, start="2026-Q3", end="2026-Q2")
    assert path.read_bytes() == written
    assert len(fake.data_calls()) == asked


def test_data_argument_errors(client: ABS) -> None:
    """This function checks that bad bounds, counts and shapes are refused before any request."""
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
    """This function checks months and years; a quoted label with a comma; a missing value."""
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
        *[d.lower() for d in DIMS],
        "value",
        "unit",
    ]
    assert tidy["unit"].tolist() == ["PCT x 10^5", "AUD millions", "AUD millions"]


class FakeResponse:
    """This class is a minimal stand-in for :class:`requests.Response`."""

    def __init__(
        self, status: int, text: str = "", headers: dict[str, str] | None = None
    ) -> None:
        """This method sets up the fake."""
        self.status_code = status
        self.text = text
        self.content = text.encode("utf-8")
        self.reason = "Reason"
        self.headers: dict[str, str] = headers or {}


class FakeSession:
    """This class answers GETs from a queue of responses and records the calls."""

    def __init__(self, *responses: FakeResponse) -> None:
        """This method sets up the fake."""
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.headers: dict[str, str] = {}

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        """This method returns the next queued response."""
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


def _session_client(session: FakeSession, **kwargs: Any) -> ABS:
    """This function builds a client on a fake session (the throttle's sleeps are recorded)."""
    return ABS(session=cast("requests.Session", session), **kwargs)


def test_request_headers_decoding_and_no_cache() -> None:
    """This function checks that User-Agent, gzip and the JSON Accept are sent; nothing is cached."""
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


def test_default_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """This function checks that the default client's session sends the package User-Agent."""
    abs_ = ABS()
    sent: list[dict[str, str]] = []

    def _get(url: str, **kwargs: Any) -> FakeResponse:
        """This function records the headers and answers."""
        sent.append(kwargs["headers"])
        return FakeResponse(200, "ok")

    monkeypatch.setattr(abs_.session, "get", _get)
    abs_._request("data/X/Y")
    assert sent == [{"User-Agent": abs_.user_agent, "Accept-Encoding": "gzip"}]
    assert abs_.user_agent.startswith("Mozilla/5.0 (compatible; pyabs-client/")
    assert repr(abs_) == "ABS(timeout=60.0)"


def test_caller_session_keeps_its_user_agent() -> None:
    """This function checks that a caller's session with a User-Agent of its own keeps it."""
    assert not ABS.force_user_agent
    session = FakeSession(FakeResponse(200, "ok"))
    session.headers["User-Agent"] = "my-app/1.0"
    _session_client(session)._request("data/X/Y")
    assert session.calls[0]["headers"] == {"Accept-Encoding": "gzip"}


def test_session_ownership(monkeypatch: pytest.MonkeyPatch) -> None:
    """This function checks that the client closes a session it created, never one passed in."""
    closed: list[str] = []
    session = FakeSession()
    monkeypatch.setattr(
        session, "close", lambda: closed.append("caller's"), raising=False
    )
    with _session_client(session):
        pass
    with ABS() as own:
        monkeypatch.setattr(own.session, "close", lambda: closed.append("own"))
    assert closed == ["own"]


def test_request_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    """This function checks that the request line names the path and the parameters."""
    session = FakeSession(FakeResponse(200, "ok"))
    with caplog.at_level("DEBUG", logger="pyabs"):
        _session_client(session)._request("data/X/Y", [("startPeriod", "2024")])
    assert "GET data/X/Y startPeriod=2024" in caplog.text


def test_no_records_is_empty() -> None:
    """This function checks that a 404 NoRecordsFound is empty with missing_ok, an error without."""
    nothing = load("no_records.txt")
    session = FakeSession(FakeResponse(404, nothing), FakeResponse(404, nothing))
    abs_ = _session_client(session)
    assert not abs_._request("data/X/Y", missing_ok=True)
    with pytest.raises(ABSError, match=r"HTTP 404\) for data/X/Y: NoRecordsFound$"):
        abs_._request("data/X/Y")


def test_http_errors_are_short() -> None:
    """This function checks that error answers become one short line, with advice where it helps."""
    session = FakeSession(
        FakeResponse(404, load("no_dataflow.txt")),
        FakeResponse(403, load("not_enough_keys.txt")),
        FakeResponse(404, load("no_structure.txt")),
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
    """This function checks that a 504 or 500 on data is retried once, then advises a narrower query."""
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
    """This function checks that the gateway's 403 is raised at once and names the User-Agent."""
    session = FakeSession(response)
    with pytest.raises(BlockedError, match="User-Agent"):
        _session_client(session)._request("data/X/Y")
    assert len(session.calls) == 1


def test_a_plain_403_is_not_a_block() -> None:
    """This function checks that the service's own 403 (wrong number of key values) is a normal error."""
    resp = FakeResponse(403, load("not_enough_keys.txt"))
    assert not client_module._is_blocked(cast("requests.Response", resp))
    assert not client_module._is_blocked(
        cast("requests.Response", FakeResponse(200, "<x>"))
    )


def test_server_errors_are_retried_but_429_is_not(sleeps: list[float]) -> None:
    """This function checks that a 503 is retried (each attempt throttled); a 429 is raised at once."""
    session = FakeSession(FakeResponse(503, "busy"), FakeResponse(200, "ok"))
    assert _session_client(session)._request("data/X/Y") == "ok"
    assert len(session.calls) == 2
    limited = FakeSession(FakeResponse(429, "slow down"), FakeResponse(200, "ok"))
    with pytest.raises(ABSError, match="HTTP 429"):
        _session_client(limited, max_retries=2)._request("data/X/Y")
    assert len(limited.calls) == 1


def test_rate_limit_default_and_ceiling() -> None:
    """This function checks the rate: one a second by default; slower is kept, faster raises."""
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
    """This function checks that ``None`` and ``0`` mean the limit's rate, not "no throttle"."""
    assert ABS(requests_per_second=rate)._throttle.interval == pytest.approx(1.0)


def test_every_request_waits_on_shared_throttle(sleeps: list[float]) -> None:
    """This function checks that every request, structure or data, waits; clients share one budget."""
    first = FakeSession(FakeResponse(200, "a"))
    second = FakeSession(FakeResponse(200, "b"), FakeResponse(200, "c"))
    assert _session_client(first)._request("dataflow/ABS", structure=True) == "a"
    assert not sleeps  # the first request never waits
    other = _session_client(second)
    assert other._request("dataflow/ABS/CPI/latest", structure=True) == "b"
    assert other._request("data/X/all") == "c"
    assert len(sleeps) == 2
    assert all(s == pytest.approx(1.0, abs=0.1) for s in sleeps)


def test_writers(client: ABS, tmp_path: Path) -> None:
    """This function checks the CSV, Excel, Parquet and JSON writers."""
    assert client.to_csv(tmp_path / "a.csv", CPI, CPI_KEY).exists()
    assert client.to_excel(tmp_path / "a.xlsx", CPI, CPI_KEY, tidy=True).exists()
    assert client.to_parquet(tmp_path / "a.parquet", CPI, CPI_KEY, wide=True).exists()
    path = client.to_json(tmp_path / "a.json", CPI, CPI_KEY, as_polars=True)
    records = json.loads(path.read_text("utf-8"))
    assert records[0]["region"] == "1"

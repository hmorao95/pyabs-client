"""
This module provides the fake ABS service and HTTP stubs shared by the tests.

:class:`FakeAbs` answers the client from the saved structure messages and
CSV answers in ``tests/fixtures``; :class:`FakeSession` and
:class:`FakeResponse` stand in for ``requests`` underneath the client.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the fixtures folder
from typing import Any  # For the loose query parameters

from pyabs import ABSError, parse_period  # For the service error and the bounds

FIXTURES = Path(__file__).parent / "fixtures"

CPI = "ABS,CPI"
CPI_KEY = "1.10001.10.50+1.Q"
DIMS = ["MEASURE", "INDEX", "TSEST", "REGION", "FREQ"]


def load(name: str) -> str:
    """This function reads one fixture as text."""
    return (FIXTURES / name).read_text("utf-8")


class FakeSeries:
    """
    This class is an ABS with made-up series that keeps to the key and the bounds.

    ``series`` maps a key (measure, region, frequency) to its values by period
    label. ``unit``, ``mult`` and ``base`` are the codes sent with every row;
    without ``base`` the answer has no such column.
    """

    def __init__(self, series: dict[str, dict[str, float]]) -> None:
        """This method sets up the fake."""
        self.series = series
        self.unit, self.mult, self.base = "AUD", "6", ""
        self.asked: list[tuple[str, dict[str, str]]] = []

    def request(self, path: str, params: Any = (), **_: Any) -> str:
        """This method answers one data request as ``format=csvfile`` does."""
        query, key = dict(params), path.rsplit("/", 1)[-1]
        self.asked.append((key, query))
        parts = [set(part.split("+")) - {""} for part in key.split(".")]
        first, last = query.get("startPeriod"), query.get("endPeriod")
        head = (
            "DATAFLOW,MEASURE,REGION,FREQ,TIME_PERIOD,OBS_VALUE,UNIT_MEASURE,UNIT_MULT"
        )
        lines = [f"{head},BASE_PERIOD" if self.base else head]
        for name, values in self.series.items():
            codes = name.split(".")
            if any(p and c not in p for p, c in zip(parts, codes, strict=True)):
                continue
            rows = [
                [
                    f"ABS:X(1.0.0),{','.join(codes)}",
                    label,
                    str(value),
                    self.unit,
                    self.mult,
                ]
                for label, value in values.items()
                if (first is None or parse_period(label) >= parse_period(first))
                and (last is None or parse_period(label) <= parse_period(last))
            ]
            rows = rows[-int(query.get("lastNObservations", 0)) :]
            lines += [",".join([*r, self.base] if self.base else r) for r in rows]
        return "\n".join(lines) + "\n" if len(lines) > 1 else ""


class FakeAbs:
    """This class is an in-memory stand-in for the ABS Data API."""

    def __init__(self) -> None:
        """This method sets up the fake."""
        self.data: dict[str, str] = {
            f"data/{CPI}/{CPI_KEY}": "cpi_quarterly.csv",
            f"data/{CPI}/1.10001.10.50.M+A": "cpi_mixed.csv",
        }
        self.revised = False
        self.calls: list[tuple[str, dict[str, str], bool]] = []

    def data_calls(self) -> list[tuple[str, dict[str, str]]]:
        """This method returns the data requests so far."""
        return [(p, q) for p, q, _ in self.calls if p.startswith("data/")]

    def request(
        self,
        path: str,
        params: Any = (),
        *,
        missing_ok: bool = False,
        structure: bool = False,
    ) -> str:
        """This method answers one request like the service would."""
        query = dict(params)
        self.calls.append((path, query, structure))
        if path == "dataflow/ABS":
            return load("dataflows.json")
        if path in {"dataflow/ABS/CPI/latest", "dataflow/ABS/CPI/2.0.0"}:
            if query.get("references") == "contentconstraint":
                return load("constraints_cpi.json")
            return load("structure_cpi.json")
        if path.startswith("availableconstraint/ABS,CPI/"):
            return load("available_cpi.json")
        if path in self.data:
            name = self.data[path]
            if self.revised and name == "cpi_quarterly.csv":
                name = "cpi_revised.csv"
            if query.get("format") == "csvfile" and name == "cpi_quarterly.csv":
                name = "cpi_quarterly_codes.csv"
            return load(name)
        if path.startswith("data/") and missing_ok:
            return ""
        msg = f"ABS API error (HTTP 404) for {path}: Could not find Dataflow"
        raise ABSError(msg)

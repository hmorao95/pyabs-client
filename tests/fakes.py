"""
This module provides the fake ABS service and HTTP stubs shared by the tests.

:class:`FakeAbs` answers the client from the saved structure messages and
CSV answers in ``tests/fixtures``; :class:`FakeSession` and
:class:`FakeResponse` stand in for ``requests`` underneath the client.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the fixtures folder
from typing import Any  # For the loose query parameters

from pyabs import ABSError  # For the service error

FIXTURES = Path(__file__).parent / "fixtures"

CPI = "ABS,CPI"
CPI_KEY = "1.10001.10.50+1.Q"
DIMS = ["MEASURE", "INDEX", "TSEST", "REGION", "FREQ"]


def load(name: str) -> str:
    """This function reads one fixture as text."""
    return (FIXTURES / name).read_text("utf-8")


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

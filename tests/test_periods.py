"""This module tests :mod:`pyabs.periods`: period labels, starts and bounds."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For date and datetime bounds
from typing import Any  # For bounds of other types

import numpy as np  # For numpy dates as bounds
import pandas as pd  # For the expected timestamps
import pytest  # For parametrisation and raises

from pyabs import parse_period, periods  # For the period helpers under test


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("2025", "2025-01-01"),  # also a financial year, as the README says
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
    """This function checks that each frequency's label maps to the first day of its period."""
    assert parse_period(label) == pd.Timestamp(expected)


@pytest.mark.parametrize("label", ["2024-13", "2024Q2", "2025-W53", "2024-02-30", "24"])
def test_parse_period_rejects(label: str) -> None:
    """This function checks that labels that are not periods are rejected."""
    with pytest.raises(ValueError, match="Cannot parse period"):
        parse_period(label)


def test_bounds() -> None:
    """This function checks that bounds keep their labels; dates become ISO days."""
    assert periods._bound(None, "start") is None
    assert periods._bound(" 2024-q2 ", "start") == "2024-Q2"
    assert periods._bound(dt.date(2024, 6, 3), "start") == "2024-06-03"
    assert (
        periods._bound(dt.datetime(2024, 6, 3, 15, 0, tzinfo=dt.UTC), "end")
        == "2024-06-03"
    )
    with pytest.raises(ValueError, match=r"end='June' is not a period"):
        periods._bound("June", "end")
    assert periods._period_after("2024-Q4") == pd.Timestamp("2025-01-01")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("20261101", "2026-11-01"),
        (20261101, "2026-11-01"),
        ("2026-11-01T00:00:00Z", "2026-11-01"),
        ("2026-11-01 10:30", "2026-11-01"),
        ("2026/11/01", "2026-11-01"),
        ("30/11/2026", "2026-11-30"),
        ("11/30/2026", "2026-11-30"),
        ("30.11.2026", "2026-11-30"),
        ("11-11-2026", "2026-11-11"),
        (np.datetime64("2026-11-01"), "2026-11-01"),
        (np.datetime64("2026-11-01", "ns"), "2026-11-01"),
        (pd.Timestamp("2026-11-01"), "2026-11-01"),
        ("2026-W43", "2026-W43"),
        (2026, "2026"),
    ],
)
def test_bound_with_one_reading(value: Any, expected: str) -> None:
    """This function checks that a date that can be read in one way is accepted."""
    assert periods._bound(value, "start") == expected


@pytest.mark.parametrize("value", ["01/11/2026", "1-11-2026", "11.01.2026"])
def test_bound_with_two_readings(value: str) -> None:
    """This function checks that the message gives both readings in the form to use."""
    with pytest.raises(ValueError, match="can be 2026-01-11 or 2026-11-01; write"):
        periods._bound(value, "start")


@pytest.mark.parametrize(
    "value",
    ["31/02/2026", "2026/30/11", "01/11/26", "202611", "2026Q3", "2026W43",
     "1 Nov 2026", "",
     pd.NaT, np.datetime64("NaT")],
)  # fmt: skip
def test_bound_that_is_no_date(value: Any) -> None:
    """This function checks that everything else is refused with the forms to use."""
    with pytest.raises(ValueError, match=r"^end=.* is not a period; use 2024"):
        periods._bound(value, "end")

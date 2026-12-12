"""Tests for :mod:`pyabs.periods`: period labels, starts and bounds."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import pytest

from pyabs import parse_period, periods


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

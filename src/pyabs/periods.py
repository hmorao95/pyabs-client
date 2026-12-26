"""
This module handles SDMX time periods: parsing labels, period starts, lengths and bounds.

Pure helpers, no HTTP.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import contextlib  # For skipping days that do not exist
import datetime as dt  # For period start dates
import re  # For matching period labels
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pandas as pd  # For period lengths and timestamps

if TYPE_CHECKING:
    # Imported only for type checking; these names are used purely in annotations.
    from collections.abc import Callable  # For the period parser type


# Period labels, by frequency.
_YEAR = re.compile(r"^(\d{4})(?:-A1)?$")
_HALF = re.compile(r"^(\d{4})-S([12])$")
_QUARTER = re.compile(r"^(\d{4})-Q([1-4])$")
_MONTH = re.compile(r"^(\d{4})-M?(0[1-9]|1[0-2])$")
_WEEK = re.compile(r"^(\d{4})-W(\d{2})$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# A day in figures as a bound: the year first, or last.
_YEAR_FIRST = re.compile(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$")
_YEAR_LAST = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})$")

# Each label pattern with the first day of its period.
_PERIODS: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], dt.date]], ...] = (
    (_YEAR, lambda m: dt.date(int(m[1]), 1, 1)),
    (_HALF, lambda m: dt.date(int(m[1]), 6 * int(m[2]) - 5, 1)),
    (_QUARTER, lambda m: dt.date(int(m[1]), 3 * int(m[2]) - 2, 1)),
    (_MONTH, lambda m: dt.date(int(m[1]), int(m[2]), 1)),
    (_WEEK, lambda m: dt.date.fromisocalendar(int(m[1]), int(m[2]), 1)),
    (_DAY, lambda m: dt.date.fromisoformat(m[0])),
)

# Each label pattern with the length of its period.
_LENGTHS: tuple[tuple[re.Pattern[str], pd.DateOffset], ...] = (
    (_YEAR, pd.DateOffset(years=1)),
    (_HALF, pd.DateOffset(months=6)),
    (_QUARTER, pd.DateOffset(months=3)),
    (_MONTH, pd.DateOffset(months=1)),
    (_WEEK, pd.DateOffset(days=7)),
    (_DAY, pd.DateOffset(days=1)),
)


# --------------------------------------------------------------------------- #
# Periods
# --------------------------------------------------------------------------- #
def _period_start(label: object) -> pd.Timestamp | None:
    """
    This function returns the first day of a period label, or ``None`` if it is not one.

    Args:
        label (object): A label such as ``2024``, ``2024-S2``, ``2024-Q3``,
            ``2024-07``, ``2024-M07``, ``2024-W27`` or ``2024-07-01``.

    Returns:
        pd.Timestamp | None: The period's first day (a week starts on its ISO
        Monday), or ``None``.
    """
    text = str(label).strip().upper()
    for pattern, first_day in _PERIODS:
        if m := pattern.match(text):
            try:
                return pd.Timestamp(first_day(m))
            except ValueError:  # week 53 of a 52-week year, 2024-02-30
                return None
    return None


def parse_period(label: str) -> pd.Timestamp:
    """
    This function turns an SDMX period label into the first day of the period.

    The labels follow the frequency: ``2024`` (annual), ``2024-S1``
    (half-year), ``2024-Q2`` (quarter), ``2024-06`` or ``2024-M06`` (month),
    ``2024-W23`` (ISO week, which starts on Monday) and ``2024-06-03`` (day).
    A plain year starts on 1 January here, although a few ABS dataflows use it
    for a year from July to June (see :meth:`ABS.data`).

    Args:
        label (str): The label.

    Returns:
        pd.Timestamp: The period start.

    Raises:
        ValueError: If ``label`` is not a period label.
    """
    start = _period_start(label)
    if start is None:
        msg = (
            f"Cannot parse period {label!r}; use 2024, 2024-S1, 2024-Q2, "
            "2024-06, 2024-W23 or 2024-06-03."
        )
        raise ValueError(msg)
    return start


def _period_after(label: str) -> pd.Timestamp:
    """
    This function returns the first day after the period of a label.

    An end bound covers its whole period: ``end="2024"`` runs to the end of
    2024, so the day after is 2025-01-01.

    Args:
        label (str): A period label, already checked (see :func:`_bound`).

    Returns:
        pd.Timestamp: The first day of the next period.
    """
    start = parse_period(label)
    text = label.strip().upper()
    length = next(step for pattern, step in _LENGTHS if pattern.match(text))
    return start + length


def _days(text: str) -> set[dt.date]:
    """
    This function lists the days that a date in figures can mean.

    Args:
        text (str): Such as ``20261101``, ``2026-11-01T00:00:00Z``,
            ``2026/11/01``, ``30/11/2026`` or ``01/11/2026``.

    Returns:
        set[dt.date]: One day; two if day and month could change places;
        none if the text is not such a date.
    """
    if m := _YEAR_FIRST.match(text):
        orders = [(m[1], m[2], m[3])]
    elif m := _YEAR_LAST.match(text):
        orders = [(m[3], m[2], m[1]), (m[3], m[1], m[2])]
    else:
        if "W" in text:  # 2024W23 would be read as the Monday of the week
            return set()
        try:
            return {dt.datetime.fromisoformat(text).date()}
        except ValueError:
            return set()
    days = set()
    for year, month, day in orders:
        with contextlib.suppress(ValueError):  # no such day, as in month 30
            days.add(dt.date(int(year), int(month), int(day)))
    return days


def _bound(value: str | dt.date | None, name: str) -> str | None:
    """
    This function checks a ``start``/``end`` argument and returns it as the service expects it.

    Args:
        value (str | dt.date | None): A period label, a date, or a date in
            figures that can be read in one way.
        name (str): The argument name, for the error message.

    Returns:
        str | None: The label (dates in ISO form), or ``None``.

    Raises:
        ValueError: If the value is neither, or a date with two readings.
    """
    if value is None:
        return None
    if isinstance(value, dt.date) and not pd.isna(value):
        day = value.date() if isinstance(value, dt.datetime) else value
        return day.isoformat()
    label = str(value).strip().upper()  # a numpy date gives its ISO text
    if _period_start(label) is not None:
        return label
    days = sorted(_days(label))
    if len(days) == 1:
        return days[0].isoformat()
    if days:
        msg = f"{name}={value!r} can be {days[0]} or {days[1]}; write it in that form."
        raise ValueError(msg)
    msg = (
        f"{name}={value!r} is not a period; use 2024, 2024-S1, 2024-Q2, "
        "2024-06, 2024-W23 or 2024-06-03."
    )
    raise ValueError(msg)

"""
This module handles incremental updates: the look-back window and the update behind ``update_csv``.

Pure helpers, no HTTP.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import math  # For comparing values as shares of each other
import numbers  # For accepting numpy integers as days
from pathlib import Path  # For telling a path from a frame
from typing import TYPE_CHECKING, Any  # For type-only imports and loose options

import pandas as pd  # For reading stored CSVs and their dates
from wrapkit.incremental import (
    SchemaChangeError,  # For refusing a file with other columns
    key_strings,  # For spelling codes that pandas read as numbers
    read_existing,  # For reading the stored CSV
    select_new,  # For picking new and revised rows
    upsert,  # For merging fresh rows over held ones
)
from wrapkit.log import package_logger  # For the package logger

from pyabs.files import _write_file  # For writing the updated CSV
from pyabs.frames import (
    _DATE,  # For the date column name
    _KEY,  # For the key column name
    _LABEL,  # For the label column suffix
    _PERIOD,  # For the period column name
    _VALUE,  # For the value column name
    _dimension_columns,  # For a frame's dimension columns
)

if TYPE_CHECKING:
    import datetime as dt  # For the look-back start type
    from collections.abc import Mapping, Sequence  # For the options and key types

# The package logger (the same one the client logs to); see
# :mod:`pyabs.client`.
_log = package_logger("pyabs")

# The tidy shape's compared columns.
_TIDY_VALUES = ("value", "unit")

# The columns read as numbers from a stored CSV, one in each shape; attributes
# stay text.
_NUMBERS = (_VALUE, "value")

# The columns that say what the values of a series are measured in. The ABS
# keeps the key when it converts a series, so a code that the stored rows of a
# series do not have means a conversion. The tidy shape has only ``unit``.
_MEASURED_IN = ("unit", "unit_measure", "unit_mult", "base_period")

# When the columns do not tell, the values do (see :func:`_one_factor`).
# Shifts are logarithms, so 0.01 is about one per cent.
_LEAST_SHIFT = 0.001  # less is taken for a revision
_CLEAR_SHIFT = 0.01  # enough for one value to raise the question
_EXACT = 0.1  # the values differ by a tenth of the shift: one factor
_LOOSE = 0.5  # by half of it: one factor and revisions
_FEW = 3  # the least number of values that show a factor
_MANY = 7  # the number that shows it through revisions

# In a key for several series, a dimension with more codes than this becomes a
# wildcard, which keeps the key short.
_MAX_CODES = 30

# The most series a message names.
_MAX_NAMES = 5

# Days re-fetched before the earliest last stored date on an update. ABS
# seasonally adjusted series are revised at every release, original series
# less often; two years covers most revisions.
_LOOKBACK_DAYS = 730


def _stored_rows(existing: pd.DataFrame | str | Path, *, tidy: bool) -> pd.DataFrame:
    """
    This function reads the rows of an extract and checks their shape.

    Args:
        existing (pd.DataFrame | str | Path): The extract, or the path of its
            CSV.
        tidy (bool): Whether it should be in the tidy shape.

    Returns:
        pd.DataFrame: The rows, everything but the values as text. Without
        columns when nothing is stored: no file, or a file without a line of
        data (an export of a key without observations).
    """
    try:
        prior = read_existing(existing, pd.DataFrame(), _NUMBERS)
    except pd.errors.EmptyDataError:  # only a line break
        return pd.DataFrame()
    if prior.empty:
        return pd.DataFrame()
    if isinstance(existing, (str, Path)):
        return _checked(prior, existing, tidy=tidy)
    # pandas.read_csv reads a code such as 25 (or, next to an empty cell, 25.0)
    # as a number, and with dtype=str the values as text.
    for column in prior.columns.difference([_DATE]):
        if column in _NUMBERS:
            prior[column] = pd.to_numeric(prior[column], errors="coerce")
        elif pd.api.types.is_numeric_dtype(prior[column]):
            text = key_strings(prior, [column], date_cols=())[column]
            prior[column] = text.mask(text.eq(""))
    return _checked(prior, "The existing extract", tidy=tidy)


def _lookback_start(stored: pd.DataFrame, days: int, *, tidy: bool) -> dt.date | None:
    """
    This function returns where a look-back re-fetch of a stored extract starts.

    Each series' last stored date is found (by ``key`` in the long shape, by
    the dimensions in the tidy one); the earliest of them, less ``days``, is
    the start, so a series that lags the others is re-read too. Projections
    end years ahead; the days then count from today. Every 365
    days go back one calendar year, so that a window of two years keeps three
    values of an annual series when it crosses a 29 February.

    Args:
        stored (pd.DataFrame): The stored rows.
        days (int): The look-back in days.
        tidy (bool): Whether the extract is in the tidy shape.

    Returns:
        dt.date | None: The start, or ``None`` when no dates are stored.

    Raises:
        TypeError: If ``days`` is not a whole number.
        ValueError: If ``days`` is negative.
    """
    if isinstance(days, bool) or not isinstance(days, numbers.Integral):
        msg = f"lookback_days must be a whole number of days, got {days!r}."
        raise TypeError(msg)
    if days < 0:
        msg = f"lookback_days must be zero or more, got {days!r}."
        raise ValueError(msg)
    last = _dates(stored).groupby(_series(stored, tidy=tidy)).max().dropna()
    if last.empty:
        return None
    newest = min(last.min(), pd.Timestamp.now().normalize())
    years, rest = divmod(int(days), 365)
    return (newest - pd.DateOffset(years=years, days=rest)).date()


def _dates(frame: pd.DataFrame) -> pd.Series:
    """
    This function returns the dates of an extract as timestamps.

    Args:
        frame (pd.DataFrame): Stored or fetched rows.

    Returns:
        pd.Series: The dates without a time zone, missing where a row has
        none.
    """
    return pd.to_datetime(frame[_DATE], format="ISO8601").dt.tz_localize(None)


def _series(frame: pd.DataFrame, *, tidy: bool) -> pd.Series:
    """
    This function names the series of each row by its key.

    Args:
        frame (pd.DataFrame): Stored or fetched rows, at least one.
        tidy (bool): Whether they are in the tidy shape, where the dimensions
            joined by dots give the key.

    Returns:
        pd.Series: The keys, same index.
    """
    if not tidy:
        return frame[_KEY].astype(str)
    dims = [c for c in frame.columns if c not in {_DATE, *_TIDY_VALUES}]
    codes = frame[dims].fillna("").astype(str)
    return codes[dims[0]].str.cat(codes[dims[1:]], sep=".")


def _check_columns(path: Path, prior: pd.DataFrame, fresh: pd.DataFrame) -> None:
    """
    This function refuses to merge rows into a file that has other columns.

    Args:
        path (Path): The stored CSV.
        prior (pd.DataFrame): Its rows; nothing is checked without rows.
        fresh (pd.DataFrame): The fetched rows.

    Raises:
        SchemaChangeError: If the columns differ.
    """
    if prior.empty or set(prior.columns) == set(fresh.columns):
        return
    added = [c for c in fresh.columns if c not in prior.columns]
    lost = [c for c in prior.columns if c not in fresh.columns]
    msg = (
        f"{path} has other columns than the fetched rows, which add {added} "
        f"and lack {lost}. Use the same key, shape and labels as in the first "
        "run, or write to another file."
    )
    raise SchemaChangeError(msg)


def _added(prior: pd.DataFrame, fresh: pd.DataFrame, *, tidy: bool) -> list[str]:
    """
    This function lists the fetched series that an extract does not hold.

    Args:
        prior (pd.DataFrame): The stored rows.
        fresh (pd.DataFrame): The fetched rows.
        tidy (bool): Whether both are in the tidy shape.

    Returns:
        list[str]: Their keys.
    """
    return sorted(set(_series(fresh, tidy=tidy)) - set(_series(prior, tidy=tidy)))


def _converted(
    prior: pd.DataFrame, fresh: pd.DataFrame, *, tidy: bool
) -> tuple[list[str], list[str]]:
    """
    This function finds the series that the ABS moved to another unit or reference period.

    A new reference year multiplies every level of a chain volume series,
    also the quarters before the window that is read again, under the same
    key. An index has the code of its base period in the long shape; volumes
    (``ANA_AGG``) have no such column, and the tidy shape has only the unit.
    So a new code tells, and otherwise the values themselves.

    Args:
        prior (pd.DataFrame): The stored rows.
        fresh (pd.DataFrame): The fetched rows.
        tidy (bool): Whether both are in the tidy shape.

    Returns:
        tuple[list[str], list[str]]: The keys of the converted series, and of
        those that may be, or have only been revised.
    """
    then, now = _series(prior, tidy=tidy), _series(fresh, tidy=tidy)
    converted: set[str] = set()
    for column in (c for c in _MEASURED_IN if c in fresh.columns):
        old = set(zip(then, prior[column].fillna(""), strict=True))
        coded = {series for series, code in old if code}
        converted.update(
            series
            for series, code in set(zip(now, fresh[column].fillna(""), strict=True))
            if code and series in coded and (series, code) not in old
        )
    value = "value" if tidy else _VALUE
    old_values = pd.DataFrame({"at": _dates(prior), "of": then, "old": prior[value]})
    new_values = pd.DataFrame({"at": _dates(fresh), "of": now, "new": fresh[value]})
    both = old_values.merge(new_values, on=["of", "at"]).dropna()
    unclear: set[str] = set()
    for series, rows in both.groupby("of").indices.items():
        found = _one_factor(*(both[c].iloc[rows].tolist() for c in ("old", "new")))
        if found:
            converted.add(str(series))
        elif found is None:
            unclear.add(str(series))
    return sorted(converted), sorted(unclear - converted)


def _one_factor(old: Sequence[float], new: Sequence[float]) -> bool | None:
    """
    This function tells whether one factor turned the old values of a series into the new ones.

    The factor is the ratio of the sums, and the shift is its logarithm. The
    answer is yes when each value agrees with the factor, after what rounding
    explains,

    * to a tenth of the shift, with at least three values, or
    * to half of the shift, with at least seven values and a shift of at least
      one per cent: the ABS often revises the last years in the release that
      moves the reference year.

    Larger revisions leave it open, as long as every value moved in the same
    direction. The answer is no for a shift of up to 0.1 per cent, and when a
    value stayed as it was or moved the other way. Zeros say nothing. Of
    values so small that rounding hides the shift, more than half must have
    moved in its direction.

    Args:
        old (Sequence[float]): The stored values.
        new (Sequence[float]): The fetched values of the same dates.

    Returns:
        bool | None: ``None`` if it is open: three values or more moved in one
        direction, or fewer by one per cent or more.
    """
    pairs = [(a, b) for a, b in zip(old, new, strict=True) if a]
    total = sum(abs(a) for a, _ in pairs)
    factor = sum(abs(b) for _, b in pairs) / total if pairs else 0.0
    shift = abs(math.log(factor)) if factor else 0.0
    if shift <= _LEAST_SHIFT:
        return False
    steps = _rounding([b for _, b in pairs]) + factor * _rounding([a for a, _ in pairs])
    moved = 0
    distances = []
    for a, b in pairs:
        size = factor * abs(a)
        with_it = a * b > 0 and (abs(b) > abs(a) if factor > 1 else abs(b) < abs(a))
        moved += with_it
        if 2 * steps > shift * size:  # rounding hides the shift
            continue
        if not with_it:
            return False
        distances.append(abs(math.log(abs(b) / size)) - steps / 2 / size)
    agree = max(distances, default=math.inf) / shift
    if agree <= _EXACT and len(distances) >= _FEW:
        return True
    if agree <= _LOOSE and len(distances) >= _MANY and shift >= _CLEAR_SHIFT:
        return True
    enough = moved >= _FEW or shift >= _CLEAR_SHIFT
    return None if enough and 2 * moved > len(pairs) else False


def _rounding(values: Sequence[float]) -> float:
    """
    This function finds the step that values are rounded to.

    Args:
        values (Sequence[float]): The values.

    Returns:
        float: 0.1 for one decimal, 1 for whole numbers, 100 for whole
        hundreds; 0 for values with more than ten decimals.
    """
    for decimals in range(-6, 11):
        if all(round(v, decimals) == v for v in values):
            return float(10.0**-decimals)
    return 0.0


def _left_behind(
    prior: pd.DataFrame, fresh: pd.DataFrame, series: Sequence[str], *, tidy: bool
) -> pd.Series:
    """
    This function finds the stored rows of some series that the fetched rows do not replace.

    Args:
        prior (pd.DataFrame): The stored rows.
        fresh (pd.DataFrame): The fetched rows.
        series (Sequence[str]): The keys of the series.
        tidy (bool): Whether both are in the tidy shape.

    Returns:
        pd.Series: The dates of those rows.
    """
    then = pd.MultiIndex.from_arrays([_series(prior, tidy=tidy), _dates(prior)])
    now = pd.MultiIndex.from_arrays([_series(fresh, tidy=tidy), _dates(fresh)])
    mine = then.get_level_values(0).isin(list(series))
    return _dates(prior)[mine & ~then.isin(now)]


def _with_rows(fresh: pd.DataFrame, more: pd.DataFrame, *, tidy: bool) -> pd.DataFrame:
    """
    This function puts the longer history of some series in place of their rows in the window.

    Args:
        fresh (pd.DataFrame): The rows of the look-back window.
        more (pd.DataFrame): Every row of some of its series.
        tidy (bool): Whether both are in the tidy shape.

    Returns:
        pd.DataFrame: The rows of both, one per series and date.
    """
    if more.empty:
        return fresh
    kept = ~_series(fresh, tidy=tidy).isin(_series(more, tidy=tidy))
    if not kept.any():
        return more
    return pd.concat([fresh[kept], more], ignore_index=True)


def _series_key(series: Sequence[str]) -> str:
    """
    This function builds one key that asks for several series.

    Args:
        series (Sequence[str]): Their keys.

    Returns:
        str: The codes of each dimension joined by ``+``, or a wildcard for
        an empty code or more than ``_MAX_CODES`` codes. It may match other
        series too.
    """
    parts = [
        sorted(set(codes))
        for codes in zip(*(s.split(".") for s in series), strict=True)
    ]
    return ".".join(
        "" if "" in codes or len(codes) > _MAX_CODES else "+".join(codes)
        for codes in parts
    )


def _names(series: Sequence[str]) -> str:
    """
    This function lists series for a message.

    Args:
        series (Sequence[str]): Their keys.

    Returns:
        str: The first few, and the number of the others.
    """
    named = ", ".join(series[:_MAX_NAMES])
    others = len(series) - _MAX_NAMES
    return f"{named} and {others} more" if others > 0 else named


def _apply_update(
    path: Path, prior: pd.DataFrame, fresh: pd.DataFrame, *, tidy: bool
) -> pd.DataFrame:
    """
    This function creates a CSV extract or merges fetched rows into it.

    Rows are keyed by the series key and date (in the tidy shape, the
    dimensions and date) and sorted by that key; a change in a compared
    column is a revision. The file is written with the same bytes on every
    run.

    wrapkit's ``update_frame`` takes the same steps, but up to wrapkit 0.11.8
    it fails on a column called ``index``, which the CPI has in the tidy
    shape (its dimension ``INDEX``).

    Args:
        path (Path): The CSV to create or update.
        prior (pd.DataFrame): Its rows (see :func:`_stored_rows`).
        fresh (pd.DataFrame): The fetched observations (not empty).
        tidy (bool): Whether the extract is in the tidy shape.

    Returns:
        pd.DataFrame: The rows added or revised (all of ``fresh`` when the
        file was created).
    """
    keys, values = _key_value(fresh, tidy=tidy)
    created = prior.empty
    if created:
        prior = fresh.iloc[:0]
    changes = select_new(fresh, prior, keys, values)
    if changes.empty:
        _log.info("%s is already up to date", path)
        return changes
    merged = upsert(prior, fresh, keys)
    _write_file(merged, path, "csv")
    if created:
        _log.info("Created %s with %d rows", path, len(merged))
    else:
        _log.info(
            "Upserted %d new/revised rows into %s (%d rows total)",
            len(changes), path, len(merged),
        )  # fmt: skip
    return changes


def _no_wide(kwargs: Mapping[str, Any]) -> None:
    """
    This function refuses the wide shape for incremental updates.

    Args:
        kwargs (Mapping[str, Any]): The :meth:`ABS.data` arguments.

    Raises:
        ValueError: If ``wide`` is set.
    """
    if kwargs.get("wide"):
        msg = "Incremental updates keep the long or tidy shape, not wide=True."
        raise ValueError(msg)


def _key_value(fresh: pd.DataFrame, *, tidy: bool) -> tuple[list[str], list[str]]:
    """
    This function returns the key and compared columns of an extract.

    Args:
        fresh (pd.DataFrame): A freshly fetched frame.
        tidy (bool): Whether it is in the tidy shape.

    Returns:
        tuple[list[str], list[str]]: Key columns and value columns.
    """
    if tidy:
        dims = [c for c in fresh.columns if c not in {_DATE, *_TIDY_VALUES}]
        return [*dims, _DATE], list(_TIDY_VALUES)
    dims = _dimension_columns(fresh)
    fixed = {_KEY, _PERIOD, _DATE, *dims, *(f"{d}{_LABEL}" for d in dims)}
    return [_KEY, _DATE], [c for c in fresh.columns if c not in fixed]


def _checked(prior: pd.DataFrame, path: str | Path, *, tidy: bool) -> pd.DataFrame:
    """
    This function checks that a stored extract has the shape being updated.

    Args:
        prior (pd.DataFrame): The stored rows.
        path (str | Path): Their file (or a description of them).
        tidy (bool): Whether the update is in the tidy shape.

    Returns:
        pd.DataFrame: ``prior`` unchanged.

    Raises:
        ValueError: If the file is in the other shape.
    """
    column = "value" if tidy else _VALUE
    if column not in prior.columns:
        shape = "tidy" if tidy else "long"
        msg = f"{path} has no {column!r} column; is it a {shape} extract?"
        raise ValueError(msg)
    return prior

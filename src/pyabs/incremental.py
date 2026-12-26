"""
This module handles incremental updates: the look-back window and the update behind ``update_csv``.

Pure helpers, no HTTP.
"""

from __future__ import annotations  # For postponed evaluation of annotations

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
    from collections.abc import Mapping  # For the options type

# The package logger (the same one the client logs to); see
# :mod:`pyabs.client`.
_log = package_logger("pyabs")

# The tidy shape's compared columns.
_TIDY_VALUES = ("value", "unit")

# The columns read as numbers from a stored CSV, one in each shape; attributes
# stay text.
_NUMBERS = (_VALUE, "value")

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
            prior[column] = text.mask(text == "")
    return _checked(prior, "The existing extract", tidy=tidy)


def _lookback_start(stored: pd.DataFrame, days: int, *, tidy: bool) -> dt.date | None:
    """
    This function returns where a look-back re-fetch of a stored extract starts.

    Each series' last stored date is found (by ``key`` in the long shape, by
    the dimensions in the tidy one); the earliest of them, less ``days``, is
    the start, so a series that lags the others is re-read too.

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
    series = (
        [c for c in stored.columns if c not in {_DATE, *_TIDY_VALUES}]
        if tidy
        else [_KEY]
    )
    dates = pd.to_datetime(stored[_DATE], format="ISO8601")
    last = dates.groupby([stored[c].fillna("") for c in series]).max().dropna()
    if last.empty:
        return None
    return (last.min() - pd.Timedelta(days=days)).date()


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

    Raises:
        SchemaChangeError: If the stored rows have other columns.
    """
    keys, values = _key_value(fresh, tidy=tidy)
    created = prior.empty
    if created:
        prior = fresh.iloc[:0]
    if set(prior.columns) != set(fresh.columns):
        added = [c for c in fresh.columns if c not in prior.columns]
        lost = [c for c in prior.columns if c not in fresh.columns]
        msg = (
            f"{path} has other columns than the fetched rows, which add {added} "
            f"and lack {lost}. Use the same key, shape and labels as in the first "
            "run, or write to another file."
        )
        raise SchemaChangeError(msg)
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

"""
This module provides DataFrame helpers: reading the CSV answers, typing, the tidy and wide shapes.

Pure helpers, no HTTP.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import io  # For reading CSV answers from text
import math  # For telling NaN cells apart
from itertools import starmap  # For pairing each unit with its multiplier
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pandas as pd  # For building and typing the frames
from wrapkit.frames import empty_tidy, tidy_frame  # For the shared tidy shape

from pyabs.exceptions import ABSError  # For the not-SDMX-CSV error
from pyabs.periods import _period_start  # For each period's first day

if TYPE_CHECKING:
    from collections.abc import Sequence  # For the header type

# The columns the long frame always has besides the dimensions and attributes.
_KEY = "key"
_PERIOD = "time_period"
_DATE = "date"
_VALUE = "obs_value"

# Suffix of the label column next to each code column.
_LABEL = "_label"

# The leading columns of an SDMX-CSV 2.0 answer, before the components.
_HEADER = ("STRUCTURE", "STRUCTURE_ID", "STRUCTURE_NAME", "ACTION")

# The words for common UNIT_MULT powers of ten.
_MULTIPLIERS = {
    "1": "tens",
    "2": "hundreds",
    "3": "thousands",
    "6": "millions",
    "9": "billions",
    "12": "trillions",
    "-2": "hundredths",
    "-3": "thousandths",
}

# Columns the CLI prints for the long shape, when present.
_MAIN_COLUMNS = (_KEY, _PERIOD, _VALUE, "obs_status", "unit_measure", "unit_mult")


# --------------------------------------------------------------------------- #
# Frames
# --------------------------------------------------------------------------- #
def _read_csv(text: str) -> pd.DataFrame:
    """
    This function reads an SDMX-CSV answer as text, keeping its header as written.

    Only empty cells count as missing: ``NA`` could be a code.

    Args:
        text (str): The CSV body; empty for a query without observations.

    Returns:
        pd.DataFrame: Every column as text (missing cells as NaN); the header
        row is the first row, so repeated label names survive.
    """
    if not text.strip():
        return pd.DataFrame()
    return pd.read_csv(
        io.StringIO(text), dtype=str, keep_default_na=False, na_values=[""],
        header=None,
    )  # fmt: skip


def _columns(header: Sequence[str]) -> tuple[list[str], list[str], bool]:
    """
    This function names the columns of an SDMX-CSV answer.

    ``csvfilewithlabels`` is SDMX-CSV 2.0: after ``STRUCTURE``,
    ``STRUCTURE_ID``, ``STRUCTURE_NAME`` and ``ACTION`` come the components
    (the dimensions, ``TIME_PERIOD``, ``OBS_VALUE``, then the attributes),
    each followed by a column of its labels headed by the concept's name.
    ``csvfile`` is SDMX-CSV 1.0: ``DATAFLOW``, then the components alone.

    Args:
        header (Sequence[str]): The header row.

    Returns:
        tuple[list[str], list[str], bool]: The new column names (lower-case
        ids, ``<id>_label`` for label columns, ``""`` for the leading
        columns), the dimension ids in key order, and whether labels are
        present.

    Raises:
        ABSError: If the header is not SDMX-CSV.
    """
    cells = [str(c).strip() for c in header]
    if (
        not cells
        or cells[0] not in {_HEADER[0], "DATAFLOW"}
        or "TIME_PERIOD" not in cells
    ):
        msg = (
            f"Unexpected answer from the ABS (not SDMX-CSV): {','.join(cells)[:200]!r}"
        )
        raise ABSError(msg)
    labels = _HEADER[2] in cells[:3]
    lead = cells.index(_HEADER[3]) + 1 if _HEADER[3] in cells[:4] else 1
    names = [""] * lead
    dims: list[str] = []
    in_dims = True
    step = 2 if labels else 1
    for i in range(lead, len(cells), step):
        cid = cells[i]
        if cid == "TIME_PERIOD":
            in_dims = False
        elif in_dims:
            dims.append(cid.lower())
        names.append(cid.lower())
        if labels:
            names.append(f"{cid.lower()}{_LABEL}")
    return names[: len(cells)], dims, labels


def _no_rows() -> pd.DataFrame:
    """
    This function returns the long frame of an answer without observations.

    Returns:
        pd.DataFrame: No rows, and the columns that every long frame has.
    """
    kinds = {_KEY: "str", _PERIOD: "str", _DATE: "datetime64[ns]", _VALUE: "float64"}
    return pd.DataFrame({name: pd.Series(dtype=kind) for name, kind in kinds.items()})


def _typed(text: str) -> tuple[pd.DataFrame, list[str]]:
    """
    This function builds the typed long frame from an SDMX-CSV answer.

    One row per series and observation: ``key`` (the dimension codes joined
    by dots), each dimension's code and (with labels) its label, the raw
    ``time_period``, ``date`` (the period start), ``obs_value`` (float) and
    every attribute's code and label, as text. Rows are sorted by key, then
    date.

    Args:
        text (str): The CSV body.

    Returns:
        tuple[pd.DataFrame, list[str]]: The rows (see :func:`_no_rows` for no
        observations) and the dimension columns.
    """
    raw = _read_csv(text)
    if raw.empty:
        return _no_rows(), []
    names, dims, _ = _columns(raw.iloc[0].fillna("").tolist())
    frame = raw.iloc[1:].copy()
    frame.columns = pd.Index(names)
    frame = frame.loc[
        :,
        [
            n
            for n in names
            if n and n not in {f"{_PERIOD}{_LABEL}", f"{_VALUE}{_LABEL}"}
        ],
    ]
    if frame.empty:
        return _no_rows(), dims
    key = frame[dims].fillna("").astype(str).agg(".".join, axis=1) if dims else ""
    frame.insert(0, _KEY, key)
    labels = frame[_PERIOD].astype(str)
    starts = {label: _period_start(label) for label in labels.unique()}
    dates = pd.to_datetime(labels.map(starts)).astype("datetime64[ns]")
    frame.insert(list(frame.columns).index(_PERIOD) + 1, _DATE, dates)
    frame[_VALUE] = pd.to_numeric(frame[_VALUE], errors="coerce").astype("float64")
    frame = frame.sort_values([_KEY, _DATE], kind="stable").reset_index(drop=True)
    return frame, dims


def _cell(value: object) -> str:
    """
    This function returns a cell as trimmed text, with missing values as ``""``.

    Args:
        value (object): A cell (text, NaN, ``pd.NA`` or ``None``).

    Returns:
        str: The text.
    """
    if (
        value is None
        or value is pd.NA
        or (isinstance(value, float) and math.isnan(value))
    ):
        return ""
    return str(value).strip()


def _unit_label(unit: object, mult: object) -> object:
    """
    This function combines ``UNIT_MEASURE`` and ``UNIT_MULT`` into the tidy ``unit``.

    Args:
        unit (object): The ``UNIT_MEASURE`` code (``AUD``, ``IN``) or NaN.
        mult (object): The ``UNIT_MULT`` power of ten (``6``) or NaN.

    Returns:
        object: ``AUD`` for a multiplier of 0 or none, ``AUD millions`` for
        6, ``AUD x 10^5`` for a power without a word; NA without a unit.
    """
    code, power = _cell(unit), _cell(mult)
    if not code:
        return pd.NA
    if power in {"", "0"}:
        return code
    word = _MULTIPLIERS.get(power, f"x 10^{power}")
    return f"{code} {word}"


def _dimension_columns(frame: pd.DataFrame) -> list[str]:
    """
    This function returns a long frame's dimension columns.

    They sit between ``key`` and ``time_period``, each code column possibly
    followed by its label column.

    Args:
        frame (pd.DataFrame): A long frame.

    Returns:
        list[str]: The dimension code columns in key order (empty without
        rows).
    """
    if frame.empty or _KEY not in frame.columns or _PERIOD not in frame.columns:
        return []
    cols = list(frame.columns)
    middle = cols[cols.index(_KEY) + 1 : cols.index(_PERIOD)]
    return [c for c in middle if not c.endswith(_LABEL)]


def _to_tidy(frame: pd.DataFrame) -> pd.DataFrame:
    """
    This function reshapes a long frame to the tidy shape.

    Columns ``date``, the key's dimensions (their codes), ``value`` and
    ``unit`` (``UNIT_MEASURE`` with ``UNIT_MULT`` folded in, see
    :func:`_unit_label`). Rows are sorted by the dimensions, then date.

    Args:
        frame (pd.DataFrame): The typed long frame.

    Returns:
        pd.DataFrame: The tidy frame.
    """
    dims = _dimension_columns(frame)
    if frame.empty:
        return empty_tidy(dims)
    mult = (
        frame["unit_mult"]
        if "unit_mult" in frame.columns
        else pd.Series(pd.NA, index=frame.index)
    )
    units = (
        list(starmap(_unit_label, zip(frame["unit_measure"], mult, strict=True)))
        if "unit_measure" in frame.columns
        else [pd.NA] * len(frame)
    )
    long = pd.DataFrame(
        {
            _DATE: frame[_DATE].to_numpy(),
            **{d: frame[d].to_numpy() for d in dims},
            "value": frame[_VALUE].to_numpy(),
            "unit": units,
        }
    )
    return tidy_frame(long, dims)


def _to_wide(frame: pd.DataFrame) -> pd.DataFrame:
    """
    This function pivots a long frame to one column per series key.

    Args:
        frame (pd.DataFrame): The typed long frame.

    Returns:
        pd.DataFrame: ``date`` and one float column per key, sorted by date.
    """
    if frame.empty:
        return pd.DataFrame({_DATE: pd.Series(dtype="datetime64[ns]")})
    wide = frame.pivot_table(
        index=_DATE, columns=_KEY, values=_VALUE, aggfunc="last", dropna=False
    )
    wide.columns.name = None
    return wide.reset_index()


def _main_columns(frame: pd.DataFrame) -> list[str]:
    """
    This function picks the columns the CLI prints for a long frame.

    Args:
        frame (pd.DataFrame): A long frame.

    Returns:
        list[str]: Key, period, value, status, unit and multiplier, when
        present.
    """
    return [c for c in _MAIN_COLUMNS if c in frame.columns]

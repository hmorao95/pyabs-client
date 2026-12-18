"""This module tests :mod:`pyabs.frames`: the CSV columns, units, wide, tidy and polars shapes."""

from __future__ import annotations  # For postponed evaluation of annotations

import builtins  # For hiding polars from imports
from typing import Any  # For the fake import's arguments

import pandas as pd  # For NA and timestamps
import polars as pl  # For checking polars results
import pytest  # For monkeypatching and raises

from fakes import CPI, CPI_KEY, DIMS, load  # For the CPI query, dims and fixtures
from pyabs import ABS, ABSError, frames  # For the client, its error and frame helpers


def test_wide_and_tidy(client: ABS) -> None:
    """This function checks the wide shape (one column per key) and the tidy one (the shared long shape)."""
    wide = client.data(CPI, CPI_KEY, wide=True)
    assert wide.columns.tolist() == ["date", "1.10001.10.1.Q", "1.10001.10.50.Q"]
    assert len(wide) == 5
    tidy = client.data(CPI, CPI_KEY, tidy=True)
    assert set(tidy["unit"]) == {"IN"}
    assert tidy["region"].tolist()[:5] == ["1"] * 5
    assert str(tidy["region"].dtype) == "string"


def test_unit_label() -> None:
    """This function checks UNIT_MEASURE with UNIT_MULT folded in."""
    assert frames._unit_label("AUD", "0") == "AUD"
    assert frames._unit_label("AUD", float("nan")) == "AUD"
    assert frames._unit_label("AUD", "9") == "AUD billions"
    assert frames._unit_label(None, "6") is pd.NA
    assert frames._unit_label(pd.NA, "6") is pd.NA


def test_tidy_without_unit_columns() -> None:
    """This function checks that a frame without unit columns gets an empty unit."""
    frame = pd.DataFrame(
        {"key": ["A"], "region": ["A"], "time_period": ["2024"],
         "date": [pd.Timestamp("2024-01-01")], "obs_value": [1.0]}
    )  # fmt: skip
    assert frames._to_tidy(frame)["unit"].isna().all()
    assert frames._dimension_columns(pd.DataFrame()) == []


def test_csv_header_errors() -> None:
    """This function checks that a body that is not SDMX-CSV is an error; an empty one is empty."""
    with pytest.raises(ABSError, match="not SDMX-CSV"):
        frames._typed("a,b\n1,2\n")
    assert frames._typed("")[0].empty
    header_only = load("cpi_quarterly.csv").splitlines()[0] + "\n"
    frame, dims = frames._typed(header_only)
    assert frame.empty
    assert dims == [d.lower() for d in DIMS]


def test_polars_output(client: ABS) -> None:
    """This function checks that as_polars returns a polars frame."""
    frame = client.data(CPI, CPI_KEY, tidy=True, as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.height == 10


def test_polars_missing_gives_hint(
    client: ABS, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This function checks that without polars, the error names the extra."""
    real_import = builtins.__import__

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "polars":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    with pytest.raises(ImportError, match=r"pyabs-client\[polars\]"):
        client.data(CPI, CPI_KEY, as_polars=True)


def test_main_columns() -> None:
    """This function checks the printed columns of the long shape."""
    frame = pd.DataFrame(
        columns=["key", "region", "time_period", "date", "obs_value", "unit_mult"]
    )
    assert frames._main_columns(frame) == [
        "key",
        "time_period",
        "obs_value",
        "unit_mult",
    ]

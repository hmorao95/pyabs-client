"""This module tests :mod:`pyabs.incremental`: ``update_csv`` and ``new_observations``."""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the stored CSV paths
from typing import cast  # For passing a numpy count as an int

import pandas as pd  # For reading back the stored CSV
import pytest  # For raises
from wrapkit.incremental import SchemaChangeError  # For the column-change error

from fakes import CPI, CPI_KEY, FakeAbs  # For the CPI dataflow, key and fake
from pyabs import ABS, incremental  # For the client and the look-back helper


def test_new_observations(client: ABS, fake: FakeAbs, tmp_path: Path) -> None:
    """This function checks that only new and revised rows come back."""
    prior = client.data(CPI, CPI_KEY)
    assert client.new_observations(prior, CPI, CPI_KEY).empty
    fake.revised = True
    new = client.new_observations(prior, CPI, CPI_KEY)
    assert sorted(new["time_period"]) == ["2026-Q3", "2026-Q4"]
    only_new = client.new_observations(prior, CPI, CPI_KEY, include_revisions=False)
    assert only_new["time_period"].tolist() == ["2026-Q4"]
    tidy = client.new_observations(tmp_path / "none.csv", CPI, CPI_KEY, tidy=True)
    assert len(tidy) == 11
    assert client.new_observations(prior, CPI, "1.10001.10.99.Q").empty
    with pytest.raises(ValueError, match="no 'value' column"):
        client.new_observations(prior, CPI, CPI_KEY, tidy=True)


@pytest.mark.parametrize("tidy", [False, True])
def test_new_observations_against_a_frame_read_back(
    client: ABS, fake: FakeAbs, tmp_path: Path, *, tidy: bool
) -> None:
    """This function checks that a CSV read with pandas shows no revisions of its own."""
    path = client.to_csv(tmp_path / "cpi.csv", CPI, CPI_KEY, tidy=tidy)
    gap = pd.read_csv(path)
    if not tidy:
        assert gap["base_period"].tolist() == [25] * 10
        gap.loc[0, "base_period"] = None  # the others become 25.0
    for held in (pd.read_csv(path), pd.read_csv(path, dtype=str)):
        assert client.new_observations(held, CPI, CPI_KEY, tidy=tidy).empty
    assert len(client.new_observations(gap, CPI, CPI_KEY, tidy=tidy)) == (not tidy)
    fake.revised = True
    new = client.new_observations(pd.read_csv(path), CPI, CPI_KEY, tidy=tidy)
    assert new["date"].astype(str).tolist() == ["2026-07-01", "2026-10-01"]


def test_update_csv_lookback(client: ABS, fake: FakeAbs, tmp_path: Path) -> None:
    """This function checks that update_csv creates, then re-fetches a look-back window and upserts."""
    path = tmp_path / "cpi.csv"
    assert len(client.update_csv(path, CPI, CPI_KEY, start="2025-Q3")) == 10
    assert fake.data_calls()[-1][1]["startPeriod"] == "2025-Q3"
    assert client.update_csv(path, CPI, CPI_KEY).empty  # nothing changed
    # The earliest last stored date is 2026-07-01; 730 days before it.
    assert fake.data_calls()[-1][1]["startPeriod"] == "2024-07-01"
    fake.revised = True
    changed = client.update_csv(path, CPI, CPI_KEY, lookback_days=30)
    assert fake.data_calls()[-1][1]["startPeriod"] == "2026-06-01"
    assert sorted(changed["time_period"]) == ["2026-Q3", "2026-Q4"]
    stored = pd.read_csv(path, dtype=str)
    assert len(stored) == 11
    revised = stored[
        stored["key"].eq("1.10001.10.50.Q") & stored["time_period"].eq("2026-Q3")
    ]
    assert revised["obs_value"].tolist() == ["103.9"]


def test_update_csv_tidy_and_errors(client: ABS, tmp_path: Path) -> None:
    """This function checks tidy extracts, shape mismatches, empty answers and bad look-backs."""
    path = tmp_path / "tidy.csv"
    assert len(client.update_csv(path, CPI, CPI_KEY, tidy=True)) == 10
    assert client.update_csv(path, CPI, CPI_KEY, tidy=True).empty
    with pytest.raises(ValueError, match="no 'obs_value' column; is it a long extract"):
        client.update_csv(path, CPI, CPI_KEY)
    with pytest.raises(ValueError, match="not wide=True"):
        client.update_csv(path, CPI, CPI_KEY, wide=True)
    with pytest.raises(TypeError, match="whole number of days"):
        client.update_csv(path, CPI, CPI_KEY, tidy=True, lookback_days=cast("int", 1.5))
    with pytest.raises(ValueError, match="zero or more"):
        client.update_csv(path, CPI, CPI_KEY, tidy=True, lookback_days=-1)
    empty = tmp_path / "empty.csv"
    assert client.update_csv(empty, CPI, "1.10001.10.99.Q").empty
    assert not empty.exists()
    assert client.update_csv(path, CPI, "1.10001.10.99.Q", tidy=True).empty


def test_update_csv_tidy_new_release(
    client: ABS, fake: FakeAbs, tmp_path: Path
) -> None:
    """This function checks the README's update of the CPI, whose tidy shape has a column ``index``."""
    path = tmp_path / "cpi.csv"
    client.update_csv(path, "CPI", "1.10001.10.50+1.Q", tidy=True)
    fake.revised = True
    changed = client.update_csv(path, "CPI", "1.10001.10.50+1.Q", tidy=True)
    assert changed["date"].astype(str).tolist() == ["2026-07-01", "2026-10-01"]
    assert changed["index"].tolist() == ["10001", "10001"]
    fresh = tmp_path / "fresh.csv"
    client.update_csv(fresh, "CPI", "1.10001.10.50+1.Q", tidy=True)
    assert path.read_bytes() == fresh.read_bytes()


@pytest.mark.parametrize("tidy", [False, True])
@pytest.mark.parametrize("content", ["", "\n", "date,value,unit\n", "key,region\n"])
def test_a_file_without_rows_counts_as_no_file(
    client: ABS, tmp_path: Path, content: str, *, tidy: bool
) -> None:
    """This function checks the first run over an export of a key without observations."""
    path = tmp_path / "cpi.csv"
    path.write_text(content, "utf-8")
    assert len(client.new_observations(path, CPI, CPI_KEY, tidy=tidy)) == 10
    assert len(client.update_csv(path, CPI, CPI_KEY, tidy=tidy)) == 10
    fresh = tmp_path / "fresh.csv"
    client.update_csv(fresh, CPI, CPI_KEY, tidy=tidy)
    assert path.read_bytes() == fresh.read_bytes()


def test_lookback_start_without_dates() -> None:
    """This function checks that a stored file without dates gives no start."""
    stored = pd.DataFrame({"date": [None], "region": ["50"], "value": [1.0]})
    assert incremental._lookback_start(stored, 10, tidy=True) is None


def test_lookback_of_projections_counts_from_today() -> None:
    """This function checks that a file with years to come is read again from two years ago."""
    stored = pd.DataFrame(
        {"date": ["2022-01-01", "2171-01-01"], "region": "50", "value": 1.0}
    )
    start = incremental._lookback_start(stored, 730, tidy=True)
    assert start is not None
    assert start.year == pd.Timestamp.now().year - 2


def test_update_csv_refuses_other_columns(client: ABS, tmp_path: Path) -> None:
    """This function checks that a stored file with other columns raises and is left as it is."""
    path = tmp_path / "cpi.csv"
    client.update_csv(path, CPI, CPI_KEY, start="2025-Q3")
    written = path.read_bytes()
    with pytest.raises(SchemaChangeError, match="lack"):
        client.update_csv(path, CPI, CPI_KEY, start="2025-Q3", labels=False)
    assert path.read_bytes() == written


def test_update_csv_sorted_and_reproducible(
    client: ABS, fake: FakeAbs, tmp_path: Path
) -> None:
    """This function checks that the file is sorted by key and date and rewritten with the same bytes."""
    path = tmp_path / "cpi.csv"
    client.update_csv(path, CPI, CPI_KEY, start="2025-Q3")
    stored = pd.read_csv(path, dtype=str)
    assert stored.equals(stored.sort_values(["key", "date"]).reset_index(drop=True))
    fake.revised = True
    client.update_csv(path, CPI, CPI_KEY, start="2025-Q3")
    other = tmp_path / "other.csv"
    client.update_csv(other, CPI, CPI_KEY, start="2025-Q3")
    assert other.read_bytes() == path.read_bytes()
    assert b"\r\n" not in path.read_bytes()

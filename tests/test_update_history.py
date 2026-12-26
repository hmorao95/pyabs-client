"""This module tests the second request of ``update_csv``: series that are new or converted."""

from __future__ import annotations  # For postponed evaluation of annotations

import logging  # For the warnings
from pathlib import Path  # For the stored CSV paths
from typing import Any  # For the options passed on

import pandas as pd  # For the periods and the stored rows
import pytest  # For fixtures, parametrisation and raises

from fakes import FakeSeries  # For the made-up series
from pyabs import ABS, incremental  # For the client and the rule of one factor

GDP = "1.50.Q"


def quarters(first: str, last: str, factor: float = 1.0) -> dict[str, float]:
    """This function makes levels that grow by half a per cent a quarter, times a factor."""
    periods = pd.period_range(first, last, freq="Q")
    return {
        f"{p.year}-Q{p.quarter}": float(round(500_000 * 1.005**i * factor))
        for i, p in enumerate(periods)
    }


@pytest.fixture
def service(monkeypatch: pytest.MonkeyPatch) -> FakeSeries:
    """This function returns an ABS with one series of volumes from 2015 to 2026."""
    fake = FakeSeries({GDP: quarters("2015Q1", "2026Q3")})
    monkeypatch.setattr(ABS, "_request", lambda _, path, params, **k: fake.request(path, params))  # fmt: skip
    return fake


def update(path: Path, key: str = GDP, **options: Any) -> pd.DataFrame:
    """This function runs one update, codes only."""
    return ABS().update_csv(path, "X", key, labels=False, **options)


def warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    """This function returns the warnings logged so far and forgets them."""
    found = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    caplog.clear()
    return found


def assert_like_new(path: Path, key: str = GDP, **options: Any) -> None:
    """This function checks that an updated file equals one written in a single run."""
    other = path.with_name("new.csv")
    other.unlink(missing_ok=True)
    update(other, key, **options)
    assert path.read_bytes() == other.read_bytes()


@pytest.mark.parametrize("tidy", [False, True])
@pytest.mark.parametrize("revised", [False, True])
def test_a_new_reference_year_reads_everything_again(
    service: FakeSeries,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    *,
    tidy: bool,
    revised: bool,
) -> None:
    """This function checks that volumes in the prices of a new year replace the whole file."""
    path = tmp_path / "gdp.csv"
    service.series["2.50.Q"] = dict.fromkeys(quarters("2015Q1", "2026Q3"), 7.0)
    update(path, ".50.Q", tidy=tidy)
    service.series[GDP] = quarters("2015Q1", "2027Q3", 1.03)
    if revised:  # the last two years come with other revisions of up to 0.6 %
        for i, quarter in enumerate(list(service.series[GDP])[-12:]):
            service.series[GDP][quarter] *= 1 + 0.0005 * i
    service.asked.clear()
    changed = update(path, ".50.Q", tidy=tidy)
    assert [q.get("startPeriod") for _, q in service.asked] == [
        "2024-07-01",
        "2015-01-01",
    ]
    assert len(changed) == 51
    (said,) = warnings(caplog)
    assert "The ABS gives 1.50.Q in another unit or reference period" in said
    assert_like_new(path, ".50.Q", tidy=tidy)
    service.asked.clear()
    assert update(path, ".50.Q", tidy=tidy).empty
    assert len(service.asked) == 1
    assert warnings(caplog) == []


@pytest.mark.parametrize(
    ("change", "tidy"), [("base", False), ("mult", False), ("mult", True)]
)
def test_a_new_code_reads_everything_again(
    service: FakeSeries, tmp_path: Path, change: str, *, tidy: bool
) -> None:
    """This function checks that a new unit or base period counts, whatever the values do."""
    service.base = "25"
    path = tmp_path / "gdp.csv"
    update(path, tidy=tidy)
    setattr(service, change, "9")
    service.asked.clear()
    assert len(update(path, tidy=tidy, lookback_days=0)) == 47
    assert len(service.asked) == 2
    assert_like_new(path, tidy=tidy)


def test_annual_volumes(service: FakeSeries, tmp_path: Path) -> None:
    """This function checks that the window keeps three annual values across a 29 February."""
    service.series = {"1.50.A": {str(y): 1000.0 + 13 * y for y in range(2000, 2026)}}
    path = tmp_path / "a.csv"
    update(path, "1.50.A")
    service.series = {"1.50.A": {str(y): (1000.0 + 13 * y) * 2 for y in range(2000, 2027)}}  # fmt: skip
    service.asked.clear()
    update(path, "1.50.A")
    assert [q["startPeriod"] for _, q in service.asked] == ["2023-01-01", "2000-01-01"]
    assert_like_new(path, "1.50.A")


LEVELS = [500.4, 503.1, 505.8, 507.2, 509.9, 512.5, 515.1, 517.6, 520.3]


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        # One factor: exact, with revisions, falling, of three values.
        (LEVELS, [round(v * 1.03, 1) for v in LEVELS], True),
        (LEVELS, [v * (1.027 + 0.001 * i) for i, v in enumerate(LEVELS)], True),
        (LEVELS, [round(v / 1.3, 1) for v in LEVELS], True),
        (LEVELS[:3], [round(v * 1.03, 1) for v in LEVELS[:3]], True),
        ([-20.4, 13.3, 55.1], [-40.8, 26.6, 110.2], True),
        # Ordinary revisions: none, the last ones, both ways, all up a little.
        (LEVELS, LEVELS, False),
        (LEVELS, [*LEVELS[:6], 516.0, 519.0, 523.0], False),
        (LEVELS, [v * (1 + 0.004 * (-1) ** i) for i, v in enumerate(LEVELS)], False),
        (LEVELS, [*[v * 1.03 for v in LEVELS[:8]], LEVELS[8]], False),
        (LEVELS, [*[v * 1.03 for v in LEVELS[:8]], LEVELS[8] * 0.99], False),
        # Open: all moved in one direction, as revisions do, or revisions of a new year.
        (LEVELS, [v * (1.002 + 0.0005 * i) for i, v in enumerate(LEVELS)], None),
        (LEVELS, [*[v * 1.03 for v in LEVELS[:8]], LEVELS[8] * 1.05], None),
        (LEVELS, [*[v * 1.03 for v in LEVELS[:8]], LEVELS[8] * 1.01], None),
        (LEVELS, [v * (1.008 + 0.003 * (-1) ** i) for i, v in enumerate(LEVELS)], None),
        # Rounding: fewer decimals, shares that moved by one step, small numbers.
        ([103.93, 104.21, 105.48], [103.9, 104.2, 105.5], False),
        ([3.9, 4.0, 4.1, 4.2] * 3, [3.9, 4.0, 4.2, 4.3] * 3, False),
        ([3.9, 4.0, 4.1, 4.2] * 3, [4.0, 4.1, 4.2, 4.3] * 3, None),
        ([12.0, 25.0, 31.0, 18.0], [12.0, 26.0, 32.0, 19.0], None),
        # Zeros: they say nothing, and values set to zero are no factor.
        ([0.0] * 9, [0.0] * 9, False),
        ([0.0] * 9, LEVELS, False),
        (LEVELS, [0.0] * 9, False),
        (LEVELS, [0.0] * 6 + [600.0] * 3, False),
        ([0.0, *LEVELS], [0.0, *[round(v * 1.03, 1) for v in LEVELS]], True),
        (LEVELS, [*[v * 1.03 for v in LEVELS[:8]], -LEVELS[8]], False),
        (LEVELS, [-v for v in LEVELS], False),
        # Too few values: only a shift of one per cent leaves a doubt.
        (LEVELS[:1], [LEVELS[0] * 1.03], None),
        (LEVELS[:2], [v * 1.03 for v in LEVELS[:2]], None),
        (LEVELS[:3], [LEVELS[0] * 1.02, LEVELS[1] * 1.03, LEVELS[2] * 1.03], None),
        (LEVELS[:1], [LEVELS[0] * 1.004], False),
        # Values with more decimals than are printed.
        ([v / 3 for v in LEVELS], [v / 3 * 1.03 for v in LEVELS], True),
    ],
)
def test_one_factor(old: list[float], new: list[float], *, expected: bool | None) -> None:  # fmt: skip
    """This function checks what counts as a conversion, as a revision, and as too little to tell."""
    assert incremental._one_factor(old, new) is expected


@pytest.mark.parametrize("tidy", [False, True])
def test_ordinary_updates_stay_one_request(
    service: FakeSeries, tmp_path: Path, caplog: pytest.LogCaptureFixture, *, tidy: bool
) -> None:
    """This function checks revisions, a series without data and a short window."""
    path = tmp_path / "gdp.csv"
    key = "1.50+99.Q"  # region 99 has no data
    update(path, key, tidy=tidy)
    service.series[GDP] |= quarters("2026Q4", "2026Q4")
    for i, quarter in enumerate(quarters("2024Q3", "2026Q3")):
        service.series[GDP][quarter] *= 1 + 0.002 * (-1) ** i
    service.asked.clear()
    assert len(update(path, key, tidy=tidy)) == 10
    service.series[GDP]["2026-Q4"] *= 1.004
    assert len(update(path, key, tidy=tidy, lookback_days=0)) == 1
    assert update(path, key, tidy=tidy).empty
    assert len(service.asked) == 3
    assert warnings(caplog) == []


@pytest.mark.parametrize(
    ("factor", "latest", "days"),
    [(1.03, 1.03, 0), (1.03, 1.0, 730), (1.004, 1.002, 730)],
)
def test_a_conversion_hidden_by_revisions(
    service: FakeSeries,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    factor: float,
    latest: float,
    days: int,
) -> None:
    """This function checks that values moving in one direction are reason enough to read more."""
    path, chosen = tmp_path / "gdp.csv", tmp_path / "chosen.csv"
    both = ".50.Q"
    service.series["2.50.Q"] = dict.fromkeys(quarters("2015Q1", "2026Q3"), 7.0)
    update(path, both)
    update(chosen, both)
    service.series[GDP] = quarters("2015Q1", "2026Q4", factor)
    service.series[GDP]["2026-Q3"] *= latest * 1.01 / factor
    service.asked.clear()
    update(path, both, lookback_days=days)
    assert [(k, q["startPeriod"]) for k, q in service.asked][1:] == [
        (GDP, "2015-01-01")
    ]
    assert warnings(caplog) == []
    assert_like_new(path, both)
    update(chosen, both, start="2026-Q3" if days == 0 else "2024-Q3")
    (said,) = warnings(caplog)
    assert "The values of 1.50.Q all moved in one direction" in said
    assert "start='2015-01-01'" in said
    update(chosen, both, start="2015-01-01")
    assert warnings(caplog) == []
    assert_like_new(chosen, both)


@pytest.mark.parametrize(
    "options", [{"start": "2024-Q1"}, {"end": "2026-Q2"}, {"start": "2026-Q3"}]
)
def test_a_chosen_range_never_leaves_two_reference_periods(
    service: FakeSeries, tmp_path: Path, options: dict[str, str]
) -> None:
    """This function checks the refusal, and that a plain run then repairs the file."""
    service.base = "25"
    path = tmp_path / "gdp.csv"
    update(path)
    written = path.read_bytes()
    service.series[GDP], service.base = quarters("2015Q1", "2026Q4", 1.03), "30"
    way_out = "once with start='2015-01-01' and without end, first_n and last_n"
    with pytest.raises(ValueError, match=way_out):
        update(path, **options)
    assert path.read_bytes() == written
    update(path, start="2015-01-01")
    assert_like_new(path)


def test_rows_the_abs_no_longer_has(service: FakeSeries, tmp_path: Path) -> None:
    """This function checks that lost years stop a conversion, and that a revision keeps them."""
    path = tmp_path / "gdp.csv"
    update(path)
    shortened = quarters("2015Q1", "2026Q3")
    del shortened["2015-Q1"]
    service.series[GDP] = {q: v * 1.03 for q, v in shortened.items()}
    with pytest.raises(ValueError, match="1 stored rows, from 2015-01-01 to 2015-01-01"):  # fmt: skip
        update(path)
    # The same shift in the window only: the older values did not move.
    late = quarters("2024Q1", "2026Q3")
    service.series[GDP] = {q: v * (1.03 if q in late else 1) for q, v in shortened.items()}  # fmt: skip
    assert len(update(path)) == 11
    assert len(pd.read_csv(path)) == 47


@pytest.mark.parametrize("tidy", [False, True])
def test_a_new_series_is_read_from_the_files_first_date(
    service: FakeSeries, tmp_path: Path, caplog: pytest.LogCaptureFixture, *, tidy: bool
) -> None:
    """This function checks an open key under which the ABS adds series later."""
    path = tmp_path / "gdp.csv"
    update(path, "1..Q", tidy=tidy, last_n=60)
    for region in range(1, 41):
        service.series[f"1.{region}.Q"] = quarters("2010Q1", "2026Q3", region)
    service.series["1.7.Q"]["2026-Q3"] = float("nan")
    service.asked.clear()
    assert len(update(path, "1..Q", tidy=tidy, last_n=60)) == 40 * 47
    assert [(k, q["startPeriod"]) for k, q in service.asked] == [
        ("1..Q", "2024-07-01"),
        ("1..Q", "2015-01-01"),  # 40 regions: a wildcard
    ]
    assert_like_new(path, "1..Q", tidy=tidy, start="2015-Q1")
    service.series["1.41.Q"] = quarters("2026Q1", "2026Q3")
    service.asked.clear()
    assert len(update(path, "1..Q", tidy=tidy)) == 3
    assert update(path, "1..Q", tidy=tidy).empty
    assert [k for k, _ in service.asked] == ["1..Q", "1.41.Q", "1..Q"]
    assert warnings(caplog) == []


def test_a_chosen_start_names_the_series_it_cuts(
    service: FakeSeries, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """This function checks the one warning for all new series, in both methods."""
    path = tmp_path / "gdp.csv"
    update(path)
    for region in range(1, 9):
        service.series[f"1.{region}.Q"] = quarters("2010Q1", "2026Q3")
    service.asked.clear()
    ABS().new_observations(path, "X", "1..Q", start="2025", labels=False)
    (said,) = warnings(caplog)
    assert "1.1.Q, 1.2.Q, 1.3.Q, 1.4.Q, 1.5.Q and 3 more" in said
    update(path, "1..Q", start="2025")
    (said,) = warnings(caplog)
    assert "start='2015-01-01'" in said
    assert len(service.asked) == 2
    update(path, "1..Q", start="2015-01-01")
    assert warnings(caplog) == []
    assert_like_new(path, "1..Q", start="2015-01-01")

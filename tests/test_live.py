"""Live smoke test against the real ABS Data API (opt in with ``-m live``)."""

from __future__ import annotations

import pytest

from fakes import CPI
from pyabs import ABS


@pytest.mark.live
def test_live_cpi() -> None:
    """Live: the last two quarters of the all-groups CPI for Australia (1 request)."""
    frame = ABS().data(CPI, "1.10001.10.50.Q", last_n=2, tidy=True)
    assert len(frame) == 2
    assert frame["region"].tolist() == ["50", "50"]
    assert frame["date"].is_monotonic_increasing
    assert set(frame["unit"]) == {"IN"}
    assert frame["value"].notna().all()

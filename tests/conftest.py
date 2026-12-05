"""Shared pytest fixtures."""

from __future__ import annotations

import pytest
from wrapkit import http


@pytest.fixture(autouse=True)
def sleeps(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> list[float]:
    """
    Record wrapkit's sleeps instead of sleeping, on a fresh request budget.

    Every client shares one throttle state per key, so the state is cleared
    for each test; the throttle then spaces requests by recorded sleeps, and
    the suite runs no slower. Tests marked ``live`` really sleep, so they keep
    to the ABS limit.

    Args:
        request (pytest.FixtureRequest): The test, to spot the ``live`` mark.
        monkeypatch (pytest.MonkeyPatch): Patches ``time.sleep`` in wrapkit.

    Returns:
        list[float]: The sleeps requested, in seconds.
    """
    slept: list[float] = []
    if request.node.get_closest_marker("live") is None:
        http._SHARED.clear()
        monkeypatch.setattr("wrapkit.http.time.sleep", slept.append)
    return slept

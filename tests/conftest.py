"""Shared pytest fixtures."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

import pytest
from wrapkit import http

from fakes import FakeAbs
from pyabs import ABS, cli

if TYPE_CHECKING:
    from collections.abc import Iterator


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


@pytest.fixture(autouse=True)
def _close_cli_log_handlers() -> Iterator[None]:
    """Remove the handlers a CLI run attached, so no log file stays open."""
    yield
    logger = logging.getLogger("pyabs")
    for handler in list(logger.handlers):
        if getattr(handler, cli._CLI_HANDLER_FLAG, False):
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(logging.NOTSET)


@pytest.fixture
def fake() -> FakeAbs:
    """The fake service behind the ``client`` fixture."""
    return FakeAbs()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, fake: FakeAbs) -> ABS:
    """A client answered by the fake service."""
    monkeypatch.setattr(
        ABS,
        "_request",
        lambda self, path, params=(), *, missing_ok=False, structure=False: (
            fake.request(path, params, missing_ok=missing_ok, structure=structure)
        ),
    )
    return ABS()

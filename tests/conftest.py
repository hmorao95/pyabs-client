"""This module provides shared pytest fixtures."""

from __future__ import annotations  # For postponed evaluation of annotations

import logging  # For resetting the package logger
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import pytest  # For fixtures and monkeypatching

from fakes import FakeAbs  # For the fake service
from pyabs import ABS, cli  # For the client and the CLI's handler flag

if TYPE_CHECKING:
    from collections.abc import Iterator  # For the fixture's return type


# wrapkit's fixtures: a fresh throttle history and recorded sleeps.
pytest_plugins = ["wrapkit.testing"]


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """
    This function records wrapkit's sleeps instead of sleeping, on a fresh request budget.

    Every client shares one throttle state per key, so the state is cleared
    for each test; the throttle then spaces requests by recorded sleeps, and
    the suite runs no slower. Tests marked ``live`` really sleep, so they keep
    to the ABS limit.

    Args:
        wrapkit_fresh_throttles (None): Clears the shared throttle state.
        wrapkit_sleeps (list[float]): The sleeps wrapkit asks for.

    Returns:
        list[float]: The sleeps requested, in seconds.
    """
    return wrapkit_sleeps


@pytest.fixture(autouse=True)
def _close_cli_log_handlers() -> Iterator[None]:
    """This function removes the handlers a CLI run attached, so no log file stays open."""
    yield
    logger = logging.getLogger("pyabs")
    for handler in list(logger.handlers):
        if getattr(handler, cli._CLI_HANDLER_FLAG, False):
            logger.removeHandler(handler)
            handler.close()
    logger.setLevel(logging.NOTSET)


@pytest.fixture
def fake() -> FakeAbs:
    """This function returns the fake service behind the ``client`` fixture."""
    return FakeAbs()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch, fake: FakeAbs) -> ABS:
    """This function returns a client answered by the fake service."""
    monkeypatch.setattr(
        ABS,
        "_request",
        lambda self, path, params=(), *, missing_ok=False, structure=False: (
            fake.request(path, params, missing_ok=missing_ok, structure=structure)
        ),
    )
    return ABS()

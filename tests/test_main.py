"""Tests for ``python -m pyabs`` and the console-script entry point."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

from pyabs import cli

if TYPE_CHECKING:
    import pytest


def test_module_entry_point_runs_the_console_script() -> None:
    """``python -m pyabs`` runs the same ``cli()`` as the console script."""
    entry = importlib.import_module("pyabs.__main__")
    assert entry.cli is cli.cli


def test_cli_runs_main(monkeypatch: pytest.MonkeyPatch) -> None:
    """``cli()`` runs ``main()``."""
    calls: list[str] = []
    monkeypatch.setattr(cli, "main", lambda: calls.append("main"))
    cli.cli()
    assert calls == ["main"]

"""This module tests :mod:`pyabs.cli`: the Fire commands, errors and logging."""

from __future__ import annotations  # For postponed evaluation of annotations

import json  # For editing a constraints message
import sys  # For patching the command-line arguments
from pathlib import Path  # For the output paths
from typing import Any  # For the CLI fixture's type

import fire  # For running CLI commands through Fire
import pandas as pd  # For reading back a written CSV
import pytest  # For fixtures, monkeypatching and raises

from fakes import CPI, CPI_KEY, FakeAbs, load  # For the CPI query, fake and fixtures
from pyabs import ABS, models  # For the client and the availability type
from pyabs import cli as cli_module  # For the CLI module under test


@pytest.fixture
def cli(client: ABS, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Any:
    """This function returns the CLI class, building the fake-backed client, run from ``tmp_path``."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("pyabs.client.ABS", lambda: client)
    return cli_module._Cli


def test_cli_browsing(cli: Any) -> None:
    """This function checks the dataflows, dimensions, codes, keys and availability commands."""
    assert "Consumer Price Index (CPI)" in fire.Fire(cli, command=["dataflows"])
    assert "WPI" in fire.Fire(cli, command=["dataflows", "--search", "wage"])
    assert "CL_CPI_REGION" in fire.Fire(cli, command=["dimensions", "CPI"])
    assert "Sydney" in fire.Fire(
        cli, command=["codes", "CPI", "region", "--search", "syd"]
    )
    assert "Garments" not in fire.Fire(
        cli, command=["codes", "CPI", "index", "--search", "food"]
    )
    assert "Food" in fire.Fire(
        cli, command=["codes", "CPI", "index", "--search", "food", "--all-codes"]
    )
    key = fire.Fire(cli, command=["build-key", "CPI", "--dims", "region=50+1;freq=Q"])
    assert key == "...50+1.Q"
    text = fire.Fire(cli, command=["availability", "CPI"])
    assert "last updated  2026-11-25T01:00:00+00:00" in text
    assert "observations  369098" in text
    assert "periods       1948-07-01 to 2026-10-31" in text
    assert "REGION        6 codes" in text
    keyed = fire.Fire(cli, command=["availability", "CPI", CPI_KEY])
    assert "last updated  -" in keyed
    by_dims = fire.Fire(cli, command=["availability", "CPI", "--dims", "region=50"])
    assert "observations  626" in by_dims
    assert (
        fire.Fire(cli, command=["last-updated", "CPI"]) == "2026-11-25T01:00:00+00:00"
    )


def test_cli_availability_text_without_values() -> None:
    """This function checks that missing fields print as dashes; long code lists are cut."""
    avail = models.Availability(
        flow="A,B", updated=None, observations=None, start=None, end=None,
        codes={"X": tuple(f"C{i}" for i in range(15))},
    )  # fmt: skip
    text = cli_module._availability_text(avail)
    assert "periods       - to -" in text
    assert text.endswith("C11 ...")


def test_cli_last_updated_unknown(cli: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    """This function checks that constraints without validFrom print 'unknown'."""
    message = json.loads(load("constraints_cpi.json"))
    for constraint in message["data"]["dataConstraints"]:
        constraint.pop("validFrom")
        constraint.pop("validTo", None)
    text = json.dumps(message)
    monkeypatch.setattr(ABS, "_request", lambda *a, **k: text)
    monkeypatch.setattr("pyabs.client.ABS", ABS)
    assert fire.Fire(cli_module._Cli, command=["last-updated", "CPI"]) == "unknown"


def test_cli_data(cli: Any, tmp_path: Path, fake: FakeAbs) -> None:
    """This function checks the data command in each shape, printed or written."""
    text = fire.Fire(cli, command=["data", CPI, CPI_KEY, "--start", "2025-Q3"])
    assert "obs_value" in text
    assert "region_label" not in text  # only the main columns are printed
    assert fake.data_calls()[-1][1]["startPeriod"] == "2025-Q3"
    assert "IN" in fire.Fire(cli, command=["data", CPI, CPI_KEY, "--tidy"])
    assert "1.10001.10.50.Q" in fire.Fire(cli, command=["data", CPI, CPI_KEY, "--wide"])
    fire.Fire(
        cli,
        command=["data", "CPI", "--dims", "measure=1;index=10001;tsest=10;region=50+1;freq=Q",
                 "--last-n", "1", "--no-labels"],
    )  # fmt: skip
    assert fake.data_calls()[-1] == (
        f"data/{CPI}/{CPI_KEY}",
        {"format": "csvfile", "lastNObservations": "1"},
    )
    status = fire.Fire(cli, command=["data", CPI, CPI_KEY, "--out", "cpi.csv"])
    assert status.endswith(f"-> {Path('outputs') / 'cpi.csv'}")
    assert len(pd.read_csv(tmp_path / "outputs" / "cpi.csv")) == 10
    assert (
        fire.Fire(cli, command=["data", CPI, "1.10001.10.99.Q"]) == "No observations."
    )


def test_cli_update_csv(cli: Any, fake: FakeAbs) -> None:
    """This function checks that update-csv creates, then reports nothing new."""
    command = ["update-csv", "cpi.csv", CPI, CPI_KEY, "--start", "2025-Q3", "--tidy"]
    assert fire.Fire(cli, command=command) == (
        f"Wrote 10 new/revised rows -> {Path('outputs') / 'cpi.csv'}"
    )
    again = ["update-csv", "cpi.csv", CPI, CPI_KEY, "--lookback-days", "31", "--tidy"]
    assert fire.Fire(cli, command=again).startswith("Wrote 0 new/revised rows")
    assert fake.data_calls()[-1][1] == {
        "format": "csvfilewithlabels",
        "startPeriod": "2026-05-31",
    }


def test_dims_parsing() -> None:
    """This function checks the parsing of the --dims argument."""
    assert cli_module._dims(None) is None
    assert cli_module._dims("REGION=50+1; measure = 1;;") == {
        "REGION": "50+1",
        "measure": "1",
    }
    with pytest.raises(ValueError, match="DIMENSION=CODE pairs"):
        cli_module._dims("REGION")
    for again in ("REGION=50;REGION=1", "region=50;FREQ=Q; Region =1"):
        with pytest.raises(ValueError, match=r"names REGION twice.*REGION=50\+1\."):
            cli_module._dims(again)


def test_main_turns_errors_into_exit_code(
    cli: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """This function checks that an expected error prints one line and exits 1."""
    monkeypatch.setattr(
        sys, "argv", ["pyabs-client", "data", CPI, CPI_KEY, "--start", "June"]
    )
    with pytest.raises(SystemExit) as excinfo:
        cli_module.main()
    assert excinfo.value.code == 1
    assert "Error: start='June' is not a period" in capsys.readouterr().err


def test_main_runs_and_logs_to_file(
    cli: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """This function checks that the log file collects the fetch summary."""
    monkeypatch.setattr(
        sys,
        "argv",
        ["x", "data", CPI, CPI_KEY, "--log-file", "run.log", "--log-level", "info"],
    )
    cli_module.main()
    log = (tmp_path / "outputs" / "run.log").read_text("utf-8")
    assert f"CPI/{CPI_KEY}: fetched 10 rows" in log

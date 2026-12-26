"""This module tests :mod:`pyabs.files`: writing a file whole, beside the one it replaces."""

from __future__ import annotations  # For postponed evaluation of annotations

import os  # For telling Windows from other systems
import stat  # For the modes of files
import subprocess  # For asking Windows who may open a file  # ruff: ignore[suspicious-subprocess-import] - runs icacls
from pathlib import Path  # For the output paths
from typing import Any  # For the CLI fixture's type

import fire  # For running CLI commands through Fire
import pandas as pd  # For the frames written
import pytest  # For fixtures, monkeypatching, skips and raises

from fakes import CPI, CPI_KEY, FakeAbs  # For the CPI query and the fake
from pyabs import ABS, cli, files  # For the client, the CLI and the writer

FRAME = pd.DataFrame({"date": ["2026-07-01"], "value": [1.5]})
OLD = b"date,value\n2026-04-01,1.0\n"


def _rights(path: Path) -> list[bytes]:
    """This function lists who may do what with a file on Windows, as ``icacls`` shows it."""
    program = Path(os.environ["SYSTEMROOT"], "System32", "icacls.exe")
    shown = subprocess.run(  # ruff: ignore[subprocess-without-shell-equals-true] - fixed program and arguments
        [program, path.name], cwd=path.parent, capture_output=True, check=True
    ).stdout.splitlines()
    return sorted(line.replace(path.name.encode(), b"").strip() for line in shown)


def _csv(frame: pd.DataFrame, path: Path) -> Path:
    """This function writes a CSV in place."""
    frame.to_csv(path, index=False, lineterminator="\n")
    return path


@pytest.mark.skipif(os.name != "nt", reason="icacls is a Windows program")
def test_new_file_has_the_rights_of_its_folder(tmp_path: Path) -> None:
    """This function checks that a file is as open to others as one written directly."""
    (tmp_path / "a.csv").write_text("x", "utf-8")
    files._write_file(FRAME, tmp_path / "b.csv")
    files._write_file(FRAME, tmp_path / "b.csv")
    assert _rights(tmp_path / "b.csv") == _rights(tmp_path / "a.csv")


@pytest.mark.skipif(os.name == "nt", reason="Windows has no file modes")
def test_replaced_file_keeps_its_mode(tmp_path: Path) -> None:
    """This function checks that a file open to a group stays open to it."""
    path = tmp_path / "a.csv"
    path.write_bytes(OLD)
    path.chmod(0o664)
    files._write_file(FRAME, path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o664


def test_link_goes_on_pointing(tmp_path: Path) -> None:
    """This function checks that the file behind a symbolic link is replaced, not the link."""
    real, link = tmp_path / "real.csv", tmp_path / "link.csv"
    real.write_bytes(OLD)
    try:
        link.symlink_to(real)
    except OSError:
        pytest.skip("links may not be made here")
    files._write_file(FRAME, link)
    assert link.is_symlink()
    assert real.read_bytes() == b"date,value\n2026-07-01,1.5\n"


def test_a_device_is_written_and_not_replaced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This function checks a file that is no regular one, such as ``/dev/stdout``."""
    assert files._write_file(FRAME, os.devnull) == Path(os.devnull)
    path = tmp_path / "a.csv"
    path.write_bytes(OLD)
    monkeypatch.setattr(Path, "is_file", lambda self: False)  # stands in for a pipe
    monkeypatch.setattr(Path, "replace", lambda self, target: 1 / 0)
    monkeypatch.setattr(files, "write_frame", lambda frame, to, fmt: _csv(frame, to))
    files._write_file(FRAME, path)
    assert path.read_bytes() == b"date,value\n2026-07-01,1.5\n"
    assert list(tmp_path.iterdir()) == [path]


def test_failed_write_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This function checks that a folder without room for a new file, or a broken write, keeps the old one."""
    path = tmp_path / "a.csv"
    path.write_bytes(OLD)
    calls: list[Path] = []

    def refuse(self: Path, mode: int = 0o777) -> None:
        """This function stands in for a folder where nothing may be created."""
        calls.append(self)
        raise PermissionError(13, "denied", str(self))

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", refuse)
        with pytest.raises(PermissionError):
            files._write_file(FRAME, path)
    assert len(calls) == 1
    with monkeypatch.context() as patch:
        patch.setattr(files, "write_frame", lambda *a: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            files._write_file(FRAME, path)
    assert path.read_bytes() == OLD
    assert list(tmp_path.iterdir()) == [path]


def test_read_only_file_is_refused_before_the_request(
    client: ABS, fake: FakeAbs, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """This function checks that a file that cannot be written costs no request."""
    path = tmp_path / "a.csv"
    path.write_bytes(OLD)
    path.chmod(stat.S_IREAD)
    if os.access(path, os.W_OK):
        pytest.skip("this account may write read-only files")
    monkeypatch.setattr("pyabs.client.ABS", lambda: client)
    command: list[Any] = ["data", CPI, CPI_KEY, "--out", str(path)]
    try:
        with pytest.raises(PermissionError, match=r"a\.csv"):
            client.to_csv(path, CPI, CPI_KEY)
        with pytest.raises(PermissionError, match=r"a\.csv"):
            fire.Fire(cli._Cli, command=command)
        with pytest.raises(OSError, match="non-existent directory"):
            client.to_csv(tmp_path / "none" / "a.csv", CPI, CPI_KEY)
    finally:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)
    assert fake.data_calls() == []
    assert path.read_bytes() == OLD

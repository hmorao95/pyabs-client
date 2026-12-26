"""This module writes result files: whole or not at all, beside the file they replace."""

from __future__ import annotations  # For postponed evaluation of annotations

import os  # For telling Windows from other systems
import secrets  # For a folder name that is not in use
import shutil  # For copying the file and its mode, and removing the folder
import tempfile  # For the draft of what a device or a pipe gets
from pathlib import Path  # For the file paths
from typing import TYPE_CHECKING  # For imports needed only by the type checker

from wrapkit.io import write_frame  # For writing frames in each format

if TYPE_CHECKING:
    import pandas as pd  # For the frame type
    from wrapkit.io import FrameFormat  # For the output format type


def _check_target(path: str | Path) -> Path:
    """
    This function refuses a file that cannot be written, before anything is fetched for it.

    Args:
        path (str | Path): The file to create or replace.

    Returns:
        Path: The file itself, or the one it points to if it is a symbolic
        link.

    Raises:
        OSError: If its folder does not exist, or if the file exists and is
            read-only or locked by another program.
    """
    path = Path(path)
    target = path.resolve() if path.is_symlink() else path
    if not target.parent.is_dir():
        msg = f"Cannot save file into a non-existent directory: '{target.parent}'"
        raise OSError(msg)
    if target.is_file() or target.is_dir():  # not a device or a pipe
        with target.open("ab"):
            pass
    return target


def _write_file(
    frame: pd.DataFrame, path: str | Path, fmt: FrameFormat | None = None
) -> Path:
    """
    This function writes a frame to a new file, then moves it over ``path``.

    A write that fails (a full disk, a stopped program) leaves the earlier
    file as it was. The new file is made in a folder of its own beside the
    target. On Windows wrapkit's ``write_frame`` leaves a file that only its
    owner can open; the copy made here takes the rights of the folder it is
    in, like any new file. An existing file keeps its mode, and a symbolic
    link goes on pointing to the file that is replaced. A device or a pipe,
    such as ``/dev/stdout``, is written to and not replaced.

    Args:
        frame (pd.DataFrame): The data.
        path (str | Path): The file to create or replace.
        fmt (FrameFormat | None): The format, or ``None`` to choose by the
            suffix.

    Returns:
        Path: ``path``.
    """
    path = Path(path)
    target = _check_target(path)
    if path.exists() and not path.is_file():
        with tempfile.TemporaryDirectory() as made:
            draft = write_frame(frame, Path(made, f"data{path.suffix}"), fmt)
            path.write_bytes(draft.read_bytes())
        return path
    folder = target.with_name(f".pyabs-{secrets.token_hex(8)}")
    # Mode 0o700 would make the folder private on Windows.
    folder.mkdir(mode=0o777 if os.name == "nt" else 0o700)
    try:
        # The draft has the caller's own name, which tells the compression.
        draft = write_frame(frame, folder / path.name, fmt)
        part = folder / "part"
        shutil.copyfile(draft, part)
        if target.exists():
            shutil.copymode(target, part)
        part.replace(target)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return path

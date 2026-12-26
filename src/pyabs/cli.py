"""
This module provides the python-fire command line of :mod:`pyabs`.

A small :class:`_Cli` facade that `python-fire
<https://github.com/google/python-fire>`_ turns into the ``pyabs-client``
command, :func:`main` and the console-script entry point :func:`cli`.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the output paths
from typing import TYPE_CHECKING  # For imports needed only by the type checker

import requests  # For the network errors the CLI reports
from wrapkit.cli import (
    as_text,  # For passing periods on as text
    resolve_out,  # For routing bare filenames into outputs/
    run,  # For running a Fire command with error handling
    set_parse_fns,  # For keeping raw arguments as text
)
from wrapkit.log import configure_logging, package_logger  # For the CLI's logging

from pyabs.client import ABS  # For the client the CLI wraps
from pyabs.files import _check_target, _write_file  # For writing result files
from pyabs.frames import _main_columns  # For the columns the CLI prints
from pyabs.incremental import _LOOKBACK_DAYS  # For the default look-back

if TYPE_CHECKING:
    import pandas as pd  # For the frame and timestamp types

    from pyabs.models import Availability  # For the availability type


# The package logger (the same one the client logs to); see
# :mod:`pyabs.client`.
_log = package_logger("pyabs")

# Marks the handlers the CLI installs, so reconfiguring replaces them.
_CLI_HANDLER_FLAG = "_pyabs_cli_handler"


# --------------------------------------------------------------------------- #
# Command line
# --------------------------------------------------------------------------- #
# Bare boolean flags pinned to True by main(), so ``--tidy`` works anywhere.
_BOOL_FLAGS = ("tidy", "wide", "no_labels", "all_codes")

# CLI arguments kept as typed: python-fire would read ``2024-06`` as a
# subtraction, ``10001`` as an int and ``50,1`` as a tuple.
_RAW_TEXT_ARGS = (
    "flow",
    "key",
    "dims",
    "dimension",
    "search",
    "start",
    "end",
    "path",
    "out",
)


def _dims(value: str | None) -> dict[str, str] | None:
    """
    This function parses the CLI's ``--dims`` argument.

    Args:
        value (str | None): ``MEASURE=1;REGION=50+1``.

    Returns:
        dict[str, str] | None: Dimension id to its key part, or ``None``.

    Raises:
        ValueError: If a pair has no ``=``, or a dimension is named twice.
    """
    if value is None:
        return None
    pairs: dict[str, str] = {}
    given: dict[str, str] = {}
    for part in str(value).split(";"):
        if not part.strip():
            continue
        name, sep, codes = part.partition("=")
        if not sep:
            msg = f"--dims takes DIMENSION=CODE pairs separated by ';', got {part!r}."
            raise ValueError(msg)
        name, codes = name.strip(), codes.strip()
        if name.upper() in given:
            msg = (
                f"--dims names {name.upper()} twice; join several codes with '+': "
                f"{name.upper()}={given[name.upper()]}+{codes}."
            )
            raise ValueError(msg)
        pairs[name] = given[name.upper()] = codes
    return pairs


def _availability_text(avail: Availability) -> str:
    """
    This function renders an :class:`Availability` for the CLI.

    Args:
        avail (Availability): The availability.

    Returns:
        str: One line per field, then one per dimension.
    """

    def day(stamp: pd.Timestamp | None) -> str:
        """
        This function formats a period bound.

        Args:
            stamp (pd.Timestamp | None): The bound.

        Returns:
            str: The ISO day, or ``-``.
        """
        return stamp.date().isoformat() if stamp is not None else "-"

    lines = [
        f"flow          {avail.flow}",
        f"last updated  {avail.updated.isoformat() if avail.updated is not None else '-'}",
        f"observations  {avail.observations if avail.observations is not None else '-'}",
        f"periods       {day(avail.start)} to {day(avail.end)}",
    ]
    lines.extend(
        f"{dim:<13} {len(codes)} codes: {' '.join(codes[:12])}{' ...' if len(codes) > 12 else ''}"  # ruff: ignore[magic-value-comparison] - codes shown per line
        for dim, codes in avail.codes.items()
    )
    return "\n".join(lines)


class _Cli:
    """
    This class is a command-line facade over :class:`ABS`, exposed through python-fire.

    Each method becomes a subcommand. Tables are returned as text; with
    ``--out`` the result is written instead (the suffix picks CSV, Excel,
    Parquet or JSON) and a bare filename goes into ``outputs/``. A series is
    chosen by a key string or by ``--dims "MEASURE=1;REGION=50+1"``.

    The constructor's parameters become global flags, accepted with any
    command: ``--log-level`` and ``--log-file``.
    """

    def __init__(self, log_level: str = "WARNING", log_file: str | None = None) -> None:
        """
        This method sets up CLI logging and a default :class:`ABS` client.

        Tests replace ``ABS`` with a client fed by a fake service.

        Args:
            log_level (str): Console log threshold: ``DEBUG``, ``INFO``,
                ``WARNING`` (default, quiet) or ``ERROR``. Log lines go to
                stderr, so command output on stdout stays clean.
            log_file (str | None): Append a full DEBUG log with timestamps to
                this file. A bare filename is written into ``outputs/``.
        """
        configure_logging(
            _log,
            log_level,
            resolve_out(log_file) if log_file else None,
            flag=_CLI_HANDLER_FLAG,
        )
        self._abs = ABS()

    @staticmethod
    def _out(out: str | None) -> Path | None:
        """
        This method reads ``--out``, and refuses a file that cannot be written before the request.

        Args:
            out (str | None): The option as typed.

        Returns:
            Path | None: The file to write, or ``None`` to print.
        """
        if not out:
            return None
        path = Path(resolve_out(out))
        _check_target(path)
        return path

    @staticmethod
    def _show(frame: pd.DataFrame, out: Path | None, *, long: bool = False) -> str:
        """
        This method renders a frame as text, or writes it to ``out``.

        Args:
            frame (pd.DataFrame): The result.
            out (Path | None): Destination; the suffix picks the format.
            long (bool): A long frame: print only its main columns.

        Returns:
            str: The table, or a status line naming the file written.
        """
        if out:
            written = _write_file(frame, out)
            _log.info("Wrote %d rows to %s", len(frame), written)
            return f"Wrote {len(frame):,} rows -> {written}"
        if frame.empty:
            return "No observations."
        if long:
            frame = frame[_main_columns(frame)]
        return frame.to_string(index=False)

    def dataflows(self, search: str | None = None, out: str | None = None) -> str:
        """
        This method lists the ABS's dataflows.

        Args:
            search (str | None): Text to look for in the agency, id or name.
            out (str | None): Write here instead of printing.

        Returns:
            str: The listing, or a status line when ``out`` is used.
        """
        target = self._out(out)
        return self._show(self._abs.dataflows(search), target)

    def dimensions(self, flow: str) -> str:
        """
        This method describes a dataflow's key dimensions.

        Args:
            flow (str): The dataflow.

        Returns:
            str: The table rendered as text.
        """
        return self._abs.dimensions(flow).to_string(index=False)

    def codes(
        self,
        flow: str,
        dimension: str,
        search: str | None = None,
        out: str | None = None,
        *,
        all_codes: bool = False,
    ) -> str:
        """
        This method lists the codes of a dimension or coded attribute.

        Args:
            flow (str): The dataflow.
            dimension (str): The dimension or attribute id.
            search (str | None): Text to look for in the code or name.
            out (str | None): Write here instead of printing.
            all_codes (bool): List the whole code list, not only the codes
                with data.

        Returns:
            str: The listing, or a status line when ``out`` is used.
        """
        target = self._out(out)
        frame = self._abs.codes(flow, dimension, search, with_data=not all_codes)
        return self._show(frame, target)

    def build_key(self, flow: str, dims: str | None = None) -> str:
        """
        This method builds a series key from dimension values.

        Args:
            flow (str): The dataflow.
            dims (str | None): ``DIMENSION=CODE`` pairs separated by ``;``.

        Returns:
            str: The key.
        """
        return self._abs.build_key(flow, _dims(dims))

    def availability(
        self, flow: str, key: str | None = None, dims: str | None = None
    ) -> str:
        """
        This method shows what a dataflow, or a key of it, holds.

        Args:
            flow (str): The dataflow.
            key (str | None): A key string; or use ``--dims``.
            dims (str | None): ``DIMENSION=CODE`` pairs separated by ``;``.

        Returns:
            str: Update time, observation count, periods and codes with data.
        """
        return _availability_text(
            self._abs.availability(flow, _dims(dims) if dims else key)
        )

    def last_updated(self, flow: str) -> str:
        """
        This method shows when a dataflow's data last changed.

        Args:
            flow (str): The dataflow.

        Returns:
            str: The UTC timestamp, or ``unknown``.
        """
        stamp = self._abs.last_updated(flow)
        return stamp.isoformat() if stamp is not None else "unknown"

    def data(
        self,
        flow: str,
        key: str | None = None,
        start: str | None = None,
        end: str | None = None,
        dims: str | None = None,
        first_n: int | None = None,
        last_n: int | None = None,
        out: str | None = None,
        *,
        tidy: bool = False,
        wide: bool = False,
        no_labels: bool = False,
    ) -> str:
        """
        This method fetches data and prints them or writes them to ``out``.

        Args:
            flow (str): The dataflow.
            key (str | None): The key string; or use ``--dims``.
            start (str | None): Inclusive first period.
            end (str | None): Inclusive last period.
            dims (str | None): ``DIMENSION=CODE`` pairs separated by ``;``.
            first_n (int | None): Observations per series from the first.
            last_n (int | None): Observations per series from the latest.
            out (str | None): Write here instead of printing.
            tidy (bool): Return the tidy long shape.
            wide (bool): Return one column per series.
            no_labels (bool): Leave the label columns out.

        Returns:
            str: The rendered table (main columns of the long shape), or a
            status line when ``out`` is used.
        """
        target = self._out(out)
        frame = self._abs.data(
            flow, _dims(dims) if dims else key, as_text(start), as_text(end),
            first_n=first_n, last_n=last_n, labels=not no_labels, wide=wide,
            tidy=tidy,
        )  # fmt: skip
        return self._show(frame, target, long=not (tidy or wide))

    def update_csv(
        self,
        path: str,
        flow: str,
        key: str | None = None,
        start: str | None = None,
        end: str | None = None,
        dims: str | None = None,
        lookback_days: int = _LOOKBACK_DAYS,
        *,
        tidy: bool = False,
        no_labels: bool = False,
    ) -> str:
        """
        This method incrementally updates a CSV and reports the row count.

        Args:
            path (str): CSV to create or update; a bare name goes to ``outputs/``.
            flow (str): The dataflow.
            key (str | None): The key string; or use ``--dims``.
            start (str | None): Inclusive first period.
            end (str | None): Inclusive last period.
            dims (str | None): ``DIMENSION=CODE`` pairs separated by ``;``.
            lookback_days (int): Days re-fetched before the earliest of the
                series' last stored dates; every 365 days are one calendar
                year.
            tidy (bool): Keep the CSV in the tidy long shape.
            no_labels (bool): Leave the label columns out of a long CSV.

        Returns:
            str: A status line with the number of rows added or revised.
        """
        path = resolve_out(path)
        changed = self._abs.update_csv(
            path, flow, _dims(dims) if dims else key, start=as_text(start),
            end=as_text(end), lookback_days=lookback_days, tidy=tidy,
            labels=not no_labels,
        )  # fmt: skip
        return f"Wrote {len(changed):,} new/revised rows -> {path}"


# Fire stores parse functions on the methods themselves; registering them here
# means fire.Fire(_Cli, ...) behaves the same in tests as through main().
set_parse_fns(_Cli, dict.fromkeys(_RAW_TEXT_ARGS, str))


def main() -> None:
    """
    This function runs the Fire-generated command-line interface.

    An expected error (bad key, period or argument type, unknown dimension,
    missing output folder, HTTP failure, a query too large for the API)
    prints a concise ``Error: ...`` message on stderr and exits with code 1
    (a :class:`SystemExit`); the traceback goes to the log.
    """
    run(
        _Cli,
        name="pyabs-client",
        logger=_log,
        expected=(
            ValueError,
            TypeError,
            RuntimeError,
            OSError,
            requests.RequestException,
        ),
        bool_flags=_BOOL_FLAGS,
    )


def cli() -> None:
    """
    This function runs the ``pyabs-client`` console script (and ``python -m pyabs``).

    The console-script wrapper passes the entry point's return value to
    ``sys.exit``; this returns ``None``, so a successful command exits 0 after
    Fire has printed its output. It runs :func:`main`.
    """
    main()

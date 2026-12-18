"""
This module defines the public package interface for :mod:`pyabs`.

This package wraps the Australian Bureau of Statistics (ABS) Data API, a beta
SDMX 2.1 REST web service: prices, labour force, national accounts,
population, trade and the ABS's other datasets, each dataflow's series
addressed by a dot-separated key. The implementation lives in the modules
:mod:`pyabs.client` (the client), :mod:`pyabs.cli` (the command line),
:mod:`pyabs.exceptions`, :mod:`pyabs.models`, :mod:`pyabs.periods`,
:mod:`pyabs.keys`, :mod:`pyabs.structure`, :mod:`pyabs.frames` and
:mod:`pyabs.incremental`; the names most callers need are re-exported here,
so ``from pyabs import ABS`` is enough.

Exports:
    ABS: The client for dataflows, dimensions, codes, availability and data.
    Availability: When a dataflow was last updated and what it holds.
    KeySpec: What a series key argument accepts (a key string or a mapping
        of dimension values).
    build_key: Build a key from dimension values in key order.
    parse_period: Turn a period label into the first day of the period.
    BASE_URL: Root of the ABS Data API.
    ABS_LIMIT: The request limit every client keeps to (one a second).
    MAX_KEY_LENGTH: The longest key the API accepts (5,000 characters).
    ABSError: Raised when the service answers with an error.
    QueryTooLargeError: Raised when a data query times out or is too large.
    BlockedError: Raised when the API gateway refuses a request.
    RateLimitError: Raised when a client is asked to go faster than
        ``ABS_LIMIT``.
    main: Entry point for the ``python-fire`` command-line interface.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from pyabs.cli import main  # For re-exporting the CLI entry point
from pyabs.client import (
    ABS,  # For re-exporting the client
    ABS_LIMIT,  # For re-exporting the request limit
    BASE_URL,  # For re-exporting the API root
)
from pyabs.exceptions import (
    ABSError,  # For re-exporting the service error
    BlockedError,  # For re-exporting the gateway-block error
    QueryTooLargeError,  # For re-exporting the too-large-query error
    RateLimitError,  # For re-exporting the rate-limit error
)
from pyabs.keys import MAX_KEY_LENGTH, KeySpec, build_key  # For re-exporting the keys
from pyabs.models import Availability  # For re-exporting the availability type
from pyabs.periods import parse_period  # For re-exporting the period parser

#: The package version (kept equal to pyproject.toml and CITATION.cff).
__version__ = "0.2.0"

__all__ = [
    "ABS",
    "ABS_LIMIT",
    "BASE_URL",
    "MAX_KEY_LENGTH",
    "ABSError",
    "Availability",
    "BlockedError",
    "KeySpec",
    "QueryTooLargeError",
    "RateLimitError",
    "build_key",
    "main",
    "parse_period",
]

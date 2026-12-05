"""
Public package interface for :mod:`pyabs`.

This package wraps the Australian Bureau of Statistics (ABS) Data API, a beta
SDMX 2.1 REST web service: prices, labour force, national accounts,
population, trade and the ABS's other datasets, each dataflow's series
addressed by a dot-separated key. The implementation lives in
:mod:`pyabs.core`; the names most callers need are re-exported here, so
``from pyabs import ABS`` is enough.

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

from __future__ import annotations

from pyabs.core import (
    ABS,
    ABS_LIMIT,
    BASE_URL,
    MAX_KEY_LENGTH,
    ABSError,
    Availability,
    BlockedError,
    KeySpec,
    QueryTooLargeError,
    RateLimitError,
    build_key,
    main,
    parse_period,
)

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

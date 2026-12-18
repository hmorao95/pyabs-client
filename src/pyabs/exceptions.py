"""
This module defines the exceptions raised by :mod:`pyabs`.

:class:`ABSError` is the base of the package's own errors. ``RateLimitError``
comes from ``wrapkit`` and is raised when a client is asked to go faster than
:data:`pyabs.client.ABS_LIMIT`; it is re-exported here.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from wrapkit.http import RateLimitError  # For re-exporting wrapkit's rate-limit error

__all__ = ["ABSError", "BlockedError", "QueryTooLargeError", "RateLimitError"]


class ABSError(RuntimeError):
    """This class signals that the ABS service answered with an error."""


class QueryTooLargeError(ABSError):
    """
    This class signals that a data query timed out or its answer was too large for the API.

    The gateway stops a query after 30 seconds and refuses answers over
    10 MB, answering HTTP 504 or 500. Narrow the key or the period.
    """


class BlockedError(ABSError):
    """
    This class signals that the API gateway refused the request before it reached the service.

    The ABS gateway answers HTTP 403 ("Missing Authentication Token" or a
    "Request blocked" page) to requests without a User-Agent header and to
    paths it does not serve.
    """

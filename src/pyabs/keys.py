"""
This module handles dataflow references and series keys: building and checking them.

Pure helpers, no HTTP.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import re  # For validating flows and keys
from collections.abc import (
    Iterable,  # For telling code lists from single codes
    Mapping,  # For the key mapping type
    Sequence,  # For the dimension and code list types
)
from typing import Any, NamedTuple  # For loose key values and the flow tuple

#: The longest series key the API accepts (longer ones get HTTP 400). The
#: client refuses them before sending anything.
MAX_KEY_LENGTH = 5000

# The agency that owns every ABS dataflow.
_AGENCY = "ABS"

#: What a series key argument accepts: a key string (``1.10001.10.50+1.Q``;
#: empty parts are wildcards, ``+`` joins alternatives), a mapping of
#: dimension ids to a code, a list of codes or ``None`` (wildcard), or
#: ``None`` for every series of the dataflow.
KeySpec = str | Mapping[str, str | Sequence[str] | None] | None

# A dataflow reference: ``ID``, ``AGENCY,ID`` or ``AGENCY,ID,VERSION``.
_ID = r"[A-Za-z0-9_@$\-]+(?:\.[A-Za-z0-9_@$\-]+)*"
_FLOW = re.compile(rf"^(?:({_ID}),)?({_ID})(?:,([0-9][0-9.]*|latest)?)?$")

# A series key: codes, ``+`` alternatives and dots between dimensions.
_KEY_TEXT = re.compile(r"^[A-Za-z0-9_@$\-+.]*$")


# --------------------------------------------------------------------------- #
# Dataflows and keys
# --------------------------------------------------------------------------- #
class _Flow(NamedTuple):
    """This class is a dataflow reference: agency, id and version (if pinned)."""

    agency: str
    id: str
    version: str | None

    def data_ref(self) -> str:
        """
        This method returns the reference a data query takes.

        Returns:
            str: ``AGENCY,ID`` (the latest version) or ``AGENCY,ID,VERSION``.
        """
        return self.text()

    def structure_path(self) -> str:
        """
        This method returns the dataflow's path in a structure query.

        Returns:
            str: ``AGENCY/ID/VERSION``, ``latest`` when not pinned.
        """
        return f"{self.agency}/{self.id}/{self.version or 'latest'}"

    def text(self) -> str:
        """
        This method returns the reference as a user writes it.

        Returns:
            str: ``AGENCY,ID``, with ``,VERSION`` when pinned.
        """
        head = f"{self.agency},{self.id}"
        return f"{head},{self.version}" if self.version else head


def _flow(flow: str) -> _Flow:
    """
    This function parses and checks a dataflow reference.

    Args:
        flow (str): ``CPI``, ``ABS,CPI`` or ``ABS,CPI,2.0.0``. A bare id
            belongs to the agency ``ABS``. Case is kept: the service matches
            identifiers exactly.

    Returns:
        _Flow: The parts.

    Raises:
        ValueError: If it is not a dataflow reference.
    """
    text = re.sub(r"\s+", "", str(flow))
    m = _FLOW.match(text)
    if not m:
        msg = (
            f"{flow!r} is not a dataflow reference; use the id (CPI), "
            "ABS,ID or ABS,ID,VERSION (ABS,CPI,2.0.0)."
        )
        raise ValueError(msg)
    version = m[3] if m[3] and m[3] != "latest" else None
    return _Flow(m[1] or _AGENCY, m[2], version)


def _codes_text(value: object) -> str:
    """
    This function renders one dimension's value in a key: a code, ``+`` alternatives or a wildcard.

    Args:
        value (object): A code (``"50"`` or ``"50+1"``), several codes, or
            ``None`` for any. Any other scalar (such as the int ``50``) is one
            code.

    Returns:
        str: The key part (empty for a wildcard).
    """
    if value is None:
        return ""
    if isinstance(value, str) or not isinstance(value, Iterable):
        return str(value).strip()
    return "+".join(str(v).strip() for v in value if str(v).strip())


def build_key(dimensions: Sequence[str], values: Mapping[str, Any]) -> str:
    """
    This function builds a series key from dimension values, in the data structure's order.

    Dimension ids match ignoring case (``region`` or ``REGION``). A
    dimension left out, or given ``None`` or an empty list, is a wildcard.
    Codes are kept as given: the service matches them exactly.

    Args:
        dimensions (Sequence[str]): The dimension ids in key order (see
            :meth:`ABS.dimensions`).
        values (Mapping[str, Any]): Dimension id to a code, a ``+``-joined
            string of codes, a list of codes or ``None``.

    Returns:
        str: The key, such as ``1.10001..50+1.``.

    Raises:
        ValueError: If a name is not one of the dimensions, or two names are
            the same dimension (``region`` and ``REGION``).
    """
    order = [d.upper() for d in dimensions]
    given = {str(k).strip().upper(): v for k, v in values.items()}
    if len(given) < len(values):
        msg = (
            f"A dimension is named twice in {', '.join(map(str, values))}; give "
            "its codes together, as a list or joined by '+'."
        )
        raise ValueError(msg)
    if unknown := sorted(set(given) - set(order)):
        msg = (
            f"Unknown dimension(s) {', '.join(unknown)}; the key's dimensions "
            f"are {', '.join(order)}."
        )
        raise ValueError(msg)
    return ".".join(_codes_text(given.get(d)) for d in order)


def _key_text(key: str) -> str:
    """
    This function normalises and checks a key string.

    Args:
        key (str): Such as ``1.10001.10.50.Q``; ``all`` for every series.

    Returns:
        str: The key without blanks (``all`` for an empty one).

    Raises:
        ValueError: If it holds characters a key cannot have.
    """
    text = re.sub(r"\s+", "", str(key))
    if not text or text.lower() == "all":
        return "all"
    if not _KEY_TEXT.match(text):
        msg = f"{key!r} is not a series key (codes joined by dots, such as 1.10001.10.50.Q)."
        raise ValueError(msg)
    return text


def _check_length(key: str) -> str:
    """
    This function refuses a key longer than the API accepts.

    Args:
        key (str): The key text.

    Returns:
        str: ``key`` unchanged.

    Raises:
        ValueError: If it is longer than :data:`MAX_KEY_LENGTH`.
    """
    if len(key) > MAX_KEY_LENGTH:
        msg = (
            f"The key has {len(key):,} characters; the ABS Data API accepts at "
            f"most {MAX_KEY_LENGTH:,} (longer keys get HTTP 400). Split the "
            "codes over several calls, or use a wildcard."
        )
        raise ValueError(msg)
    return key

"""This module defines the records of :mod:`pyabs`: :class:`Availability` and the parsed structure."""

from __future__ import annotations  # For postponed evaluation of annotations

from typing import TYPE_CHECKING, NamedTuple  # For type-only imports and record tuples

if TYPE_CHECKING:
    import pandas as pd  # For the timestamp fields

    from pyabs.keys import _Flow  # For the flow type


# --------------------------------------------------------------------------- #
# Structure messages (SDMX-JSON 2.0)
# --------------------------------------------------------------------------- #
class _Component(NamedTuple):
    """This class is a dimension or attribute of a data structure."""

    id: str
    position: int | None
    codelist: tuple[str, str, str] | None  # (agency, id, version)
    concept: tuple[str, str]  # (scheme id, concept id)


class Availability(NamedTuple):
    """
    This class records what a dataflow (or a key of it) holds, from an "actual" content constraint.

    Attributes:
        flow (str): The dataflow, ``ABS,ID``.
        updated (pd.Timestamp | None): When the data last changed (the
            constraint's ``validFrom``, read as UTC); ``None`` for a key's
            availability, which the service computes on the fly.
        observations (int | None): The number of observations.
        start (pd.Timestamp | None): The start of the first period with data.
        end (pd.Timestamp | None): The end of the last period with data.
        codes (dict[str, tuple[str, ...]]): Each dimension's codes that have
            data.
    """

    flow: str
    updated: pd.Timestamp | None
    observations: int | None
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    codes: dict[str, tuple[str, ...]]


class _Structure(NamedTuple):
    """This class holds the parts of a dataflow's structure message this package uses."""

    flow: _Flow
    name: str
    dimensions: tuple[_Component, ...]
    attributes: tuple[_Component, ...]
    concepts: dict[tuple[str, str], str]
    codelists: dict[tuple[str, str, str], dict[str, str]]
    availability: Availability | None

"""
This module parses the SDMX-JSON structure and availability messages.

Pure helpers, no HTTP: dataflows, components, concepts, code lists, the
current constraint and the code checks.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import json  # For decoding structure messages
import re  # For splitting SDMX URNs
from collections.abc import Mapping  # For the JSON item type
from typing import Any  # For JSON values

import pandas as pd  # For the dataflow list and timestamps

from pyabs.exceptions import ABSError  # For the malformed-message error
from pyabs.keys import _AGENCY, _Flow  # For the default agency and flow type
from pyabs.models import Availability, _Component, _Structure  # For the record types

# An SDMX URN: ``...=AGENCY:ID(VERSION)``, then ``.ITEM`` for a concept.
_URN = re.compile(r"=([^:=]+):([^(]+)\(([^)]*)\)(?:\.(.+))?$")


def _json(text: str) -> dict[str, Any]:
    """
    This function parses a structure message and returns its ``data`` part.

    Args:
        text (str): The SDMX-JSON document.

    Returns:
        dict[str, Any]: The message's ``data`` object (empty if missing).

    Raises:
        ABSError: If the text is not an SDMX-JSON message.
    """
    try:
        message = json.loads(text)
    except ValueError as exc:
        msg = f"Unexpected answer from the ABS (not JSON): {text[:200]!r}"
        raise ABSError(msg) from exc
    if not isinstance(message, dict):
        msg = (
            f"Unexpected answer from the ABS (not an SDMX-JSON message): {text[:200]!r}"
        )
        raise ABSError(msg)
    data = message.get("data")
    return data if isinstance(data, dict) else {}


def _urn(urn: object) -> tuple[str, str, str, str]:
    """
    This function splits an SDMX URN.

    Args:
        urn (object): Such as ``urn:...Codelist=ABS:CL_FREQ(1.0.0)`` or
            ``urn:...Concept=ABS:CS_COMMON(1.0.0).FREQ``.

    Returns:
        tuple[str, str, str, str]: Agency, id, version and item (``""`` where
        absent; all empty for anything that is not a URN).
    """
    m = _URN.search(str(urn or ""))
    if not m:
        return "", "", "", ""
    return m[1], m[2], m[3], m[4] or ""


def _name(item: Mapping[str, Any]) -> str:
    """
    This function returns an item's English name (or its name, or its id).

    Args:
        item (Mapping[str, Any]): A dataflow, concept, codelist or code.

    Returns:
        str: The name.
    """
    names = item.get("names")
    if isinstance(names, Mapping) and names.get("en"):
        return str(names["en"]).strip()
    if item.get("name"):
        return str(item["name"]).strip()
    return str(item.get("id", ""))


def _parse_dataflows(text: str) -> pd.DataFrame:
    """
    This function reads the dataflow list.

    Args:
        text (str): A ``dataflow/ABS`` structure message (stubs suffice).

    Returns:
        pd.DataFrame: Columns ``[agency, flow, version, name]``, sorted by
        agency and flow.
    """
    rows = [
        {
            "agency": str(flow.get("agencyID", "")),
            "flow": str(flow.get("id", "")),
            "version": str(flow.get("version", "")),
            "name": _name(flow),
        }
        for flow in _json(text).get("dataflows", [])
    ]
    frame = pd.DataFrame(rows, columns=["agency", "flow", "version", "name"])
    return frame.sort_values(["agency", "flow"]).reset_index(drop=True)


def _component(item: Mapping[str, Any]) -> _Component:
    """
    This function reads a dimension or attribute definition.

    Args:
        item (Mapping[str, Any]): A dimension or attribute object.

    Returns:
        _Component: Its id, key position, code list and concept.
    """
    cid = str(item.get("id", ""))
    representation = item.get("localRepresentation") or {}
    agency, list_id, version, _ = _urn(representation.get("enumeration"))
    _, scheme, _, concept = _urn(item.get("conceptIdentity"))
    position = item.get("position")
    return _Component(
        cid,
        int(position) if position is not None else None,
        (agency, list_id, version) if list_id else None,
        (scheme, concept or cid),
    )


def _timestamp(text: object) -> pd.Timestamp | None:
    """
    This function parses a timestamp from a structure message.

    Args:
        text (object): Such as ``2026-11-25T01:00:00``.

    Returns:
        pd.Timestamp | None: The time (read as UTC when no zone is given, as
        the ABS writes them), or ``None``.
    """
    if not text:
        return None
    try:
        stamp = pd.Timestamp(str(text).strip())
    except ValueError:
        return None
    return stamp.tz_localize("UTC") if stamp.tzinfo is None else stamp.tz_convert("UTC")


def _period_bound(span: Mapping[str, Any], name: str) -> pd.Timestamp | None:
    """
    This function reads one end of a constraint's time range.

    Args:
        span (Mapping[str, Any]): The ``timeRange`` object.
        name (str): ``startPeriod`` or ``endPeriod``.

    Returns:
        pd.Timestamp | None: The bound (without a zone), or ``None``.
    """
    bound = span.get(name)
    stamp = _timestamp(bound.get("period") if isinstance(bound, Mapping) else bound)
    return stamp.tz_localize(None) if stamp is not None else None


def _availability(constraint: Mapping[str, Any]) -> Availability:
    """
    This function reads an "actual" content constraint.

    Args:
        constraint (Mapping[str, Any]): A data constraint with role Actual.

    Returns:
        Availability: The update time, observation count, period range and
        codes with data.
    """
    attached = (constraint.get("constraintAttachment") or {}).get("dataflows") or [""]
    agency, flow_id, _, _ = _urn(attached[0])
    count = None
    for note in constraint.get("annotations", []):
        if note.get("id") == "obs_count":
            title = str(note.get("title", "")).strip()
            count = int(title) if title.isdigit() else None
    codes: dict[str, tuple[str, ...]] = {}
    start = end = None
    for region in constraint.get("cubeRegions", [])[:1]:
        for kv in region.get("keyValues", []):
            values = tuple(
                str(v.get("value", "")).strip() for v in kv.get("values", [])
            )
            if values:
                codes[str(kv.get("id", ""))] = values
            if isinstance(span := kv.get("timeRange"), Mapping):
                start = _period_bound(span, "startPeriod")
                end = _period_bound(span, "endPeriod")
    return Availability(
        flow=f"{agency},{flow_id}" if flow_id else "",
        updated=_timestamp(constraint.get("validFrom")),
        observations=count,
        start=start,
        end=end,
        codes=codes,
    )


def _current_constraint(data: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """
    This function picks the "actual" content constraint in force now.

    The ABS keeps two (``CR_A_<ID>`` and ``CR_B_<ID>``), one per release
    slot, each with ``validFrom`` and, once replaced, ``validTo``. The one in
    force has started and not ended; failing that, the latest to start.

    Args:
        data (Mapping[str, Any]): A structure message's ``data`` object.

    Returns:
        Mapping[str, Any] | None: The constraint, or ``None`` if there is none.
    """
    found = [
        c
        for key in ("dataConstraints", "contentConstraints")
        for c in data.get(key, [])
        if str(c.get("role", c.get("type", ""))).lower() == "actual"
    ]
    if not found:
        return None
    now = pd.Timestamp.now(tz="UTC")
    earliest = pd.Timestamp.min.tz_localize("UTC")

    def started(c: Mapping[str, Any]) -> pd.Timestamp:
        """
        This function returns when a constraint starts.

        Args:
            c (Mapping[str, Any]): The constraint.

        Returns:
            pd.Timestamp: Its ``validFrom``, or the earliest time.
        """
        return _timestamp(c.get("validFrom")) or earliest

    def in_force(c: Mapping[str, Any]) -> bool:
        """
        This function tells whether a constraint applies now.

        Args:
            c (Mapping[str, Any]): The constraint.

        Returns:
            bool: True if it has started and not ended.
        """
        ends = _timestamp(c.get("validTo"))
        return started(c) <= now and (ends is None or ends > now)

    best: Mapping[str, Any] = max(
        [c for c in found if in_force(c)] or found, key=started
    )
    return best


def _concepts(data: Mapping[str, Any]) -> dict[tuple[str, str], str]:
    """
    This function reads the concept names of a structure message.

    Args:
        data (Mapping[str, Any]): The message's ``data`` object.

    Returns:
        dict[tuple[str, str], str]: (scheme id, concept id) to its name.
    """
    return {
        (str(scheme.get("id", "")), str(c.get("id", ""))): _name(c)
        for scheme in data.get("conceptSchemes", [])
        for c in scheme.get("concepts", [])
    }


def _codelists(data: Mapping[str, Any]) -> dict[tuple[str, str, str], dict[str, str]]:
    """
    This function reads the code lists of a structure message.

    Args:
        data (Mapping[str, Any]): The message's ``data`` object.

    Returns:
        dict[tuple[str, str, str], dict[str, str]]: (agency, id, version) to
        each code's name.
    """
    return {
        (
            str(cl.get("agencyID", "")),
            str(cl.get("id", "")),
            str(cl.get("version", "")),
        ): {str(c.get("id", "")): _name(c) for c in cl.get("codes", [])}
        for cl in data.get("codelists", [])
    }


def _parse_structure(text: str, flow: _Flow) -> _Structure:
    """
    This function reads a dataflow's structure message (with ``references=all``).

    Code lists are keyed by agency, id and version, because one message can
    hold two versions of a list.

    Args:
        text (str): The structure message.
        flow (_Flow): The dataflow asked for.

    Returns:
        _Structure: The dataflow, dimensions in key order, attributes, concept
        names, code lists and availability.

    Raises:
        ABSError: If the message has no such dataflow or no data structure.
    """
    data = _json(text)
    flows = [
        d
        for d in data.get("dataflows", [])
        if d.get("id") == flow.id and d.get("agencyID", _AGENCY) == flow.agency
    ]
    if not flows:
        msg = f"The ABS sent no dataflow {flow.text()}."
        raise ABSError(msg)
    dataflow = flows[0]
    _, dsd_id, dsd_version, _ = _urn(dataflow.get("structure"))
    dsds = data.get("dataStructures", [])
    wanted = [
        d for d in dsds if (d.get("id"), d.get("version")) == (dsd_id, dsd_version)
    ]
    candidates = wanted or dsds
    if not candidates:
        msg = f"The ABS sent no data structure for {flow.text()}."
        raise ABSError(msg)
    parts = candidates[0].get("dataStructureComponents", {})
    dims = (parts.get("dimensionList") or {}).get("dimensions", [])
    attrs = (parts.get("attributeList") or {}).get("attributes", [])
    actual = _current_constraint(data)
    return _Structure(
        flow=_Flow(str(dataflow.get("agencyID", flow.agency)), flow.id, flow.version),
        name=_name(dataflow),
        dimensions=tuple(sorted(map(_component, dims), key=lambda d: d.position or 0)),
        attributes=tuple(map(_component, attrs)),
        concepts=_concepts(data),
        codelists=_codelists(data),
        availability=_availability(actual) if actual is not None else None,
    )


def _concept_name(spec: _Structure, component: _Component) -> str:
    """
    This function returns a component's concept name.

    Args:
        spec (_Structure): The structure.
        component (_Component): A dimension or attribute.

    Returns:
        str: The name, or the id when the concept is not in the message.
    """
    if name := spec.concepts.get(component.concept):
        return name
    by_id = [n for (_, cid), n in spec.concepts.items() if cid == component.concept[1]]
    return by_id[0] if by_id else component.id


def _find_component(spec: _Structure, name: str) -> _Component:
    """
    This function finds a dimension or attribute by id, ignoring case.

    Args:
        spec (_Structure): The structure.
        name (str): The id.

    Returns:
        _Component: The component.

    Raises:
        ValueError: If there is none.
    """
    wanted = name.strip().upper()
    found = {c.id.upper(): c for c in (*spec.attributes, *spec.dimensions)}.get(wanted)
    if found is None:
        dims = ", ".join(d.id for d in spec.dimensions)
        msg = f"{spec.flow.id} has no dimension {name!r}; its dimensions are {dims}."
        raise ValueError(msg)
    return found


def _check_codes(spec: _Structure, key: str) -> None:
    """
    This function checks every code of a key against its dimension's code list.

    Args:
        spec (_Structure): The structure.
        key (str): The key, one part per dimension.

    Raises:
        ValueError: If a code is not in its dimension's code list (with a
            hint when only its case differs).
    """
    for dim, part in zip(spec.dimensions, key.split("."), strict=True):
        listing = spec.codelists.get(dim.codelist) if dim.codelist else None
        if not listing:
            continue
        for code in filter(None, part.split("+")):
            if code in listing:
                continue
            close = [c for c in listing if c.lower() == code.lower()]
            hint = f" Did you mean {close[0]!r}?" if close else ""
            msg = (
                f"{code!r} is not a code of {spec.flow.id}'s {dim.id}.{hint} "
                f"See codes({spec.flow.id!r}, {dim.id!r})."
            )
            raise ValueError(msg)

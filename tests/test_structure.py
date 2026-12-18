"""This module tests :mod:`pyabs.structure`: parsing structure messages and constraints."""

from __future__ import annotations  # For postponed evaluation of annotations

import json  # For editing structure messages

import pandas as pd  # For the expected timestamps
import pytest  # For raises

from fakes import load  # For reading fixtures
from pyabs import (
    ABSError,  # For the malformed-message error
    keys,  # For parsing flow references
    models,  # For the record types
    structure,  # For the structure helpers under test
)


def test_structure_errors() -> None:
    """This function checks that messages without the dataflow or a data structure are errors."""
    text = load("structure_cpi.json")
    with pytest.raises(ABSError, match="sent no dataflow ABS,LF"):
        structure._parse_structure(text, keys._flow("LF"))
    message = json.loads(text)
    message["data"]["dataStructures"] = []
    with pytest.raises(ABSError, match="no data structure"):
        structure._parse_structure(json.dumps(message), keys._flow("CPI"))
    with pytest.raises(ABSError, match="not JSON"):
        structure._json("NoRecordsFound")
    with pytest.raises(ABSError, match="not an SDMX-JSON message"):
        structure._json("[1, 2]")
    assert structure._json('{"meta": {}}') == {}


def test_helpers_fallbacks() -> None:
    """This function checks that URNs, names, concepts and timestamps fall back sensibly."""
    assert structure._urn("urn:x.Codelist=ABS:CL_FREQ(1.0.0)") == (
        "ABS",
        "CL_FREQ",
        "1.0.0",
        "",
    )
    assert structure._urn("urn:x.Concept=ABS:CS_COMMON(1.0.0).FREQ")[3] == "FREQ"
    assert structure._urn(None) == ("", "", "", "")
    assert structure._name({"name": "Plain"}) == "Plain"
    assert structure._name({"id": "ID"}) == "ID"
    spec = structure._parse_structure(load("structure_cpi.json"), keys._flow("CPI"))
    other = spec.dimensions[3]._replace(concept=("ELSEWHERE", "REGION"))
    assert structure._concept_name(spec, other) == "Region"
    unknown = spec.dimensions[0]._replace(id="ZZ", concept=("X", "ZZ"))
    assert structure._concept_name(spec, unknown) == "ZZ"
    assert structure._timestamp(None) is None
    assert structure._timestamp("not a time") is None
    assert structure._timestamp("2026-01-02T03:00:00+01:00") == pd.Timestamp(
        "2026-01-02T02:00:00Z"
    )
    bare = structure._component({"id": "X"})
    assert bare == models._Component("X", None, None, ("", "X"))


def test_current_constraint_choice() -> None:
    """This function checks that a constraint in force beats one ended or not yet started, else the latest to start wins."""
    old = {"id": "A", "role": "Actual", "validFrom": "2020-01-01T00:00:00",
           "validTo": "2020-06-01T00:00:00"}  # fmt: skip
    now = {"id": "B", "role": "Actual", "validFrom": "2021-01-01T00:00:00"}
    future = {"id": "C", "role": "Actual", "validFrom": "2999-01-01T00:00:00"}
    allowed = {"id": "D", "role": "Allowed"}
    pick = structure._current_constraint
    assert pick({"dataConstraints": [old, now, future, allowed]}) == now
    assert pick({"dataConstraints": [old, future]}) == future
    assert pick({"contentConstraints": [{"id": "E", "type": "Actual"}]}) is not None
    assert pick({"dataConstraints": [allowed]}) is None
    empty = structure._availability({"id": "X"})
    assert empty == models.Availability("", None, None, None, None, {})

"""This module tests :mod:`pyabs.keys`: dataflow references and series keys."""

from __future__ import annotations  # For postponed evaluation of annotations

import numpy as np  # For a numpy integer code
import pytest  # For raises

from fakes import CPI, DIMS  # For the CPI dataflow and dims
from pyabs import MAX_KEY_LENGTH, build_key, keys  # For the key helpers under test


def test_flow_references() -> None:
    """This function checks that bare ids belong to ABS, that AGENCY,ID and AGENCY,ID,VERSION parse, and that case is kept."""
    bare = keys._flow("CPI")
    assert bare == keys._Flow("ABS", "CPI", None)
    assert bare.data_ref() == "ABS,CPI"
    assert bare.structure_path() == "ABS/CPI/latest"
    assert keys._flow(" ABS , CPI ").text() == CPI
    pinned = keys._flow("ABS,CPI,2.0.0")
    assert pinned.version == "2.0.0"
    assert pinned.data_ref() == "ABS,CPI,2.0.0"
    assert pinned.structure_path() == "ABS/CPI/2.0.0"
    assert keys._flow("ABS,CPI,latest").version is None
    with pytest.raises(ValueError, match="is not a dataflow reference"):
        keys._flow("ABS/CPI")


def test_build_key() -> None:
    """This function checks that keys follow the dimension order; missing dimensions are wildcards."""
    assert build_key(DIMS, {"region": ["50", "1"], "Measure": "1"}) == "1...50+1."
    assert build_key(DIMS, {"freq": "Q", "tsest": None}) == "....Q"
    assert build_key(DIMS, {"index": 10001, "tsest": np.int64(10)}) == ".10001.10.."
    assert build_key(DIMS, {}) == "...."
    with pytest.raises(ValueError, match="named twice in region, REGION; give"):
        build_key(DIMS, {"region": "50", "REGION": "1"})
    with pytest.raises(ValueError, match=r"Unknown dimension\(s\) STATE"):
        build_key(DIMS, {"state": "1"})


def test_key_text_and_length() -> None:
    """This function checks that key strings lose blanks; 'all' means every series; long keys are refused."""
    assert keys._key_text(" 1.10001.10.50.Q ") == "1.10001.10.50.Q"
    assert keys._key_text("") == "all"
    assert keys._key_text("ALL") == "all"
    with pytest.raises(ValueError, match="is not a series key"):
        keys._key_text("1/../Q")
    ok = "1" * MAX_KEY_LENGTH
    assert keys._check_length(ok) == ok
    with pytest.raises(ValueError, match=r"5,001 characters.*at most 5,000"):
        keys._check_length(ok + "1")

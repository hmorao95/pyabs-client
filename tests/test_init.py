"""This module tests the package interface: versions."""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the repository root


def test_version_matches_citation() -> None:
    """This function checks that the version in pyproject.toml, CITATION.cff and the README agree."""
    root = Path(__file__).resolve().parents[1]
    pyproject = (root / "pyproject.toml").read_text("utf-8")
    citation = (root / "CITATION.cff").read_text("utf-8")
    readme = (root / "README.md").read_text("utf-8")
    version = pyproject.split('version = "', 1)[1].split('"', 1)[0]
    assert f'version: "{version}"' in citation
    assert f"(v{version})" in readme

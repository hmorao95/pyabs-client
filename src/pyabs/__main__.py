"""
Module entry point enabling ``python -m pyabs``.

Running the package as a module delegates to :func:`pyabs.core.main`, which
launches the Fire-generated command-line interface, the same as the
``pyabs-client`` console script.
"""

from __future__ import annotations

from pyabs.core import main

if __name__ == "__main__":
    main()

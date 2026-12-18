"""
This module runs the command-line interface as ``python -m pyabs``.

The ``pyabs-client`` console script runs the same :func:`pyabs.cli.cli`.
"""

from pyabs.cli import cli  # For the CLI entry point

if __name__ == "__main__":
    cli()

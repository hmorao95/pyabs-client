"""
Run the command-line interface as ``python -m pyabs``.

The ``pyabs-client`` console script runs the same :func:`pyabs.cli.cli`.
"""

from pyabs.cli import cli

if __name__ == "__main__":
    cli()

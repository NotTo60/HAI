"""The console script must import after the package is installed."""

import sys

import pytest

from hai.cli_threaded import main


def test_cli_help_exits_cleanly():
    argv = sys.argv
    try:
        sys.argv = ["hai", "--help"]
        with pytest.raises(SystemExit) as exc:
            main()
    finally:
        sys.argv = argv
    assert exc.value.code == 0

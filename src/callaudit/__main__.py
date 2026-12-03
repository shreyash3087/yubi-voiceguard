"""Module entrypoint for `python -m callaudit`."""

from __future__ import annotations

import sys

from callaudit.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

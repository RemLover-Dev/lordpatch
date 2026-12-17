"""Allows running the package via `python -m lordpatch`."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
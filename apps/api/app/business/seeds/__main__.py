"""Executable module entrypoint for `python -m app.business.seeds`."""

from app.business.seeds.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

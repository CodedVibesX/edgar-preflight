"""Module entry point so ``python -m edgar_preflight`` works."""
from edgar_preflight.cli import main

if __name__ == "__main__":
    raise SystemExit(main())

"""Pytest configuration shared across the test suite."""
import sys
from pathlib import Path

# ensure the package is importable when running `pytest` from the repo root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

#!/usr/bin/env python3
"""CLI wrapper to validate a BGRG v2.1-Core store (`passages.jsonl` + `annotations.jsonl`)."""

from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from bayan_dataset.store_validator import cli_main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(cli_main())

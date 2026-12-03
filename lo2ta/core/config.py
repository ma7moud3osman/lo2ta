"""Runtime configuration read from the environment (see .env.example)."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_URL = f"sqlite:///{PROJECT_ROOT / 'data' / 'lo2ta.db'}"


def db_url() -> str:
    return os.environ.get("LO2TA_DB_URL", DEFAULT_DB_URL)

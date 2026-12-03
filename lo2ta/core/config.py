"""Runtime configuration read from the environment (see .env.example)."""

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_URL = f"sqlite:///{PROJECT_ROOT / 'data' / 'lo2ta.db'}"


def db_url() -> str:
    return normalize_db_url(os.environ.get("LO2TA_DB_URL") or DEFAULT_DB_URL)


def normalize_db_url(url: str) -> str:
    """Accept Supabase/Postgres URLs as copied from the dashboard (postgres:// or postgresql://)
    and use the psycopg 3 driver."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from .env into os.environ (existing variables win)."""
    path = path or PROJECT_ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

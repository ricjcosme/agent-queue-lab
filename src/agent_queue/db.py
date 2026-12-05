from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path


def connect(url: str | None = None):
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(url or os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=5)


@contextmanager
def tx(url: str | None = None):
    with connect(url) as conn:
        yield conn


def jsonb(value):
    from psycopg.types.json import Jsonb
    return Jsonb(value)


def migrate(path: Path | None = None, url: str | None = None):
    path = path or Path(os.environ.get("MIGRATIONS_DIR", "migrations"))
    files = sorted(path.glob("*.sql"))
    if not files:
        raise RuntimeError(f"No migration files in {path}")
    with tx(url) as c:
        c.execute("SELECT pg_advisory_xact_lock(827341009)")
        c.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name text PRIMARY KEY)")
        for file in files:
            if not c.execute("SELECT 1 FROM schema_migrations WHERE name=%s", (file.name,)).fetchone():
                c.execute(file.read_text())
                c.execute("INSERT INTO schema_migrations(name) VALUES(%s)", (file.name,))

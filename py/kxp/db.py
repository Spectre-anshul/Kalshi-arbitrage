"""Database connection + a tiny migration runner.

Migrations are numbered .sql files. Each runs once, inside a transaction, and
is recorded in schema_migrations. To change the schema later you ADD a file;
you never edit one that already ran (other machines already applied it).
"""
from __future__ import annotations

import pathlib

import psycopg
from psycopg.rows import dict_row

from . import config

MIGRATIONS = pathlib.Path(__file__).parent / "migrations"


def connect(url: str | None = None) -> psycopg.Connection:
    return psycopg.connect(url or config.DATABASE_URL, row_factory=dict_row)


def migrate(conn: psycopg.Connection) -> list[str]:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ DEFAULT now())")
    done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        if path.name in done:
            continue
        with conn.transaction():
            conn.execute(path.read_text())
            conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
        applied.append(path.name)
    conn.commit()
    return applied


if __name__ == "__main__":
    with connect() as c:
        names = migrate(c)
        print("applied:", ", ".join(names) if names else "nothing (up to date)")

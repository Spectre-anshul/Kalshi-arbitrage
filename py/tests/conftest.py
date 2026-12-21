"""Shared test fixtures.

DB tests need a real Postgres. They use KX_TEST_DATABASE_URL (a separate,
throwaway database) and wipe it before every test. No Postgres? They skip.
"""
import os
import pathlib
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from kxp import db  # noqa: E402

TEST_URL = os.environ.get("KX_TEST_DATABASE_URL", "postgresql://kx:kx@localhost:5432/kalshi_test")


def fresh_db(url: str = TEST_URL):
    """Wipe the test database and migrate it. Never leaves a connection open on failure:
    a half-failed migration used to keep its transaction (and its locks) open, so the
    NEXT test's DROP SCHEMA waited forever and the whole suite hung."""
    c = db.connect(url)
    try:
        # Fail fast instead of hanging if anything else still holds a lock.
        c.execute("SET lock_timeout = '10s'")
        c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
        c.commit()
        db.migrate(c)
    except BaseException:
        c.rollback()
        c.close()
        raise
    return c


@pytest.fixture
def conn():
    try:
        c = db.connect(TEST_URL)
        c.close()
    except Exception as e:  # pragma: no cover
        pytest.skip(f"no test database: {e}")
    c = fresh_db()
    yield c
    c.close()

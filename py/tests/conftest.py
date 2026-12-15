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


@pytest.fixture
def conn():
    try:
        c = db.connect(TEST_URL)
    except Exception as e:  # pragma: no cover
        pytest.skip(f"no test database: {e}")
    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    c.commit()
    db.migrate(c)
    yield c
    c.close()

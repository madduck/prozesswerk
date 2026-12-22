"""The shared PostgreSQL fixture uses the server named for development."""

import os

import pytest
from sqlalchemy import Engine
from sqlalchemy.engine import make_url

# Read at import time: the autouse fixture in tests/conftest.py removes the variable.
EXTERNAL_DATABASE_URL = os.environ.get("PROZESSWERK_TEST_DATABASE_URL")


@pytest.mark.skipif(
    EXTERNAL_DATABASE_URL is None, reason="PROZESSWERK_TEST_DATABASE_URL is unset"
)
def test_fixture_connects_to_the_named_server(postgres: Engine) -> None:
    assert EXTERNAL_DATABASE_URL is not None
    expected = make_url(EXTERNAL_DATABASE_URL)
    assert (postgres.url.host, postgres.url.port) == (expected.host, expected.port)

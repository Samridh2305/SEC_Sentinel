"""Keeps the tests free of charge and out of the real database."""
import os

# Set before the app is imported: a test that forgets to fake Claude then
# fails to connect instead of making a paid call.
os.environ["ANTHROPIC_BASE_URL"] = "http://127.0.0.1:9"
os.environ["ANTHROPIC_API_URL"] = "http://127.0.0.1:9"

import pytest
from sqlalchemy.orm import Session

from db.database import engine


@pytest.fixture
def db_session():
    """A real database session whose changes, even commits, are undone."""
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(
            bind=connection, join_transaction_mode="create_savepoint"
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()

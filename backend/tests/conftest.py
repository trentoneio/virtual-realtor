import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://realtor:realtor@127.0.0.1:55432/realtor_test",
)


@pytest.fixture
def db_session():
    engine = create_engine(TEST_DATABASE_URL)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        engine.dispose()
        pytest.skip(
            f"test database unreachable ({exc.__class__.__name__}); "
            "start it with scripts/test-db.sh"
        )
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()

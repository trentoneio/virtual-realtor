import os

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://realtor:realtor@127.0.0.1:55432/realtor_test",
)


@pytest.fixture(scope="session")
def db_engine():
    """Engine on the test DB with all tables created once per session."""
    from realtor.db.models import Base
    from realtor.db.session import make_engine

    engine = make_engine(TEST_DATABASE_URL)
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        engine.dispose()
        pytest.skip(
            f"test database unreachable ({exc.__class__.__name__}); "
            "start it with scripts/test-db.sh"
        )
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(db_engine):
    """Session on a freshly truncated database."""
    from realtor.db.models import Base

    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with db_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    with Session(db_engine) as session:
        yield session
        session.rollback()

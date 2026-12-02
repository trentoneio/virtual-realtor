from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
MIGRATION_DB = "realtor_migration_test"


@pytest.fixture
def migration_url(db_engine):
    """URL of a throwaway database, dropped after the test."""
    base = db_engine.url
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB}"))
        conn.execute(text(f"CREATE DATABASE {MIGRATION_DB}"))
    try:
        yield make_url(base.render_as_string(hide_password=False)).set(
            database=MIGRATION_DB
        ).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f"DROP DATABASE IF EXISTS {MIGRATION_DB}"))
        admin.dispose()


def test_migration_matches_models(migration_url):
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={migration_url}"]})()

    command.upgrade(cfg, "head")
    # Raises CommandError when the models differ from the migrated schema.
    command.check(cfg)

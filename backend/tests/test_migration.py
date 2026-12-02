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


def test_location_backfilled_for_single_location_searches(migration_url):
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.cmd_opts = type("Opts", (), {"x": [f"url={migration_url}"]})()
    command.upgrade(cfg, "0004")

    engine = create_engine(migration_url)
    try:
        with engine.begin() as conn:
            for sid, locations, pending in (
                (1, '["Boise, ID"]', False),
                (2, '["Boise, ID", "Meridian, ID"]', False),
                (3, '["Meridian, ID"]', True),  # just moved from elsewhere
            ):
                conn.execute(
                    text(
                        "INSERT INTO searches (id, name, criteria, "
                        "quick_interval_hours, sweep_interval_hours, "
                        "price_drop_threshold, rebaseline_pending, created_at) "
                        "VALUES (:id, :name, CAST(:criteria AS jsonb), 4, 24, 0, "
                        ":pending, now())"
                    ),
                    {
                        "id": sid,
                        "pending": pending,
                        "name": f"s{sid}",
                        "criteria": f'{{"locations": {locations}}}',
                    },
                )
                conn.execute(
                    text(
                        "INSERT INTO listings (id, source_id, address, "
                        "first_seen_at, last_seen_at) VALUES (:id, :src, 'x', "
                        "now(), now())"
                    ),
                    {"id": sid, "src": f"src-{sid}"},
                )
                conn.execute(
                    text(
                        "INSERT INTO search_listings (search_id, listing_id, "
                        "status, resurfaced, off_market, passed, breakdown, "
                        "notes, commutes, notified, first_seen_at) VALUES "
                        "(:id, :id, 'new', false, false, true, '[]', '[]', "
                        "'[]', false, now())"
                    ),
                    {"id": sid},
                )

        command.upgrade(cfg, "head")

        with engine.connect() as conn:
            rows = dict(
                conn.execute(
                    text("SELECT search_id, location FROM search_listings")
                ).all()
            )
        # One location: it must be where the home came from. Several: unknown.
        assert rows == {1: "Boise, ID", 2: None, 3: None}
    finally:
        engine.dispose()

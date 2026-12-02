"""record the search location that returned each home

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-02 18:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'search_listings', sa.Column('location', sa.String(), nullable=True)
    )
    # With a single location, every home must have come from it, unless
    # the location was just changed (re-baseline pending): those homes
    # may come from the old one, so they stay unknown.
    op.execute(
        """
        UPDATE search_listings AS sl
        SET location = s.criteria -> 'locations' ->> 0
        FROM searches AS s
        WHERE sl.search_id = s.id
          AND sl.location IS NULL
          AND NOT s.rebaseline_pending
          AND jsonb_typeof(s.criteria -> 'locations') = 'array'
          AND jsonb_array_length(s.criteria -> 'locations') = 1
        """
    )


def downgrade() -> None:
    op.drop_column('search_listings', 'location')

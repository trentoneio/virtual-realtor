"""rebaseline after a location change

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-01 23:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'searches',
        sa.Column(
            'rebaseline_pending',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        'search_listings',
        sa.Column(
            'out_of_area',
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column('search_listings', 'out_of_area')
    op.drop_column('searches', 'rebaseline_pending')

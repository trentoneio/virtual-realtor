"""search_listing last_price

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-01 20:00:00
"""
from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        'search_listings', sa.Column('last_price', sa.BigInteger(), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('search_listings', 'last_price')

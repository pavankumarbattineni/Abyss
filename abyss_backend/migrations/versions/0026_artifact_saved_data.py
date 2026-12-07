"""Saved data of pages and components: artifacts.data

What a page or component keeps in localStorage, saved for its owner across
visits and versions (string keys and values, ARTIFACT_DATA_MAX_BYTES at most).
Nullable: nothing saved yet.

Revision ID: 0026
Revises: 0025
Create Date: 2026-12-07 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0025'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('artifacts', sa.Column('data', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('artifacts', 'data')

"""Stored artifact thumbnails: artifacts.thumbnail, artifacts.thumbnail_version

A small picture of a page or component, made in the browser from its live
preview, and the version it shows. Lists show it instead of running a live
preview per card; a newer version makes it stale until its own is stored.
Both nullable: existing artifacts get one the next time a card previews them.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-07 15:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('artifacts', sa.Column('thumbnail', sa.LargeBinary(), nullable=True))
    op.add_column('artifacts', sa.Column('thumbnail_version', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('artifacts', 'thumbnail_version')
    op.drop_column('artifacts', 'thumbnail')

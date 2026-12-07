"""Pages and components in several files: artifact_versions.files

A version's other files (path -> text) beside its entry file, which stays in
content (index.html, App.jsx). Nullable: a single file has none.

Revision ID: 0027
Revises: 0026
Create Date: 2026-12-07 21:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('artifact_versions', sa.Column('files', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('artifact_versions', 'files')

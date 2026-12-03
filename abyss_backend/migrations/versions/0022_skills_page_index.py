"""Index for the Skills list, a page at a time

skills (user_id, updated_at DESC, id DESC): a user's skills, most recently
updated first, read straight off the index however deep the page (the library
has no size limit). Built CONCURRENTLY: the table stays usable meanwhile.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-03 12:00:00
"""
from typing import Sequence, Union

from alembic import op


revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_skills_user_updated "
            "ON skills (user_id, updated_at DESC, id DESC)"
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS ix_skills_user_updated")

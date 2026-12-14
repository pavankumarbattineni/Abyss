"""Provider keys the user removed are deleted for good

Removing a provider key used to only mark it inactive, keeping the encrypted
key; it is now deleted (llm_credential_service.delete_credential). This
deletes the ones removed before.

Revision ID: 0028
Revises: 0027
Create Date: 2026-12-14 18:00:00
"""
from typing import Sequence, Union

from alembic import op


revision: str = '0028'
down_revision: Union[str, Sequence[str], None] = '0027'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DELETE FROM llm_credentials WHERE is_active = false")


def downgrade() -> None:
    # The keys are gone: nothing to bring back.
    pass

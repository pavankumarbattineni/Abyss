"""reasoning_mode 'prompt' becomes 'none': the <reasoning> prompt protocol is removed

Every model now reasons natively or shows no thinking; the prompt protocol
(a <reasoning> block the model wrote as text) is gone from the code. A model
not flagged 'native' runs plain, so its value is 'none'.

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-30 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(sa.text("UPDATE provider_models SET reasoning_mode = 'none' WHERE reasoning_mode = 'prompt'"))
    op.alter_column('provider_models', 'reasoning_mode', server_default='none')


def downgrade() -> None:
    op.alter_column('provider_models', 'reasoning_mode', server_default='prompt')
    op.execute(sa.text("UPDATE provider_models SET reasoning_mode = 'prompt' WHERE reasoning_mode = 'none'"))

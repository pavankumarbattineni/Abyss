"""Reasoning tokens on runs and traces, and each run's usage by part

stream_records.reasoning_tokens: output tokens the model spent reasoning
(part of output_tokens). stream_records.usage_breakdown: the run's tokens per
part (main agent, specialists, background calls) and model, so an answer can
show where its cost went (utils/token_usage.py). traces / trace_spans get
reasoning_tokens too (0 for traces synced before).

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-01 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('stream_records', sa.Column('reasoning_tokens', sa.Integer(), nullable=True))
    op.add_column('stream_records', sa.Column('usage_breakdown', sa.JSON(), nullable=True))
    for table in ('traces', 'trace_spans'):
        op.add_column(table, sa.Column('reasoning_tokens', sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    for table in ('traces', 'trace_spans'):
        op.drop_column(table, 'reasoning_tokens')
    op.drop_column('stream_records', 'usage_breakdown')
    op.drop_column('stream_records', 'reasoning_tokens')

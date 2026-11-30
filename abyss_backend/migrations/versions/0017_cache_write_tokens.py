"""Prompt-cache token counts: stream_records.cache_write_tokens, and cache reads/writes on traces

stream_records.cache_write_tokens: tokens a run wrote to the provider's prompt cache.

Claude bills cache writes at 1.25x the input price (reads at a fraction), so a
run's cost and what caching saved need both numbers. Null for earlier runs and
for providers that report no writes (OpenAI and Gemini cache automatically).
traces / trace_spans get cache_read_tokens and cache_write_tokens (0 for
traces synced before), so Tracing can show each run's cache-hit rate.

Revision ID: 0017
Revises: 0016
Create Date: 2026-11-30 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('stream_records', sa.Column('cache_write_tokens', sa.Integer(), nullable=True))
    for table in ('traces', 'trace_spans'):
        for column in ('cache_read_tokens', 'cache_write_tokens'):
            op.add_column(table, sa.Column(column, sa.Integer(), nullable=False, server_default='0'))


def downgrade() -> None:
    for table in ('traces', 'trace_spans'):
        for column in ('cache_read_tokens', 'cache_write_tokens'):
            op.drop_column(table, column)
    op.drop_column('stream_records', 'cache_write_tokens')

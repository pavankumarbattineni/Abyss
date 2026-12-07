"""Time to first token on traces and spans: traces.first_token_ms, trace_spans.first_token_ms

Milliseconds from a run's start to its first streamed token, from LangSmith's
first_token_time (null when the run streamed nothing, e.g. a tool call, or for
traces synced before). Tracing shows it beside the latency.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-07 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for table in ('traces', 'trace_spans'):
        op.add_column(table, sa.Column('first_token_ms', sa.Integer(), nullable=True))


def downgrade() -> None:
    for table in ('traces', 'trace_spans'):
        op.drop_column(table, 'first_token_ms')

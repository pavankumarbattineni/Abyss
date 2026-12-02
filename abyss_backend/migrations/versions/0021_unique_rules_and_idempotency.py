"""Rules the database enforces, and retries that don't repeat work

uq_stream_records_thread_active: one active run (pending, running, awaiting
approval) per thread -- two sends at the same moment can't both start one.
uq_agents_user_name: an active main agent's name is unique per user,
ignoring case.
messages.client_id: the id the browser gives a message it sends; unique per
thread, so a resent message returns its first run instead of starting another.
idempotency_keys: what a create request answered, by the browser's
Idempotency-Key, so a retried create returns the same result.

The unique indexes are built CONCURRENTLY (outside a transaction).

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-02 12:10:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UNIQUE_INDEXES = (
    (
        "uq_stream_records_thread_active", "stream_records", "(thread_id)",
        "status IN ('PENDING', 'RUNNING', 'AWAITING_APPROVAL')",
    ),
    ("uq_agents_user_name", "agents", "(user_id, lower(name))", "parent_id IS NULL AND is_active"),
    ("uq_messages_thread_client", "messages", "(thread_id, client_id)", "client_id IS NOT NULL"),
)


def upgrade() -> None:
    op.add_column('messages', sa.Column('client_id', sa.String(64), nullable=True))
    op.create_table(
        'idempotency_keys',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('key', sa.String(100), nullable=False),
        sa.Column('scope', sa.String(100), nullable=False),
        sa.Column('status_code', sa.Integer(), nullable=True),
        sa.Column('response', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('user_id', 'key', name='uq_idempotency_keys_user_key'),
    )
    with op.get_context().autocommit_block():
        for name, table, columns, where in UNIQUE_INDEXES:
            op.execute(f"CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} {columns} WHERE {where}")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, *_ in reversed(UNIQUE_INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")
    op.drop_table('idempotency_keys')
    op.drop_column('messages', 'client_id')

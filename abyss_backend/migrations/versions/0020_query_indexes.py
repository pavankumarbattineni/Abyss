"""Indexes for the queries the app runs most, and for deletes that cascade

messages (thread_id, created_at, id): a chat's messages, a page at a time.
threads (agent_id, user_id, updated_at, id): an agent's thread list, newest
first, a page at a time (id: the order's tie-break, so a page reads straight
off the index).
stream_records (thread_id, created_at): a thread's runs, the active one first.
stream_records user_message_id / assistant_message_id, artifact_versions
stream_id: deleting a message or a run checks these references.
trace_spans (trace_id) for LLM spans only: the Tracing page's per-model stats.

Built CONCURRENTLY (outside a transaction): the tables stay usable while the
indexes build on a live database.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-02 12:00:00
"""
from typing import Sequence, Union

from alembic import op


revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# name, table, columns, partial-index condition
INDEXES = (
    ("ix_messages_thread_created", "messages", "(thread_id, created_at, id)", None),
    ("ix_threads_agent_user_updated", "threads", "(agent_id, user_id, updated_at DESC, id DESC)", None),
    ("ix_stream_records_thread_created", "stream_records", "(thread_id, created_at DESC)", None),
    ("ix_stream_records_user_message_id", "stream_records", "(user_message_id)", None),
    ("ix_stream_records_assistant_message_id", "stream_records", "(assistant_message_id)", None),
    ("ix_artifact_versions_stream_id", "artifact_versions", "(stream_id)", None),
    ("ix_trace_spans_llm", "trace_spans", "(trace_id)", "run_type = 'llm'"),
)


def upgrade() -> None:
    with op.get_context().autocommit_block():
        for name, table, columns, where in INDEXES:
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {table} {columns}"
                + (f" WHERE {where}" if where else "")
            )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        for name, *_ in reversed(INDEXES):
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {name}")

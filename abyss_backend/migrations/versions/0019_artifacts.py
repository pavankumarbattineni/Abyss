"""Artifacts: pages, React components and documents the agent edits in place

artifacts: one per artifact (owner, agent, thread, title, type, current
version). artifact_versions: every saved state, immutable, unique per
(artifact, version). Deleting a thread or agent deletes its artifacts.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-01 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0019'
down_revision: Union[str, Sequence[str], None] = '0018'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'artifacts',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('user_id', sa.String(36), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('agent_id', sa.String(36), sa.ForeignKey('agents.id', ondelete='CASCADE'), nullable=False),
        sa.Column('thread_id', sa.String(36), sa.ForeignKey('threads.id', ondelete='CASCADE'), nullable=False),
        sa.Column('title', sa.String(200), nullable=False),
        sa.Column('type', sa.String(20), nullable=False),
        sa.Column('current_version', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.CheckConstraint("type IN ('html', 'react', 'markdown')", name='ck_artifacts_type'),
    )
    op.create_index('ix_artifacts_thread_id', 'artifacts', ['thread_id'])
    op.create_index('ix_artifacts_user_updated', 'artifacts', ['user_id', 'updated_at'])
    op.create_index('ix_artifacts_agent_updated', 'artifacts', ['agent_id', 'updated_at'])
    op.create_table(
        'artifact_versions',
        sa.Column('id', sa.String(36), primary_key=True),
        sa.Column('artifact_id', sa.String(36), sa.ForeignKey('artifacts.id', ondelete='CASCADE'), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('note', sa.String(300), nullable=True),
        sa.Column('stream_id', sa.String(36), sa.ForeignKey('stream_records.id', ondelete='SET NULL'), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.UniqueConstraint('artifact_id', 'version', name='uq_artifact_versions_artifact_version'),
    )


def downgrade() -> None:
    op.drop_table('artifact_versions')
    op.drop_table('artifacts')

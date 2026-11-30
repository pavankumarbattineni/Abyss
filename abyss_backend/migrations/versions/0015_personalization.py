"""Personalization: how agents address the user, and what they do

users.preferred_name and users.about, both optional, replace the Memory
settings page (a static preview that stored nothing). The main agent's prompt
carries them (abyss_agents/prompts.about_the_user).

Revision ID: 0015
Revises: 0014
Create Date: 2026-11-30 16:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('preferred_name', sa.String(length=50), nullable=True))
    op.add_column('users', sa.Column('about', sa.String(length=400), nullable=True))


def downgrade() -> None:
    op.drop_column('users', 'about')
    op.drop_column('users', 'preferred_name')

"""Reasoning effort replaces the thinking toggle; more models on native reasoning

- users.reasoning_effort ("low" / "medium" / "high", default "medium")
  replaces users.thinking_enabled: thinking is always shown now, and the user
  chooses how hard the model reasons instead (utils/reasoning_effort.py).
  Everyone starts at the default, medium.
- Native reasoning for models that now take the user's effort:
  - GPT-6.2 Astra and Sol: they reason natively but return no summary; on
    native they show no thinking rather than thinking twice (internally, and
    again in a <reasoning> block on the prompt protocol).
  - Gemini 3.1 Pro (preview) and 3.1 Flash-Lite: thinking levels in their
    LangChain profiles; Flash-Lite tested 2026-11-30 (thoughts returned).
  - Gemini 4 (Neon, Carbon, Argon, Hydrogen): profiles since
    langchain-google-genai 4.5; Hydrogen tested 2026-11-30 (thoughts returned).
  - All 13 Claude models (tested 2026-11-30): each accepted adaptive thinking
    with summaries and an effort, and returned thinking when it thought
    (Claude Haiku 4.5 with a thinking budget instead: it has no effort).

New databases get the same from database/seed.py (NATIVE_REASONING_MODELS).

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-30 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NATIVE = {
    "openai": ("gpt-6.2-astra", "gpt-6.2-sol"),
    "google": ("gemini-3.1-pro-preview", "gemini-3.1-flash-lite",
               "gemini-4-neon", "gemini-4-carbon", "gemini-4-argon", "gemini-4-hydrogen"),
    "anthropic": ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5",
                  "claude-fable-5-1", "claude-fable-5", "claude-opus-5", "claude-sonnet-5",
                  "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6",
                  "claude-haiku-4-5-20251001"),
}


def _set_mode(mode: str) -> None:
    for provider, models in NATIVE.items():
        op.execute(sa.text(
            "UPDATE provider_models SET reasoning_mode = :mode, updated_at = now() "
            "WHERE model_name IN :models AND provider_id = (SELECT id FROM providers WHERE name = :provider)"
        ).bindparams(sa.bindparam('models', value=list(models), expanding=True), mode=mode, provider=provider))


def upgrade() -> None:
    op.add_column('users', sa.Column('reasoning_effort', sa.String(length=16), nullable=False, server_default='medium'))
    op.drop_column('users', 'thinking_enabled')
    _set_mode('native')


def downgrade() -> None:
    _set_mode('prompt')
    op.add_column('users', sa.Column('thinking_enabled', sa.Boolean(), nullable=False, server_default=sa.true()))
    op.drop_column('users', 'reasoning_effort')

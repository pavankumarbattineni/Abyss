"""Spreadsheet artifacts: 'spreadsheet' joins the allowed artifacts.type values

An Excel workbook the agent writes, stored as JSON (services/artifact_service.py
check_workbook) and saved as .xlsx in the browser. Only the check constraint
changes; the downgrade refuses while spreadsheet artifacts exist (delete them
first), rather than leave rows the constraint forbids.

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-07 20:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _allow(types: tuple[str, ...]) -> None:
    op.drop_constraint('ck_artifacts_type', 'artifacts', type_='check')
    op.create_check_constraint('ck_artifacts_type', 'artifacts', f"type IN ({', '.join(repr(t) for t in types)})")


def upgrade() -> None:
    _allow(('html', 'react', 'markdown', 'spreadsheet'))


def downgrade() -> None:
    count = op.get_bind().execute(sa.text("SELECT count(*) FROM artifacts WHERE type = 'spreadsheet'")).scalar()
    if count:
        raise RuntimeError(f"{count} spreadsheet artifacts exist: delete them before downgrading.")
    _allow(('html', 'react', 'markdown'))

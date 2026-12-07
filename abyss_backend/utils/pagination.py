"""Cursor ("keyset") pagination for newest-first lists: threads, messages,
usage runs, traces.

A page ends at a row; its cursor names that row's (time, id), and the next
page is the rows strictly older than it -- found through the list's index
however deep the page, and never skipping or repeating a row when new ones
arrive meanwhile (OFFSET does both). The cursor is opaque to the client: it
sends back what it was given.
"""
from __future__ import annotations

import base64
import json
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any, TypeVar

from fastapi import HTTPException, status
from sqlalchemy import and_, or_
from sqlalchemy.orm import InstrumentedAttribute

Row = TypeVar("Row")


def encode_cursor(at: datetime, row_id: str) -> str:
    raw = json.dumps([at.isoformat(), row_id]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        at, row_id = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        return datetime.fromisoformat(at), str(row_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid cursor") from None


def older_than(time_column: InstrumentedAttribute, id_column: InstrumentedAttribute, cursor: str | None) -> list[Any]:
    """The WHERE conditions for the rows after `cursor` in a (time, id) newest-first order."""
    if not cursor:
        return []
    at, row_id = decode_cursor(cursor)
    return [or_(time_column < at, and_(time_column == at, id_column < row_id))]


def from_row_on(time_column: InstrumentedAttribute, id_column: InstrumentedAttribute, at: datetime, row_id: str) -> Any:
    """The WHERE condition for the row (at, row_id) and every row newer than it."""
    return or_(time_column > at, and_(time_column == at, id_column >= row_id))


def newest_first(time_column: InstrumentedAttribute, id_column: InstrumentedAttribute) -> tuple[Any, Any]:
    """The ORDER BY that older_than pages through."""
    return time_column.desc(), id_column.desc()


def split_page(rows: Sequence[Row], limit: int, key: Callable[[Row], tuple[datetime, str]]) -> tuple[list[Row], str | None]:
    """Rows fetched with LIMIT limit + 1: the page, and the cursor of its last
    row when there is more (None at the end)."""
    page = list(rows[:limit])
    more = len(rows) > limit
    return page, (encode_cursor(*key(page[-1])) if more and page else None)

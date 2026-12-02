"""utils/pagination.py: opaque cursors over (time, id), newest first."""
from datetime import datetime

import pytest
from fastapi import HTTPException

from utils.pagination import decode_cursor, encode_cursor, split_page


def test_a_cursor_round_trips_and_is_opaque():
    at = datetime(2026, 12, 2, 10, 30, 15, 123456)
    cursor = encode_cursor(at, "abc-123")
    assert "abc" not in cursor and "2026" not in cursor  # not readable as-is
    assert decode_cursor(cursor) == (at, "abc-123")


@pytest.mark.parametrize("bad", ["", "not-base64!", "e30", encode_cursor(datetime(2026, 1, 1), "x")[:-3] + "zzz"])
def test_a_bad_cursor_is_a_422(bad):
    with pytest.raises(HTTPException) as caught:
        decode_cursor(bad)
    assert caught.value.status_code == 422


def test_split_page_returns_the_page_and_a_cursor_only_when_there_is_more():
    rows = [(datetime(2026, 1, d), f"id{d}") for d in (5, 4, 3)]  # fetched with LIMIT 2 + 1
    page, cursor = split_page(rows, 2, lambda r: r)
    assert page == rows[:2] and decode_cursor(cursor) == rows[1]
    page, cursor = split_page(rows[:2], 2, lambda r: r)
    assert page == rows[:2] and cursor is None
    assert split_page([], 2, lambda r: r) == ([], None)

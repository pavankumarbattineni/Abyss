from typing import Generic, Optional, TypeVar

from pydantic import BaseModel

Item = TypeVar("Item")


class CursorPage(BaseModel, Generic[Item]):
    """One page of a cursor-paginated list (utils/pagination.py). Pass
    next_cursor back as `cursor` (or `before`, for messages) for the next
    page; null means this was the last one."""

    items: list[Item]
    next_cursor: Optional[str] = None

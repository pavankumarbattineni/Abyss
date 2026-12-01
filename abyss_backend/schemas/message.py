from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class MessageCreate(BaseModel):
    message: str = Field(min_length=1)


class UsagePart(BaseModel):
    """Tokens and cost of one part of an answer's work."""
    input_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: Optional[float] = None


class MessageUsage(UsagePart):
    """What producing an answer used, in all, and per part: "main" (the
    agent), "specialists", "background" (title, summary, visual repair)."""
    parts: dict[str, UsagePart] = {}


class MessageResponse(BaseModel):
    id: str
    thread_id: str
    role: str
    content: str
    is_partial: bool = False
    reasoning: Optional[dict[str, Any]] = None
    # Assistant messages: what producing the answer used (None for older runs
    # without token counts).
    usage: Optional[MessageUsage] = None
    created_at: datetime

    model_config = {"from_attributes": True}

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, Field

from schemas.stream import StreamStartResponse


class ThreadCreate(BaseModel):
    agent_id: str = Field(min_length=1)
    # Optional first message: the thread, the message and its run are saved
    # together, so a failed send never leaves an empty thread behind.
    message: Optional[str] = Field(default=None, min_length=1)
    client_id: Optional[str] = Field(default=None, min_length=1, max_length=64)


class ThreadResponse(BaseModel):
    id: str
    user_id: str
    agent_id: str
    title: Optional[str] = None
    created_at: datetime
    # Last use (a new message) -- thread lists are ordered by it.
    updated_at: datetime

    model_config = {"from_attributes": True}


class ThreadCreateResponse(BaseModel):
    thread_id: str
    # The first message's run, when one was sent with the thread.
    stream: Optional[StreamStartResponse] = None


class ThreadUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)

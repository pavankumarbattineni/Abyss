"""Idempotency-Key for create requests: a retry (a network error, a double
click) gets the first request's answer instead of creating a second one.

The browser sends a new key with each create and the same key when it retries
that request. The first request claims the key (a row, committed before the
work starts), does the work, then saves its answer on the row. A request with
the same key then gets that saved answer; while the first is still working,
it gets a 409. If the work fails, the claim is released so a retry can run.
Keys are per user and kept for KEY_TTL (expired ones are cleared on the next
claim). Never used for answers that hold a secret (e.g. a new API key).
"""
from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TypeVar

from fastapi import Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import IdempotencyKey, utcnow
from utils.errors import ConflictError

KEY_TTL = timedelta(hours=24)
Model = TypeVar("Model", bound=BaseModel)


def idempotency_key(
    key: str | None = Header(default=None, alias="Idempotency-Key", min_length=8, max_length=100),
) -> str | None:
    """The request's Idempotency-Key header, if it sent one (a route dependency)."""
    return key


async def run_once(
    session: AsyncSession,
    user_id: str,
    key: str | None,
    scope: str,
    work: Callable[[], Awaitable[Model]],
    status_code: int,
) -> Model | JSONResponse:
    """Do `work` once per (user, key): a repeat gets the first answer back.

    scope names the request (e.g. "agents.create"): a key reused for a
    different request is refused rather than answered with the wrong thing.
    Without a key, `work` simply runs.
    """
    if not key:
        return await work()
    claimed = await _claim(session, user_id, key, scope)
    if claimed is not None:
        return claimed
    try:
        result = await work()
    except BaseException:
        await session.rollback()
        await session.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id, IdempotencyKey.key == key))
        await session.commit()
        raise
    await session.execute(
        update(IdempotencyKey)
        .where(IdempotencyKey.user_id == user_id, IdempotencyKey.key == key)
        .values(status_code=status_code, response=result.model_dump_json())
    )
    await session.commit()
    return result


async def _claim(session: AsyncSession, user_id: str, key: str, scope: str) -> JSONResponse | None:
    """Claim the key (None), or the earlier answer when it was used before."""
    await session.execute(
        delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id, IdempotencyKey.created_at < utcnow() - KEY_TTL)
    )
    session.add(IdempotencyKey(user_id=user_id, key=key, scope=scope))
    try:
        await session.commit()
        return None
    except IntegrityError:
        await session.rollback()
    earlier = (await session.execute(
        select(IdempotencyKey).where(IdempotencyKey.user_id == user_id, IdempotencyKey.key == key)
    )).scalar_one_or_none()
    if earlier is not None and earlier.scope != scope:
        raise ValueError("This Idempotency-Key was already used for a different request.")
    if earlier is None or earlier.response is None:  # still working, or just released by a failure
        raise ConflictError("This request is already being processed. Try again in a moment.")
    return JSONResponse(status_code=earlier.status_code, content=json.loads(earlier.response))

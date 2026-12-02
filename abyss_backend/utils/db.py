"""Small helpers for database writes."""
from __future__ import annotations

from sqlalchemy.exc import IntegrityError


def unique_violation(exc: IntegrityError) -> str | None:
    """The unique constraint or index a write broke (its name), or None for
    any other integrity error -- so a caller can turn a race the database
    caught (two requests at once) into the right answer for the user."""
    # SQLAlchemy wraps the driver's error; asyncpg's UniqueViolationError names the constraint.
    cause = getattr(exc.orig, "__cause__", None) or exc.orig
    if type(cause).__name__ != "UniqueViolationError":
        return None
    return getattr(cause, "constraint_name", None)

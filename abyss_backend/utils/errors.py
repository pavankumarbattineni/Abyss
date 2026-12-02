"""Errors the API maps to a specific HTTP status (middleware/error_handler.py).

A plain ValueError is a bad request (422). NotFoundError -- something that
doesn't exist or isn't the caller's -- is a 404, so a client can tell "this
was deleted" from "this request was wrong" without reading the message.
ConflictError -- a name already taken -- is a 409, so the client can show it
under that name's field. Both are still ValueErrors, so code that catches
ValueError keeps working.
"""


class NotFoundError(ValueError):
    """The requested resource doesn't exist (or isn't the caller's): HTTP 404."""


class ConflictError(ValueError):
    """A name (or other unique value) already taken: HTTP 409."""

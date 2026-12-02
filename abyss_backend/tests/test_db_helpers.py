"""utils/db.py: which unique rule a write broke, so a race maps to the right answer."""
from sqlalchemy.exc import IntegrityError

from utils.db import unique_violation


class UniqueViolationError(Exception):
    """Stands in for asyncpg's error (same class name, as the helper checks)."""

    def __init__(self, constraint_name):
        super().__init__("duplicate key")
        self.constraint_name = constraint_name


class NotNullViolationError(Exception):
    constraint_name = None


def _wrapped(cause):
    """As SQLAlchemy's asyncpg dialect raises it: the driver error is the DBAPI error's cause."""
    dbapi_error = Exception("IntegrityError")
    dbapi_error.__cause__ = cause
    return IntegrityError("INSERT ...", {}, dbapi_error)


def test_names_the_unique_rule_that_was_broken():
    assert unique_violation(_wrapped(UniqueViolationError("uq_agents_user_name"))) == "uq_agents_user_name"


def test_other_integrity_errors_are_not_unique_violations():
    assert unique_violation(_wrapped(NotNullViolationError())) is None

"""The chat's /clear: DELETE /threads/{id}?clear=true keeps the thread, soft-
deletes its conversation, leaves a /clear marker and hard-deletes checkpoints."""
import asyncio

from sqlalchemy.sql.dml import Update

from constants import CLEAR_COMMAND, MESSAGE_ROLE_COMMAND
from database.models import Message, StreamRecord, Thread
from services import thread_service as thread_service_module
from services.thread_service import ThreadService
from tests._fakes import FakeResult


class RecordingSession:
    """Answers every select with the thread; records updates, adds and commits."""

    def __init__(self, thread):
        self.thread = thread
        self.statements = []
        self.added = []
        self.commits = 0

    async def execute(self, statement):
        self.statements.append(statement)
        return FakeResult(self.thread)

    def add(self, obj):
        self.added.append(obj)

    async def commit(self):
        self.commits += 1


def _run(clear, monkeypatch):
    thread = Thread(id="t1", user_id="u1", agent_id="a1", title="Trip plan", is_active=True)
    session = RecordingSession(thread)
    cleared = []

    async def fake_delete_checkpoints(thread_id):
        cleared.append(thread_id)

    monkeypatch.setattr(thread_service_module, "delete_thread_checkpoints", fake_delete_checkpoints)
    title = asyncio.run(ThreadService().delete(session, "t1", "u1", clear=clear))
    return thread, session, cleared, title


def test_clear_keeps_thread_and_soft_deletes_its_conversation(monkeypatch):
    thread, session, cleared, title = _run(True, monkeypatch)

    assert thread.is_active is True
    assert title == "Trip plan"
    updates = [s for s in session.statements if isinstance(s, Update)]
    assert {u.table.name for u in updates} == {Message.__tablename__, StreamRecord.__tablename__}
    for u in updates:
        assert "is_active" in str(u)
    [marker] = session.added
    assert (marker.thread_id, marker.role, marker.content) == ("t1", MESSAGE_ROLE_COMMAND, CLEAR_COMMAND)
    assert session.commits == 1
    assert cleared == ["t1"]


def test_delete_still_deletes_the_thread_only(monkeypatch):
    thread, session, cleared, _ = _run(False, monkeypatch)

    assert thread.is_active is False
    assert not [s for s in session.statements if isinstance(s, Update)]
    assert session.added == []
    assert cleared == ["t1"]

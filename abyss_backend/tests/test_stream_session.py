"""The live-answer endpoint gives its database connection back before streaming
(routers/streams.py): it isn't held, idle in a transaction, for the whole answer."""
from types import SimpleNamespace

from fastapi.responses import StreamingResponse

import routers.streams as streams
from constants import STREAM_STATUS_RUNNING


async def test_the_session_is_closed_before_the_answer_streams(monkeypatch):
    class Session:
        closed = False

        async def close(self):
            self.closed = True

    async def record(session, stream_id, user_id):
        return SimpleNamespace(status=STREAM_STATUS_RUNNING)

    monkeypatch.setattr(streams, "get_verified_stream_record", record)
    session = Session()
    response = await streams.get_stream("s1", last_event_id=None, user_id="u1", session=session)
    assert isinstance(response, StreamingResponse) and session.closed

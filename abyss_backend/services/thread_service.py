from sqlalchemy import func, select, update

from utils.pagination import newest_first, older_than, split_page
from sqlalchemy.ext.asyncio import AsyncSession

from constants import CLEAR_COMMAND, MESSAGE_ROLE_COMMAND
from database.checkpointer import delete_thread_checkpoints
from database.models import Agent, Message, StreamRecord, Thread
from schemas.thread import ThreadCreate
from utils.errors import NotFoundError


async def count_active_threads(session: AsyncSession, user_id: str) -> int:
    """The user's threads that are still listed: not deleted, and their agent not
    deleted (deleting an agent keeps its threads for history). Profile and Usage
    both show this number, so they always agree."""
    return (
        await session.execute(
            select(func.count(Thread.id))
            .join(Agent, Agent.id == Thread.agent_id)
            .where(Thread.user_id == user_id, Thread.is_active == True, Agent.is_active == True)
        )
    ).scalar_one()


class ThreadService:

    async def create(self, session: AsyncSession, user_id: str, data: ThreadCreate) -> Thread:
        """Create a new thread, validating that the target agent belongs to the user.

        Title is intentionally omitted — the first question's run generates it
        alongside the answer (chat_service._title_thread); until then the chat lists
        the thread as a new one.

        Args:
            session: Active async database session.
            user_id: The authenticated user's ID.
            data: Thread creation payload containing agent_id.

        Returns:
            The newly created Thread ORM instance.

        Raises:
            ValueError: If the agent does not exist or does not belong to the user.
        """
        agent_result = await session.execute(
            select(Agent).where(
                Agent.id == data.agent_id,
                Agent.user_id == user_id,
                Agent.is_active == True,
                Agent.parent_id == None,
            )
        )
        if not agent_result.scalar_one_or_none():
            raise ValueError("Agent not found or is a sub-agent")

        thread = Thread(
            user_id=user_id,
            agent_id=data.agent_id,
        )
        session.add(thread)
        # With a first message, the caller saves the thread together with it.
        if data.message:
            await session.flush()
            return thread
        await session.commit()
        await session.refresh(thread)
        return thread

    async def get_by_agent(
        self, session: AsyncSession, agent_id: str, user_id: str, cursor: str | None = None, limit: int = 30,
    ) -> tuple[list[Thread], str | None]:
        """One page of an agent's active threads, most recently used first (a new
        message updates updated_at), scoped to the requesting user.

        Args:
            session: Active async database session.
            agent_id: The agent's string ID.
            user_id: The authenticated user's ID.
            cursor: The previous page's next_cursor (None: the first page).
            limit: Threads per page.

        Returns:
            (threads, the next page's cursor or None at the end).
        """
        result = await session.execute(
            select(Thread).where(
                Thread.agent_id == agent_id,
                Thread.user_id == user_id,
                Thread.is_active == True,
                *older_than(Thread.updated_at, Thread.id, cursor),
            )
            .order_by(*newest_first(Thread.updated_at, Thread.id))
            .limit(limit + 1)
        )
        return split_page(result.scalars().all(), limit, lambda t: (t.updated_at, t.id))

    async def get_by_id(
        self, session: AsyncSession, thread_id: str, user_id: str
    ) -> Thread:
        """Fetch a single thread by ID, scoped to the requesting user.

        Args:
            session: Active async database session.
            thread_id: The thread's string ID.
            user_id: The authenticated user's ID.

        Returns:
            The Thread ORM instance.

        Raises:
            ValueError: If the thread does not exist or does not belong to the user.
        """
        result = await session.execute(
            select(Thread).where(
                Thread.id == thread_id,
                Thread.user_id == user_id,
                Thread.is_active == True,
            )
        )
        thread = result.scalar_one_or_none()
        if not thread:
            raise NotFoundError("Thread not found")
        return thread

    async def update_title(
        self, session: AsyncSession, thread_id: str, user_id: str, title: str
    ) -> Thread:
        """Update the title of an existing thread.

        Args:
            session: Active async database session.
            thread_id: The thread's string ID.
            user_id: The authenticated user's ID.
            title: New title string (already validated by the schema).

        Returns:
            The updated Thread ORM instance.

        Raises:
            ValueError: If the thread does not exist or does not belong to the user.
        """
        thread = await self.get_by_id(session, thread_id, user_id)
        thread.title = title
        await session.commit()
        await session.refresh(thread)
        return thread

    async def delete(
        self, session: AsyncSession, thread_id: str, user_id: str, clear: bool = False,
    ) -> str:
        """Soft-delete a thread, or with `clear` only its conversation, and
        hard-delete its LangGraph checkpoint state either way.

        Delete sets is_active=False on the thread (consistent with the rest of
        the soft-delete pattern). Clear (the chat's /clear command) keeps the
        thread and its title, soft-deletes its messages and runs, and adds a
        CLEAR_COMMAND marker message so the emptied thread shows it was
        cleared. Artifacts written in the thread stay. Usage still counts the
        cleared runs: it doesn't filter on is_active.

        Args:
            session: Active async database session.
            thread_id: The thread's string ID.
            user_id: The authenticated user's ID.
            clear: Clear the conversation instead of deleting the thread.

        Returns:
            The thread's title.

        Raises:
            NotFoundError: If the thread does not exist or does not belong to the user.
        """
        thread = await self.get_by_id(session, thread_id, user_id)

        thread_name = thread.title

        if clear:
            for model in (Message, StreamRecord):
                await session.execute(
                    update(model)
                    .where(model.thread_id == thread_id, model.is_active == True)
                    .values(is_active=False)
                )
            session.add(Message(thread_id=thread_id, role=MESSAGE_ROLE_COMMAND, content=CLEAR_COMMAND))
        else:
            thread.is_active = False
        await session.commit()

        await delete_thread_checkpoints(thread_id)

        return thread_name

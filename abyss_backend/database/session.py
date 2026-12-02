from urllib.parse import quote_plus
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from config import config

_db = config["DB"]

USERNAME = _db["username"]
PASSWORD = _db["password"]
IP_ADDRESS = _db["ip_address"]
PORT = _db["port"]
DATABASE = _db["database"]
# Connections per server process: 10 kept open, up to 10 more at a peak. A
# request holds one only while it reads or writes (a stream gives its back
# before streaming), and the LangGraph checkpointer has its own pool
# (CHECKPOINTER_POOL_SIZE) -- so 10 + 10 covers a busy instance, and several
# instances stay far below the database's connection limit.
POOL_SIZE = _db.get("pool_size", 10)
MAX_OVERFLOW = _db.get("max_overflow", 10)
POOL_TIMEOUT = _db.get("pool_timeout", 30)
POOL_RECYCLE = _db.get("pool_recycle", 1800)

# Hosted Postgres (Neon) requires TLS: set "ssl": true in ABYSS_CONFIG.DB.
SSL = bool(_db.get("ssl", False))

# The password is URL-encoded so characters like @ : / # can't break the URL.
DATABASE_URL = (
    f"postgresql+asyncpg://{quote_plus(USERNAME)}:{quote_plus(PASSWORD)}"
    f"@{IP_ADDRESS}:{PORT}/{DATABASE}"
)


class Base(DeclarativeBase):
    pass


engine = create_async_engine(
    DATABASE_URL,
    connect_args={"ssl": "require"} if SSL else {},
    pool_size=POOL_SIZE,
    max_overflow=MAX_OVERFLOW,
    pool_timeout=POOL_TIMEOUT,
    pool_recycle=POOL_RECYCLE,
    pool_pre_ping=True,
)

async_session_maker = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
    autoflush=False,
)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session

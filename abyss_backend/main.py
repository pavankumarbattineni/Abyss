import logging
import os
from contextlib import asynccontextmanager
from datetime import timedelta

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import text, update

from constants import (
    API_V1_PREFIX,
    STREAM_ORPHAN_GRACE_SECONDS,
    STREAM_STATUS_FAILED,
    STREAM_STATUS_PENDING,
    STREAM_STATUS_RUNNING,
)
from database.checkpointer import init_checkpointer, close_checkpointer
from database.migrations import run_migrations
from utils.http_client import close_http_client
from utils.redis_client import check_redis, close_redis
from database.models import StreamRecord, utcnow
from database.seed import seed_catalog
from database.session import async_session_maker
from middleware.middleware import setup_middleware
from routers.api_keys import router as api_keys_router
from routers.auth import router as auth_router
from routers.agents import router as agents_router
from routers.llm_credentials import router as llm_credentials_router
from routers.streams import router as streams_router
from routers.threads import router as threads_router
from routers.traces import router as traces_router
from routers.image_proxy import router as image_proxy_router
from routers.mcp import router as mcp_router
from routers.usage import router as usage_router
from routers.profile import router as profile_router
from routers.skills import router as skills_router
from routers.artifacts import router as artifacts_router
from utils.mcp_client import build_agent_tool_registry

logger = logging.getLogger(__name__)


async def _mark_orphaned_streams() -> None:
    """On startup, mark any PENDING/RUNNING streams as FAILED.

    These are streams whose background tasks were killed when the server last
    stopped. Clients that reconnect will receive a FAILED status and can retry.
    A 30-second grace window avoids racing with tasks that just started.
    """
    cutoff = utcnow() - timedelta(seconds=STREAM_ORPHAN_GRACE_SECONDS)
    async with async_session_maker() as session:
        result = await session.execute(
            update(StreamRecord)
            .where(
                StreamRecord.status.in_([STREAM_STATUS_PENDING, STREAM_STATUS_RUNNING]),
                StreamRecord.created_at < cutoff,
            )
            .values(
                status=STREAM_STATUS_FAILED,
                error_message="Server restarted during generation",
                updated_at=utcnow(),
            )
        )
        await session.commit()
        if result.rowcount:
            logger.warning(
                "Marked %d orphaned stream(s) as FAILED on startup", result.rowcount
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema via Alembic (migrations/), then the LLM model catalog.
    await run_migrations()
    async with async_session_maker() as db:
        await seed_catalog(db)
    await init_checkpointer()
    await _mark_orphaned_streams()
    async with async_session_maker() as db:
        await build_agent_tool_registry(db)
    await check_redis()
    yield
    await close_checkpointer()
    await close_http_client()
    await close_redis()


app = FastAPI(
    title="Abyss-AI",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url=None,
    openapi_url="/openapi.json"
)

# Configure middleware
setup_middleware(app)

prefix = API_V1_PREFIX
app.include_router(auth_router, prefix=prefix)
app.include_router(api_keys_router, prefix=prefix)
app.include_router(agents_router, prefix=prefix)
app.include_router(llm_credentials_router, prefix=prefix)
app.include_router(threads_router, prefix=prefix)
app.include_router(streams_router, prefix=prefix)
app.include_router(mcp_router, prefix=prefix)
app.include_router(usage_router, prefix=prefix)
app.include_router(profile_router, prefix=prefix)
app.include_router(traces_router, prefix=prefix)
app.include_router(image_proxy_router, prefix=prefix)
app.include_router(skills_router, prefix=prefix)
app.include_router(artifacts_router, prefix=prefix)


@app.get("/health", include_in_schema=False)
async def health():
    """Liveness + database check, and the running commit (Render sets
    RENDER_GIT_COMMIT), which the deploy workflow waits for."""
    version = os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("IMAGE_TAG", "unknown")
    try:
        async with async_session_maker() as db:
            await db.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check: database unreachable")
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unreachable", "version": version})
    return {"status": "ok", "database": "ok", "version": version}


@app.get("/redoc", include_in_schema=False)
async def redoc_html():
    return HTMLResponse(content="""
<!DOCTYPE html>
<html>
<head>
    <title>Abyss-AI - ReDoc</title>
    <meta charset="utf-8"/>
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <link href="https://fonts.googleapis.com/css?family=Montserrat:300,400,700|Roboto:300,400,700" rel="stylesheet">
    <link rel="shortcut icon" href="https://fastapi.tiangolo.com/img/favicon.png">
    <style>
        body { margin: 0; padding: 0; }
    </style>
</head>
<body>
    <redoc spec-url="/openapi.json"></redoc>
    <script src="https://cdn.jsdelivr.net/npm/redoc@2.0.0/bundles/redoc.standalone.js"></script>
</body>
</html>
    """)

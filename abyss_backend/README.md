# Abyss backend

FastAPI API and the LangGraph agents behind [Abyss](../README.md). Python 3.13, SQLAlchemy
(async), Alembic, LangChain `create_agent`, MCP tools, PostgreSQL.

## Run

```bash
cp .env.example .env                     # ABYSS_CONFIG, ABYSS_FIREBASE_ADMIN_CONFIG, ABYSS_ALLOWED_ORIGINS
uv sync
uv run python scripts/dev.py --reload    # http://127.0.0.1:8100, docs at /docs
```

`scripts/dev.py` starts uvicorn on a selector event loop, which the async psycopg driver needs on
Windows. In Docker the image runs plain `uvicorn main:app` (see [`Dockerfile`](Dockerfile)).

On every start the API migrates the database (`alembic upgrade head`), seeds any missing models
of the LLM catalog ([`database/seed.py`](database/seed.py)), sets up LangGraph's checkpoint
tables, marks streams orphaned by a restart as failed, and loads MCP tools into memory.
`uv run python scripts/migrate.py` does the first two on their own (CI and the deploy workflow use it).

## Layout

| Path | What |
|---|---|
| `main.py` | App, startup sequence, `/health` (checks the DB, reports the running commit) |
| `routers/` | HTTP endpoints under `/api/v1`: auth, profile, agents, skills, threads, streams, mcp (Connectors), llm-credentials (Provider Keys), api-keys, usage, traces, images (image proxy) |
| `services/` | Business logic; `chat_service.py` runs a turn, `stream_projector.py` turns graph events into SSE |
| `abyss_agents/` | Agent graph: `factory.py` (parent + sub-agents as tools), `prompts.py`, middleware (approval, retries, visual repair), skills, image search (`images.py`, `image_sources/`) |
| `database/` | Models, async session, Alembic runner, catalog seed, LangGraph checkpointer |
| `migrations/` | Alembic revisions `0001` (baseline) to `0012` |
| `utils/` | Auth (JWT, API keys), Firebase, encryption, MCP client, pricing, title generation |
| `scripts/` | `dev.py`, `migrate.py`, `update_model_prices.py` |
| `tests/` | pytest, no external services needed |

## How a chat turn works

1. `POST /threads/{id}/messages` stores the message, creates a stream record and starts the
   run as a background task; it returns `{message_id, stream_id}` immediately (202).
2. The parent agent answers directly or calls its specialists, which are exposed to it as
   tools and run in parallel. Tools set to "Needs approval" interrupt the run
   (`tool_approval_required`) until `POST /streams/{id}/tool-approvals` resumes it.
3. `GET /streams/{id}` follows the run over Server-Sent Events, resumable with
   `Last-Event-ID`. Events: `token`, `reasoning_start` / `reasoning_token` / `reasoning_end`,
   `agent_start` / `agent_end`, `dispatch_decision`, `tool_start` / `tool_end`,
   `synthesis_start`, `answer_rewind` / `answer_replace` (a retried or repaired answer),
   `thread_title`, `tool_approval_required`, then `done` or `error`. The run continues without
   a listener: a page opening the thread later finds it with `GET /threads/{id}/active-stream`.
4. When the run ends, the answer, its reasoning trace, token counts and cost are saved.

Each user picks one model, in the chat box, for all of their agents (`users.llm_model_id`).
"Default" (the catalog row flagged `is_platform_default`, Gemini 3.5 Flash-Lite) and
"Default - 1" / "Default - 2" (`platform_slot`) run on the platform's key for that provider
from `ABYSS_CONFIG.LLM.api_keys` (`utils/platform_llm.py`); thread titles use the default
model. Any other model runs on the user's own key.

Google refuses Gemini to servers it places in an unsupported location (by IP: "User location
is not supported"). `ABYSS_CONFIG.LLM.gemini_gateway` sends every Gemini call (platform and
user keys, and the check of a user's key) through a gateway instead, such as Cloudflare AI
Gateway: `{"base_url": "https://gateway.ai.cloudflare.com/v1/<account-id>/<gateway>/google-ai-studio",
"token": "<gateway token>"}`. The token is the gateway's own (Authenticated Gateway; leave it
out for an open gateway). Without the setting, calls go to Google directly.

Reasoning is the provider's own (native) output, shown in the chat for models whose catalog
row says `reasoning_mode = 'native'` (every current model). Its depth follows the user's
effort (`utils/reasoning_effort.py`); a model marked `'none'` runs plain, with no thinking shown.

## Redis

Optional (`ABYSS_CONFIG.REDIS`, see `.env.example`): without it every server keeps its own state
in memory, which is exact while one server runs. With it, any number of servers share:

- **Live answers** (`utils/stream_relay.py`): the server running a generation serves its own
  listeners from memory and copies the chunks to a Redis stream in batches (one command per
  ~250 ms of output), so a listener on another server, or after a restart, follows or replays
  the same chunks. While a run is alive its server holds a lease (renewed every 10 s), which
  tells a run on another server from one lost in a restart. A stop request on any server is
  published to all; the one running the answer stops it.
- **Rate limits** (`utils/rate_limit.py`): chat, sign-in and API-key limits counted once for all
  servers (one atomic script per request). The image proxy is counted per process.
- **MCP tools** (`utils/mcp_client.py`): loaded when an agent runs, one list per connection shared
  by every agent on it: this process (5 min), then Redis (24 h), then the server's `tools/list`.
  Assignments and permissions are read from the database per run; nothing loads at startup.
- **Caches** (`utils/cache.py`): the model catalog and image searches, in this process and Redis.

Every key starts with the prefix (default `abyss`) and expires. Every command sent is counted per
day across servers (`utils/redis_usage.py`): `uv run python scripts/redis_usage.py` prints the
totals, and `daily_command_budget` logs a warning at 80% and 100% of it. If Redis fails, each
feature falls back to memory and a circuit breaker skips Redis for 30 s after 3 failures.

## Authentication

Firebase signs the user in; `POST /auth/firebase` exchanges the Firebase ID token for Abyss's own
access and refresh JWTs. Every request then needs `Authorization: Bearer <token>` (or an
`X-Api-Key` personal API key where allowed), and the account must still exist and be active.
Streams accept headers only, never a token in the URL. CORS allows only `ABYSS_ALLOWED_ORIGINS`.

## Database changes

```bash
# after editing database/models.py
uv run alembic revision --autogenerate -m "describe the change"
uv run alembic upgrade head
```

Review the generated file before committing; CI runs `alembic check` and fails if the models and
migrations disagree. Keep migrations additive (expand, then contract in a later release): the
deploy workflow migrates production before the new code goes live.

## Costs

Run costs come from [`utils/model_prices.json`](utils/model_prices.json) (per-token input, output
and cache-read prices). Refresh it from LiteLLM's public price list with
`uv run python scripts/update_model_prices.py`, then review and commit the diff. A model that isn't
listed gets cost `NULL`, never `0`.

## Checks

```bash
uv run ruff check .
uv run pytest -q
```

<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/abyss-logo-dark.svg">
  <img src="docs/assets/abyss-logo-light.svg" alt="Abyss" width="300">
</picture>

**Build AI agents, connect real tools, and keep humans in control.**

A no-code platform for AI agents: describe what an agent does, connect its tools through MCP,
give it specialists that work in parallel, and approve anything sensitive before it runs.

[![CI](https://github.com/pavankumarbattineni/Abyss/actions/workflows/ci.yml/badge.svg?branch=development)](https://github.com/pavankumarbattineni/Abyss/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-1C3C3C?logo=langchain&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1?logo=postgresql&logoColor=white)

**Live:** https://abyss-fleet.vercel.app · Sibling app: [Trench](https://trenchai.vercel.app) (chat with your documents)

</div>

---

## Features

- **Agents without code**: a name and instructions; design and edit them on the Agent Studio canvas.
- **Connectors**: connect any MCP server and give its tools to your agents; credentials are encrypted at rest (Fernet).
- **Specialists**: a main agent delegates to up to five sub-agents that run in parallel, then writes the answer.
- **Skills**: a library of reusable instructions; an agent loads a skill only when the task fits.
- **Human approval**: tools set to "Needs approval" pause the run until you allow or deny them.
- **Visible reasoning**: a timeline of each turn's thinking, delegations and tool calls, streamed live.
- **Rich answers**: Markdown, maths, natively drawn diagrams and charts, Mermaid, real images found on the web, spreadsheets (previewed in the chat, downloadable as one Excel workbook with tabs, or CSV), interactive tables, copy buttons.
- **Models**: three platform models on its own key (Default is Gemini 3.5 Flash-Lite, plus Default - 1 and Default - 2), picked in the chat box for all your agents; bring your own OpenAI, Anthropic or Gemini key for other models, with a Low / Medium / High reasoning effort.
- **Personalization**: tell Abyss your name and what you do; every agent addresses you by it and pitches its answers to you, and the chat greets you.
- **Usage & cost**: tokens and cost per run, filterable and downloadable as CSV.
- **Tracing**: every agent run copied from LangSmith (14 days): span tree on a timeline, LLM transcripts, tool calls, latency, tokens, cost and errors; each user sees only their own runs.
- **API access**: personal API keys for calling agents from your own code.

## Architecture

```mermaid
flowchart LR
    U([Browser]) --> FE["Next.js frontend<br/>(Vercel)"]
    U -->|"REST + SSE"| BE["FastAPI + LangGraph<br/>(Render, Docker)"]
    U -->|sign-in| FB[(Firebase Auth)]
    BE --> PG[("PostgreSQL<br/>(Neon)")]
    BE --> LLM["Gemini (default) · OpenAI · Anthropic"]
    BE --> MCP["Your MCP servers"]
```

| Folder | What it is |
|---|---|
| [`abyss_backend/`](abyss_backend/) | FastAPI API and the LangGraph agents (Python 3.13, SQLAlchemy, Alembic) |
| [`abyss_frontend/`](abyss_frontend/) | Next.js 16 web app (React 19, TypeScript, Tailwind 4, TanStack Query) |

Firebase verifies who you are; the backend then issues its own short-lived JWTs for every API
call. Each chat turn runs as a background task; the browser follows it over Server-Sent Events and
can reconnect mid-answer. LangGraph checkpoints live in the same Postgres database.

## Run locally

**Prerequisites:** Python 3.13 with [uv](https://docs.astral.sh/uv/), Node.js 24, PostgreSQL, and a
Firebase project with Email/Password and Google sign-in enabled.

```bash
# Backend -> http://127.0.0.1:8100 (migrates the database and seeds the model catalog on start)
cd abyss_backend
cp .env.example .env          # fill in ABYSS_CONFIG, ABYSS_FIREBASE_ADMIN_CONFIG
uv sync
uv run python scripts/dev.py --reload

# Frontend -> http://localhost:3100
cd abyss_frontend
cp .env.example .env.local    # NEXT_PUBLIC_API_URL=http://localhost:8100 + Firebase web config
npm ci
npm run dev -- -p 3100
```

**Or everything in Docker** (Postgres on 5434, Redis on 6380, backend 8100, frontend 3100):

```bash
# abyss_backend/.env.compose: POSTGRES_USER/PASSWORD/DB + ABYSS_CONFIG with DB host "postgres"
# (and REDIS.url "redis://redis:6379")
docker compose --env-file abyss_frontend/.env.local up --build
```

## Configuration

| Variable | Where | What |
|---|---|---|
| `ABYSS_CONFIG` | backend | JSON: `DB` (add `"ssl": true` for Neon), `LLM` (platform default provider + model and the platform's API keys, e.g. Gemini), `JWT`, `MCP.encryption_key`, `LANGSMITH`. See [`.env.example`](abyss_backend/.env.example) |
| `ABYSS_FIREBASE_ADMIN_CONFIG` | backend | Firebase service-account JSON |
| `ABYSS_ALLOWED_ORIGINS` | backend | Frontend URL(s), comma-separated (CORS; `*` is refused) |
| `NEXT_PUBLIC_API_URL` | frontend | Backend URL, no trailing slash |
| `NEXT_PUBLIC_FIREBASE_*` | frontend | Firebase web config (public by design) |

## Deployment

| Piece | Service | Notes |
|---|---|---|
| Database | Neon | `production` and `staging` branches; direct (non-pooler) host |
| Backend | Render (Docker, free) | Root `abyss_backend`, health check `/health`, auto-deploy off |
| Frontend | Vercel | Root `abyss_frontend`, production branch `development` |

**CI** ([`ci.yml`](.github/workflows/ci.yml)), on every push and pull request: ruff, migrations
from an empty database (run twice), `alembic check`, pytest on a real Postgres; eslint, type check
and build; both Docker images built and scanned with Trivy.

**CD** ([`deploy.yml`](.github/workflows/deploy.yml)), after CI passes on `development`: migrate
Neon staging → wait for approval → migrate Neon production → deploy that exact commit to Render →
wait until `/health` reports it → deploy Vercel. Run it manually with a commit SHA to roll back.
It needs GitHub environments `staging` (`ABYSS_CONFIG`) and `production` (`ABYSS_CONFIG`,
`RENDER_DEPLOY_HOOK_URL`, `VERCEL_DEPLOY_HOOK_URL`, required reviewer), plus repository
variables `BACKEND_URL` and `FRONTEND_URL`.

## Development

```bash
cd abyss_backend && uv run ruff check . && uv run pytest -q   # backend lint + tests
cd abyss_frontend && npm run lint && npm run build            # frontend lint + build
uv run alembic revision --autogenerate -m "..."               # after changing database/models.py
```

Branches: `main` and `development` are permanent; work happens on `Abyss-<N>-<Title>` branches
from `development`, merged by pull request once CI passes.

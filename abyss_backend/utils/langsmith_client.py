"""The only place Abyss reads from LangSmith (read-only).

Every query is scoped to Abyss's own tracing project (ABYSS_CONFIG.LANGSMITH
.project), so even an API key that can see other projects in the same
LangSmith account never exposes them here. Calls are synchronous; callers run
them in a thread.

Runs are read through LangSmith's v2 run search (`runs.query_v2`, the
replacement for the retired `Client.list_runs` / POST /runs/query). This file
turns its answers back into `langsmith.schemas.Run` and its errors into the
`langsmith.utils` errors, so nothing outside it depends on the API version.
"""
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from itertools import islice
from typing import Any

from langsmith import Client, Langsmith
from langsmith import _exceptions as v2_errors
from langsmith.schemas import Run
from langsmith.utils import (
    LangSmithAuthError,
    LangSmithConnectionError,
    LangSmithError,
    LangSmithNotFoundError,
    LangSmithRateLimitError,
)

from config import config

_cfg: dict = config.get("LANGSMITH", {}) or {}

# v2 search starts one day back unless told otherwise, and spans at most 401
# days. A trace is looked up by id over the 400 days LangSmith keeps traces at most.
_KEPT = timedelta(days=400)
_PAGE = 100

# A root run as the sync needs it to pick traces (not their inputs/outputs: ~8x less data).
_ROOT_FIELDS = ["ID", "TRACE_ID", "NAME", "RUN_TYPE", "START_TIME", "END_TIME", "EXTRA", "METADATA"]
# Every field a stored trace uses (services/trace_sync.py).
_TRACE_FIELDS = [
    *_ROOT_FIELDS, "STATUS", "FIRST_TOKEN_TIME", "ERROR", "INPUTS", "OUTPUTS", "TAGS",
    "PARENT_RUN_IDS", "DOTTED_ORDER", "PROMPT_TOKENS", "COMPLETION_TOKENS", "TOTAL_TOKENS",
    "PROMPT_COST", "COMPLETION_COST", "TOTAL_COST", "PROMPT_TOKEN_DETAILS", "COMPLETION_TOKEN_DETAILS",
]


def tracing_enabled() -> bool:
    return bool(_cfg.get("tracing_enabled") and _cfg.get("api_key") and _cfg.get("project"))


def project_name() -> str:
    return _cfg.get("project", "")


@lru_cache(maxsize=1)
def _client() -> Client:
    return Client(api_key=_cfg["api_key"], api_url=_cfg.get("endpoint") or None)


@lru_cache(maxsize=1)
def _api() -> Langsmith:
    """The v2 client. Its base URL is the host, without the v1 client's /api(/v1)."""
    endpoint = (_cfg.get("endpoint") or "").rstrip("/")
    for suffix in ("/api/v1", "/api"):
        endpoint = endpoint.removesuffix(suffix)
    return Langsmith(api_key=_cfg["api_key"], base_url=endpoint or None)


@lru_cache(maxsize=1)
def _project_id() -> str:
    """The project's id (v2 search takes ids, not names). Raises
    LangSmithNotFoundError until LangSmith creates the project on the first
    traced run; only a found id is cached."""
    return str(_client().read_project(project_name=project_name()).id)


def _details(value: Any) -> dict | None:
    """v2 wraps token details in an object whose `raw` is the old dict."""
    if value is None:
        return None
    return getattr(value, "raw", value)


def _to_run(run: Any) -> Run:
    """A v2 run as the `schemas.Run` the rest of Abyss reads: lower-case
    run_type/status, parent_run_id from parent_run_ids, metadata in extra."""
    parents = getattr(run, "parent_run_ids", None)
    extra = dict(getattr(run, "extra", None) or {})
    metadata = getattr(run, "metadata", None)
    if metadata and not extra.get("metadata"):
        extra["metadata"] = dict(metadata)
    fields = {
        "id": run.id,
        "trace_id": run.trace_id,
        "name": run.name,
        "run_type": run.run_type.lower() if run.run_type else None,
        "status": run.status.lower() if getattr(run, "status", None) else None,
        "start_time": run.start_time,
        "end_time": getattr(run, "end_time", None),
        "first_token_time": getattr(run, "first_token_time", None),
        "parent_run_id": parents[-1] if parents else None,
        "dotted_order": getattr(run, "dotted_order", None),
        "inputs": getattr(run, "inputs", None) or {},
        "outputs": getattr(run, "outputs", None),
        "error": getattr(run, "error", None),
        "tags": getattr(run, "tags", None),
        "extra": extra or None,
        "prompt_tokens": getattr(run, "prompt_tokens", None),
        "completion_tokens": getattr(run, "completion_tokens", None),
        "total_tokens": getattr(run, "total_tokens", None),
        "prompt_cost": getattr(run, "prompt_cost", None),
        "completion_cost": getattr(run, "completion_cost", None),
        "total_cost": getattr(run, "total_cost", None),
        "prompt_token_details": _details(getattr(run, "prompt_token_details", None)),
        "completion_token_details": _details(getattr(run, "completion_token_details", None)),
    }
    return Run(**{key: value for key, value in fields.items() if value is not None})


def _as_old_error(exc: v2_errors.LangsmithError) -> LangSmithError:
    """The v2 client's error as the langsmith.utils error callers handle."""
    if isinstance(exc, (v2_errors.AuthenticationError, v2_errors.PermissionDeniedError)):
        return LangSmithAuthError(str(exc))
    if isinstance(exc, v2_errors.RateLimitError):
        return LangSmithRateLimitError(str(exc))
    if isinstance(exc, v2_errors.APIConnectionError):
        return LangSmithConnectionError(str(exc))
    return LangSmithError(str(exc))


def _query(limit: int | None = None, **query) -> list[Run]:
    """Runs in Abyss's project, newest first. None yet when the project
    doesn't exist: LangSmith creates it on the first traced run."""
    try:
        project_id = _project_id()
    except LangSmithNotFoundError:
        return []
    try:
        pages: Iterable[Any] = _api().runs.query_v2(
            project_ids=[project_id],
            page_size=min(limit or _PAGE, _PAGE),
            # Root runs keep their whole trace's tokens and cost, as before.
            include_subtree_usage=True,
            **query,
        )
        return [_to_run(run) for run in islice(pages, limit)]
    except v2_errors.NotFoundError:
        # The project was deleted (LangSmith makes it anew, with a new id, on the
        # next traced run): look its id up again next time.
        _project_id.cache_clear()
        return []
    except v2_errors.LangsmithError as exc:
        raise _as_old_error(exc) from exc


def fetch_trace_runs(trace_id: str) -> list[Run]:
    """Every run of one trace, in full."""
    since = datetime.now(UTC) - _KEPT
    return _query(trace_id=trace_id, min_start_time=since, selects=_TRACE_FIELDS)


def list_user_root_runs(user_id: str, since: datetime, limit: int = 100) -> list[Run]:
    """Root runs tagged with this user's id (metadata.user_id), newest first."""
    # user_id is a UUID from our own database; quotes can't appear in it.
    query = f'and(eq(metadata_key, "user_id"), eq(metadata_value, "{user_id}"))'
    return _query(
        limit=limit, is_root=True, min_start_time=since, filter=query, selects=_ROOT_FIELDS
    )


def list_root_runs(since: datetime) -> list[Run]:
    """Every root run (trace) since `since`, whoever's it is: for the
    background catch-up, which stores each for its own user. No limit: the
    pager follows the cursor page by page."""
    return _query(is_root=True, min_start_time=since, selects=_ROOT_FIELDS)

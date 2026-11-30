"""The saved thinking steps of a run (stream_records.reasoning)."""

import json


def normalize_reasoning(raw: str | None) -> dict:
    """Parse persisted reasoning JSON, returning a safe dict with a steps list.

    None, empty, invalid JSON or a non-dict give {"steps": []}; a dict passes through.
    """
    if not raw:
        return {"steps": []}
    try:
        data = json.loads(raw)
    except Exception:
        return {"steps": []}
    return data if isinstance(data, dict) else {"steps": []}

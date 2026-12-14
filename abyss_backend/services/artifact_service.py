"""Artifacts: pages, React components and documents the agent writes once and
then edits in place (abyss_agents/artifacts.py). Each answer that changes one
makes one version: further changes in the same answer (a fix after a check, a
page built in parts) amend it, and once the answer ends the version never
changes. The one place artifact data is read and written -- the agent's tools
and the Artifacts API both go through it.

An artifact belongs to the agent that wrote it -- only that agent's tools
reach it, from any of its threads -- and lives in the thread it was written
in. Nothing is ever deleted for good: deleting it on the Artifacts screen, or
deleting its agent, soft-deletes it (_visible); deleting or clearing its
thread keeps it, and "Open in chat" then moves it to a new thread of its
agent (open_in_chat).
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
from typing import Optional

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from constants import (
    ARTIFACT_DATA_MAX_BYTES,
    ARTIFACT_MAX_CHARS,
    ARTIFACT_MAX_FILES,
    ARTIFACT_MAX_VERSIONS,
    ARTIFACT_PATH_MAX_LENGTH,
    ARTIFACT_THUMBNAIL_MAX_BYTES,
    ARTIFACT_TITLE_MAX_LENGTH,
    ARTIFACT_TYPES,
    SPREADSHEET_COLUMN_TYPES,
    SPREADSHEET_MAX_COLUMNS,
    SPREADSHEET_MAX_ROWS,
    SPREADSHEET_MAX_SHEETS,
)
from database.models import Agent, Artifact, ArtifactVersion, Thread, utcnow
from utils.errors import ConflictError, NotFoundError

# Characters of a document artifact shown on its card (lists never send content).
EXCERPT_CHARS = 200


class ArtifactError(ValueError):
    """A write or edit that can't be applied, said so the agent can correct it."""


@dataclass(frozen=True)
class Edit:
    old: str
    new: str


# Changed text, as (start, end) character ranges of the edited content.
Spans = list[tuple[int, int]]

# Around a change, the lines its result shows; for a failed edit, how many
# candidate places and lines its hint shows; and at most how many characters.
_CONTEXT_LINES = 2
_HINT_CANDIDATES = 2
_HINT_MAX_LINES = 8
_EXCERPT_MAX_CHARS = 1500
# A line longer than this (minified code) is never shown whole in an excerpt:
# only the part around what it is shown for -- a match, a change -- or its
# start, so one long line can't crowd out the lines that matter.
_LONG_LINE = 400
_AROUND_CHARS = 150
_MAX_PARTS = 3


def _normalized(text: str) -> tuple[str, list[int]]:
    """`text` without the spaces, tabs and carriage returns that end its lines,
    and the index in `text` each remaining character came from."""
    chars: list[str] = []
    origin: list[int] = []
    pos = 0
    for line in text.split("\n"):
        kept = len(line.rstrip(" \t\r"))
        chars.append(line[:kept])
        origin.extend(range(pos, pos + kept))
        pos += len(line)
        chars.append("\n")
        origin.append(pos)
        pos += 1
    chars.pop()
    origin.pop()
    return "".join(chars), origin


def _locate(content: str, old: str) -> tuple[int, int, bool] | int:
    """Where `old` is in `content`, as (start, end, loose) -- or how many times
    it is there when that isn't exactly once. Exact first; then (loose)
    ignoring the spaces and carriage returns at the ends of lines (a Markdown
    line break's two spaces, CRLF), which a copy from read_artifact easily
    loses -- still only when that finds exactly one place."""
    count = content.count(old)
    if count == 1:
        start = content.index(old)
        return start, start + len(old), False
    if count > 1:
        return count
    loose_old, _ = _normalized(old)
    if not loose_old.strip():
        return 0
    loose, origin = _normalized(content)
    count = loose.count(loose_old)
    if count != 1:
        return count
    at = loose.index(loose_old)
    return origin[at], origin[at + len(loose_old) - 1] + 1, True


def _with_line_ends(matched: str, new: str) -> str:
    """`new` with the line endings `matched` had (its spaces and carriage
    returns), line for line, where `new` has none of its own: a loose match's
    replacement keeps the Markdown line breaks and CRLFs its copy lost. Only
    when both have the same number of lines -- otherwise lines don't pair up."""
    old_lines, new_lines = matched.split("\n"), new.split("\n")
    if len(old_lines) != len(new_lines):
        return new
    kept = []
    for was, line in zip(old_lines, new_lines):
        end = was[len(was.rstrip(" \t\r")):]
        kept.append(line + end if end and line == line.rstrip(" \t\r") else line)
    return "\n".join(kept)


def _shift(spans: Spans, start: int, end: int, size: int) -> Spans:
    """`spans` after content[start:end] became `size` characters: the new text
    is a changed span, merged with any it touches; later spans move."""
    delta = size - (end - start)
    new_start, new_end = start, start + size
    kept: Spans = []
    for a, b in spans:
        if b < start:
            kept.append((a, b))
        elif a > end:
            kept.append((a + delta, b + delta))
        else:
            new_start, new_end = min(new_start, a), max(new_end, b + delta)
    kept.append((new_start, new_end))
    return sorted(kept)


def apply_edits(content: str, edits: list[Edit]) -> tuple[str, Spans]:
    """`content` with every edit applied, in order, as one change, and the
    changed text's spans in the result.

    Each `old` must appear exactly once in the content as it stands at that
    edit (spaces at the ends of lines may differ): never found, or found more
    than once, nothing is applied and the error says which edit and why --
    for text not found, with the closest lines -- so the caller can retry.
    """
    if not edits:
        raise ArtifactError("No edits given.")
    spans: Spans = []
    for number, edit in enumerate(edits, 1):
        if not edit.old:
            raise ArtifactError(f"Edit {number}: `old` is empty; give the exact text to replace.")
        found = _locate(content, edit.old)
        if found == 0:
            raise ArtifactError(
                f"Edit {number}: the text to replace wasn't found. Nothing was changed. " + _closest(content, edit.old)
            )
        if isinstance(found, int):
            raise ArtifactError(
                f"Edit {number}: the text to replace appears {found} times. Nothing was changed: "
                "include more of the surrounding text so it matches exactly once."
            )
        start, end, loose = found
        new = _with_line_ends(content[start:end], edit.new) if loose else edit.new
        content = content[:start] + new + content[end:]
        spans = _shift(spans, start, end, len(new))
    return content, spans


def _similar(target: str, text: str) -> float:
    """How alike two lines are (0..1); 0 when clearly not alike."""
    matcher = SequenceMatcher(None, target, text, autojunk=False)
    if matcher.real_quick_ratio() < 0.6 or matcher.quick_ratio() < 0.6:
        return 0.0
    return matcher.ratio()


def _closest(content: str, old: str) -> str:
    """Where the text an edit meant probably is: the lines most like the first
    line of `old`, numbered, for the retry to copy from."""
    first = next((line.strip() for line in old.split("\n") if line.strip()), "")[:200]
    lines = content.split("\n")
    scored = [(score, n) for n, line in enumerate(lines, 1) if (score := _similar(first, line.strip()[:400])) >= 0.6]
    if not scored:
        return (
            "No similar lines: find the current text with read_artifact (find, or a line range) "
            "and copy it exactly, without the line numbers."
        )
    height = min(old.count("\n") + 1, _HINT_MAX_LINES)
    best = [n for _, n in sorted(scored, reverse=True)[:_HINT_CANDIDATES]]
    shown = _windows([(n, n + height - 1) for n in best], len(lines))
    return (
        "The closest text, as it is now (copy from it without the line numbers, keeping every "
        f"character):\n{_excerpt(lines, shown)}"
    )


def _windows(ranges: list[tuple[int, int]], total: int, context: int = 0) -> list[tuple[int, int]]:
    """1-based line ranges widened by `context`, kept within 1..total, merged where they meet."""
    merged: list[tuple[int, int]] = []
    for a, b in sorted((max(1, a - context), min(total, b + context)) for a, b in ranges):
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


# Columns (0-based) of lines worth showing in a long line, by line number.
Focus = dict[int, list[int]]


def line_rows(n: int, line: str, width: int, focus: list[int] | None = None) -> list[str]:
    """Line `n` numbered as the agent reads it. A long line shows only the
    parts around `focus` (else its start), each headed by the columns it
    covers (1-based) -- the text after that header is exact, to copy from."""
    if len(line) <= _LONG_LINE:
        return [f"{n:>{width}}| {line}"]
    parts: list[tuple[int, int]] = [] if focus else [(0, 2 * _AROUND_CHARS)]
    for col in sorted(set(focus or ())):
        start, end = max(0, col - _AROUND_CHARS), min(len(line), col + _AROUND_CHARS)
        if parts and start <= parts[-1][1]:
            parts[-1] = (parts[-1][0], max(parts[-1][1], end))
        elif len(parts) < _MAX_PARTS:
            parts.append((start, end))
    return [f"{n:>{width}}| [columns {a + 1:,}-{b:,} of {len(line):,}] {line[a:b]}" for a, b in parts]


def _excerpt(
    lines: list[str], windows: list[tuple[int, int]], max_chars: int = _EXCERPT_MAX_CHARS,
    focus: Focus | None = None, cut: Callable[[int], str] | None = None,
) -> str:
    """The windows' lines, numbered, "..." between them; cut at about
    `max_chars` with `cut(line)` saying what's left out (by default where to read on)."""
    width = len(str(len(lines)))
    rows: list[str] = []
    used = 0
    for i, (a, b) in enumerate(windows):
        if i:
            rows.append("...")
        for n in range(a, b + 1):
            shown = line_rows(n, lines[n - 1], width, (focus or {}).get(n))
            size = sum(len(row) + 1 for row in shown)
            if rows and used + size > max_chars:
                rows.append(cut(n) if cut else f"... (cut: read_artifact from line {n} for the rest)")
                return "\n".join(rows)
            rows += shown
            used += size
    return "\n".join(rows)


def changed_lines(content: str, spans: Spans) -> str:
    """The lines an edit changed, with a little context, numbered: what the
    agent sees instead of reading the artifact again (a long line: around
    each change in it)."""
    if not spans:
        return ""
    lines = content.split("\n")
    starts = [0]
    for line in lines[:-1]:
        starts.append(starts[-1] + len(line) + 1)
    focus: Focus = {}
    ranges = []
    for a, b in spans:
        first, last = content.count("\n", 0, a) + 1, content.count("\n", 0, max(a, b - 1)) + 1
        ranges.append((first, last))
        focus.setdefault(first, []).append(a - starts[first - 1])
        for n in range(first + 1, last + 1):
            focus.setdefault(n, []).append(0)
    return _excerpt(lines, _windows(ranges, len(lines), _CONTEXT_LINES), focus=focus)


def numbered(content: str, start: int = 1, end: int | None = None) -> str:
    """Lines `start` to `end` (1-based, inclusive; all by default) of the
    content with their line numbers, as the agent reads it."""
    lines = content.split("\n")
    width = len(str(len(lines)))
    end = len(lines) if end is None else min(end, len(lines))
    return "\n".join(f"{n:>{width}}| {lines[n - 1]}" for n in range(max(start, 1), end + 1))


def find_lines(
    content: str, text: str, start: int = 1, end: int | None = None, context: int = 3, max_matches: int = 12,
) -> tuple[str, int]:
    """The lines from `start` to `end` (all by default) containing `text`
    (any case) with `context` lines around them, numbered (the first
    `max_matches`; a long line around each match) -- and how many lines
    contain it. Whatever is left out is named, with where to read it."""
    lines = content.split("\n")
    end = len(lines) if end is None else min(end, len(lines))
    needle = text.strip().lower()
    focus: Focus = {}
    for n in range(max(start, 1), end + 1):
        line = lines[n - 1].lower()
        at = line.find(needle) if needle else -1
        while at != -1 and len(focus.get(n, ())) < _MAX_PARTS:
            focus.setdefault(n, []).append(at)
            at = line.find(needle, at + len(needle))
    hits = list(focus)
    if not hits:
        return "", 0
    shown = [(max(a, start), min(b, end)) for a, b in _windows([(n, n) for n in hits[:max_matches]], len(lines), context)]

    def cut(n: int) -> str:
        rest = [h for h in hits if h >= n]
        return f"... (cut: line{'s' if len(rest) > 1 else ''} {_named(rest)} also contain it -- read with start_line and end_line)"

    found = _excerpt(lines, shown, max_chars=8000, focus=focus, cut=cut)
    if len(hits) > max_matches and "(cut:" not in found:
        found += f"\n... ({len(hits) - max_matches} more: line{'s' if len(hits) - max_matches > 1 else ''} {_named(hits[max_matches:])})"
    return found, len(hits)


def _named(numbers: list[int], most: int = 10) -> str:
    """'54, 60, 72' -- 'and N more' past `most`."""
    shown = ", ".join(str(n) for n in numbers[:most])
    return shown + (f" and {len(numbers) - most} more" if len(numbers) > most else "")


# An outline's entries: the lines that name a part of the artifact.
_MD_HEADING = re.compile(r"^(#{1,4})\s+\S")
_HTML_PART = re.compile(
    r"<(h[1-3])\b[^>]*>(.*?)</\1>|<(section|header|nav|main|footer|form|dialog)\b([^>]*)>|<(style|script)\b",
    re.IGNORECASE,
)
_HTML_NAME = re.compile(r"""\b(?:id|aria-label)\s*=\s*["']([^"']+)["']""", re.IGNORECASE)
_TAGS = re.compile(r"<[^>]+>")
_REACT_PART = re.compile(r"^(?:export\s+(?:default\s+)?)?(?:async\s+)?(?:function|const|let|class)\s+\w+")
_SHEET_NAME = re.compile(r'"name"\s*:\s*"((?:[^"\\]|\\.)*)"')
_OUTLINE_MAX_ENTRIES = 30
_OUTLINE_ENTRY_CHARS = 70


def _outline_entries(type: str, lines: list[str]) -> list[tuple[int, str, int]]:
    """(line, label, depth) for each part of the artifact; depth 1 is the outermost."""
    entries: list[tuple[int, str, int]] = []
    fenced = False
    for n, line in enumerate(lines, 1):
        if type == "markdown":
            if line.lstrip().startswith("```"):
                fenced = not fenced
            elif not fenced and (heading := _MD_HEADING.match(line)):
                entries.append((n, line.strip(), len(heading.group(1))))
        elif type == "react":
            if _REACT_PART.match(line):
                entries.append((n, line.strip().rstrip("{").strip(), 1))
        elif type == "spreadsheet":
            # Each sheet, where it starts (its rows follow, one per line).
            if sheet := _SHEET_NAME.search(line):
                entries.append((n, f'sheet "{sheet.group(1)}"', 1))
        else:
            for match in _HTML_PART.finditer(line):
                if match.group(1):
                    if text := _TAGS.sub("", match.group(2)).strip():
                        entries.append((n, f"<{match.group(1).lower()}> {text}", int(match.group(1)[1])))
                elif match.group(3):
                    name = _HTML_NAME.search(match.group(4))
                    label = f"<{match.group(3).lower()}" + (f' "{name.group(1)}"' if name else "") + ">"
                    entries.append((n, label, 1))
                else:
                    entries.append((n, f"<{match.group(5).lower()}>", 1))
    return entries


def outline(type: str, content: str) -> list[tuple[int, str]]:
    """The artifact's parts -- headings, sections, components -- with their
    line numbers, at most _OUTLINE_MAX_ENTRIES (the deepest levels dropped
    first): where to read and edit, without reading all of it."""
    entries = _outline_entries(type, content.split("\n"))
    depth = max((d for *_, d in entries), default=0)
    while len(entries) > _OUTLINE_MAX_ENTRIES and depth > 1:
        depth -= 1
        entries = [e for e in entries if e[2] <= depth]
    return [(n, label[:_OUTLINE_ENTRY_CHARS]) for n, label, _ in entries[:_OUTLINE_MAX_ENTRIES]]


# The types with a live preview, so a thumbnail and saved data; a document's card shows its opening lines.
PAGE_TYPES = ("html", "react")

_IMAGE_SIGNATURES = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"))


def image_type(data: bytes) -> str | None:
    """An image's type by its first bytes, never by what the client says: JPEG, PNG or WebP."""
    for signature, mime in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            return mime
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


_SPREADSHEET_SHAPE = (
    'A spreadsheet is JSON: {"filename"?, "sheets": [{"name", "columns": [{"label", "type"?, "currency"?}], '
    '"rows": [[cells in column order], ...]}]}.'
)


def check_workbook(content: str) -> None:
    """A spreadsheet artifact's content is a workbook the viewer can show and
    save as .xlsx: said exactly what is wrong otherwise, so the agent fixes it."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ArtifactError(f"The spreadsheet isn't valid JSON (line {exc.lineno}, column {exc.colno}: {exc.msg}).") from None
    sheets = data.get("sheets") if isinstance(data, dict) else None
    if not isinstance(sheets, list) or not sheets:
        from services.workbook_check import CELLS_SHAPE

        raise ArtifactError(f"No sheets. {CELLS_SHAPE}")
    if len(sheets) > SPREADSHEET_MAX_SHEETS:
        raise ArtifactError(f"{len(sheets)} sheets; at most {SPREADSHEET_MAX_SHEETS}.")
    if any(isinstance(sheet, dict) and "cells" in sheet for sheet in sheets):
        from services.workbook_check import check_cells_workbook  # it raises this module's ArtifactError

        check_cells_workbook(sheets)
        return
    # The older form: typed columns, then rows of plain values.
    for s, sheet in enumerate(sheets, 1):
        where = f"Sheet {s}" + (f" ({sheet['name']})" if isinstance(sheet, dict) and isinstance(sheet.get("name"), str) else "")
        columns = sheet.get("columns") if isinstance(sheet, dict) else None
        if not isinstance(columns, list) or not columns:
            raise ArtifactError(f"{where} has no columns. {_SPREADSHEET_SHAPE}")
        if len(columns) > SPREADSHEET_MAX_COLUMNS:
            raise ArtifactError(f"{where} has {len(columns)} columns; at most {SPREADSHEET_MAX_COLUMNS}.")
        for c, column in enumerate(columns, 1):
            label = column if isinstance(column, str) else column.get("label") if isinstance(column, dict) else None
            if not isinstance(label, str) or not label.strip():
                raise ArtifactError(f'{where}, column {c}: give it a "label".')
            kind = column.get("type", "text") if isinstance(column, dict) else "text"
            if kind not in SPREADSHEET_COLUMN_TYPES:
                raise ArtifactError(f'{where}, column {c}: type {kind!r} isn\'t one of {", ".join(SPREADSHEET_COLUMN_TYPES)}.')
        rows = sheet.get("rows", [])
        if not isinstance(rows, list):
            raise ArtifactError(f'{where}: "rows" must be a list of rows.')
        if len(rows) > SPREADSHEET_MAX_ROWS:
            raise ArtifactError(f"{where} has {len(rows)} rows; at most {SPREADSHEET_MAX_ROWS} per sheet (use more sheets).")
        for r, row in enumerate(rows, 1):
            if isinstance(row, dict):
                continue  # keyed by column label
            if not isinstance(row, list):
                raise ArtifactError(f"{where}, row {r}: a row is a list of cells in column order.")
            if len(row) > len(columns):
                raise ArtifactError(f"{where}, row {r} has {len(row)} cells for {len(columns)} columns.")
            for cell in row:
                if cell is not None and not isinstance(cell, (str, int, float, bool)):
                    raise ArtifactError(f"{where}, row {r}: a cell is text, a number, true/false or null.")


def _check_size(size: int) -> None:
    if size > ARTIFACT_MAX_CHARS:
        raise ArtifactError(
            f"The artifact would be {size:,} characters; the limit is {ARTIFACT_MAX_CHARS:,} (all its files "
            "together). Make it smaller."
        )


# A page or component split into files: the entry file is the version's
# content, the others are its files. What each can have: a page links
# stylesheets, scripts and SVG pictures; a component imports components,
# modules, stylesheets and JSON.
ENTRY_FILES = {"html": "index.html", "react": "App.jsx"}
_FILE_KINDS = {"html": (".css", ".js", ".svg"), "react": (".jsx", ".tsx", ".js", ".ts", ".css", ".json")}
_PATH_PART = r"[A-Za-z0-9_-][A-Za-z0-9_.-]*"
_FILE_PATH = re.compile(rf"{_PATH_PART}(?:/{_PATH_PART}){{0,3}}")


def file_path(type: str, path: str | None) -> str | None:
    """The file `path` names: None for the entry (no path, or its name), else
    the checked path of another file of a page or component."""
    path = (path or "").strip()
    while path.startswith("./"):
        path = path[2:]
    if not path or path == ENTRY_FILES.get(type):
        return None
    if type not in ENTRY_FILES:
        raise ArtifactError("Only pages and components can have more files; write the whole artifact without a path.")
    kinds = _FILE_KINDS[type]
    if len(path) > ARTIFACT_PATH_MAX_LENGTH or not _FILE_PATH.fullmatch(path) or not path.endswith(kinds):
        raise ArtifactError(
            f"{path!r} isn't a file this {'page' if type == 'html' else 'component'} can have: a relative path "
            f"like styles/main{kinds[0]} (letters, digits, - _ . and /, at most 4 folders deep), ending in "
            f"{', '.join(kinds)}. Its entry is {ENTRY_FILES[type]} (path left out)."
        )
    return path


def files_note(content: str, files: dict[str, str] | None, entry: str) -> str:
    """'index.html (120 lines), styles.css (40 lines)' -- empty for a single file."""
    if not files:
        return ""
    sized = [(entry, content)] + sorted(files.items())
    return ", ".join(f"{path} ({text.count(chr(10)) + 1:,} lines)" for path, text in sized)


def _files_named(files: dict[str, str]) -> str:
    return f"Its files: {', '.join(sorted(files))}." if files else "It has no other files."


def _visible() -> tuple:
    """Artifacts not deleted, whose agent isn't either (the query joins Agent).
    Their thread doesn't count: deleting or clearing it keeps them."""
    return (Artifact.is_active == True, Agent.is_active == True)  # noqa: E712


def _owned(user_id: str, agent_id: str | None) -> tuple:
    """The caller's visible artifacts; with `agent_id` (the agent's tools),
    only the ones that agent wrote."""
    scope = (Artifact.agent_id == agent_id,) if agent_id else ()
    return (Artifact.user_id == user_id, *_visible(), *scope)


def data_size(data: dict[str, str]) -> int:
    """Saved data's size as the preview counts it: the UTF-8 bytes of its keys and values."""
    return sum(len(k.encode("utf-8", "surrogatepass")) + len(v.encode("utf-8", "surrogatepass")) for k, v in data.items())


class ArtifactService:
    # --- writing (the agent's tools) ---------------------------------------

    async def _locked(
        self, session: AsyncSession, user_id: str, artifact_id: str, agent_id: str | None = None,
    ) -> Artifact:
        """The artifact (_owned), locked until the transaction ends: two writes
        in one step can never take the same version number."""
        artifact = (await session.execute(
            select(Artifact)
            .join(Agent, Agent.id == Artifact.agent_id)
            .where(Artifact.id == artifact_id, *_owned(user_id, agent_id))
            .with_for_update(of=Artifact)
        )).scalar_one_or_none()
        if artifact is None:
            raise NotFoundError("Artifact not found")
        return artifact

    async def _content(self, session: AsyncSession, artifact_id: str, version: int) -> tuple[str, dict[str, str]]:
        """A version's entry file and its other files ({} for a single file)."""
        row = (await session.execute(
            select(ArtifactVersion.content, ArtifactVersion.files).where(
                ArtifactVersion.artifact_id == artifact_id, ArtifactVersion.version == version,
            )
        )).one_or_none()
        if row is None:
            raise NotFoundError("Artifact version not found")
        return row.content, dict(row.files or {})

    async def files(self, session: AsyncSession, artifact: Artifact) -> tuple[str, dict[str, str]]:
        """The current version's entry file and its other files ({} for a single file)."""
        return await self._content(session, artifact.id, artifact.current_version)

    async def _add_version(
        self, session: AsyncSession, artifact: Artifact, content: str, note: str | None, stream_id: str | None,
        files: dict[str, str] | None = None,
    ) -> ArtifactVersion:
        """Saves `content` (and the other `files` of a page or component) as the
        artifact's next version (and prunes the oldest beyond
        ARTIFACT_MAX_VERSIONS, keeping version 1) -- or, when the run that wrote
        the current version changes it again, as that version: one answer, one
        version (its first note kept unless it had none)."""
        files = files or None
        if files and len(files) > ARTIFACT_MAX_FILES:
            raise ArtifactError(f"An artifact can have at most {ARTIFACT_MAX_FILES} files besides its entry.")
        size = len(content) + sum(len(text) for text in (files or {}).values())
        _check_size(size)
        if artifact.type == "spreadsheet":
            check_workbook(content)
        artifact.updated_at = utcnow()
        if stream_id:
            current = (await session.execute(select(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version == artifact.current_version,
                ArtifactVersion.stream_id == stream_id,
            ))).scalar_one_or_none()
            if current is not None:
                current.content, current.files, current.size = content, files, size
                current.note = current.note or ((note or None) and note[:300])
                await session.flush()  # sessions don't autoflush: a read in this one sees it
                return current
        artifact.current_version += 1
        version = ArtifactVersion(
            artifact_id=artifact.id, version=artifact.current_version, content=content, files=files,
            size=size, note=(note or None) and note[:300], stream_id=stream_id,
        )
        session.add(version)
        oldest_kept = artifact.current_version - ARTIFACT_MAX_VERSIONS + 1
        if oldest_kept > 2:
            await session.execute(delete(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version > 1, ArtifactVersion.version < oldest_kept,
            ))
        await session.flush()
        return version

    async def _save_file(
        self, session: AsyncSession, artifact: Artifact, entry: str, files: dict[str, str], target: str | None,
        content: str, note: str | None, stream_id: str | None,
    ) -> None:
        """`content` as the entry file (target None) or the file at `target`,
        with the version's other files, saved as the next version."""
        if target is None:
            entry = content
        else:
            files = {**files, target: content}
        await self._add_version(session, artifact, entry, note, stream_id, files)

    async def create(
        self, session: AsyncSession, *, user_id: str, agent_id: str, thread_id: str,
        title: str, type: str, content: str, note: str | None = None, stream_id: str | None = None,
    ) -> Artifact:
        if type not in ARTIFACT_TYPES:
            raise ArtifactError(f"Unknown type {type!r}: use one of {', '.join(ARTIFACT_TYPES)}.")
        if not title.strip():
            raise ArtifactError("Give the artifact a short title.")
        if not content.strip():
            raise ArtifactError("The artifact is empty: write its content.")
        artifact = Artifact(
            user_id=user_id, agent_id=agent_id, thread_id=thread_id,
            title=title.strip()[:ARTIFACT_TITLE_MAX_LENGTH], type=type, current_version=0,
        )
        session.add(artifact)
        await session.flush()
        await self._add_version(session, artifact, content, note, stream_id)
        return artifact

    async def write(
        self, session: AsyncSession, user_id: str, artifact_id: str, content: str,
        *, append: bool, title: str | None = None, note: str | None = None, stream_id: str | None = None,
        path: str | None = None, agent_id: str | None = None,
    ) -> Artifact:
        """`content` in place of the current version's entry file (optionally
        under a new title) or of its file at `path` (a new one is added), or
        added to that file's end."""
        artifact = await self._locked(session, user_id, artifact_id, agent_id)
        target = file_path(artifact.type, path)
        if title and title.strip() and not append:
            artifact.title = title.strip()[:ARTIFACT_TITLE_MAX_LENGTH]
        if append and artifact.type == "spreadsheet":
            raise ArtifactError(
                "A spreadsheet is saved whole (it must stay valid JSON): replace it, or change it with edit_artifact."
            )
        entry, files = await self._content(session, artifact.id, artifact.current_version)
        if append:
            content = (entry if target is None else files.get(target, "")) + content
        elif not content.strip():
            raise ArtifactError("The new content is empty.")
        await self._save_file(session, artifact, entry, files, target, content, note, stream_id)
        return artifact

    async def remove_file(
        self, session: AsyncSession, user_id: str, artifact_id: str, path: str,
        *, note: str | None = None, stream_id: str | None = None, agent_id: str | None = None,
    ) -> Artifact:
        """The version without its file at `path` (never the entry file)."""
        artifact = await self._locked(session, user_id, artifact_id, agent_id)
        target = file_path(artifact.type, path)
        if target is None:
            raise ArtifactError(f"{ENTRY_FILES.get(artifact.type, 'The artifact')} is its entry and can't be deleted.")
        entry, files = await self._content(session, artifact.id, artifact.current_version)
        if files.pop(target, None) is None:
            raise ArtifactError(f"There's no file {target!r}. {_files_named(files)}")
        await self._add_version(session, artifact, entry, note, stream_id, files)
        return artifact

    async def edit(
        self, session: AsyncSession, user_id: str, artifact_id: str, edits: list[Edit],
        *, note: str | None = None, stream_id: str | None = None, path: str | None = None,
        agent_id: str | None = None,
    ) -> tuple[Artifact, str]:
        """The edits applied to the entry file, or the file at `path`, as the
        next version (apply_edits), and the lines they changed (changed_lines)."""
        artifact = await self._locked(session, user_id, artifact_id, agent_id)
        target = file_path(artifact.type, path)
        entry, files = await self._content(session, artifact.id, artifact.current_version)
        if target is not None and target not in files:
            raise ArtifactError(f"There's no file {target!r}: write it with write_artifact. {_files_named(files)}")
        content, spans = apply_edits(entry if target is None else files[target], edits)
        await self._save_file(session, artifact, entry, files, target, content, note, stream_id)
        return artifact, changed_lines(content, spans)

    # --- reading -----------------------------------------------------------

    async def get(
        self, session: AsyncSession, user_id: str, artifact_id: str, agent_id: str | None = None,
    ) -> Artifact:
        """The artifact (_owned), or NotFoundError."""
        artifact = (await session.execute(
            select(Artifact)
            .join(Agent, Agent.id == Artifact.agent_id)
            .where(Artifact.id == artifact_id, *_owned(user_id, agent_id))
        )).scalar_one_or_none()
        if artifact is None:
            raise NotFoundError("Artifact not found")
        return artifact

    async def version(
        self, session: AsyncSession, user_id: str, artifact_id: str, version: int | None = None,
        agent_id: str | None = None,
    ) -> tuple[Artifact, ArtifactVersion]:
        """The artifact and one of its versions (the current one by default)."""
        artifact = await self.get(session, user_id, artifact_id, agent_id)
        row = (await session.execute(
            select(ArtifactVersion).where(
                ArtifactVersion.artifact_id == artifact.id,
                ArtifactVersion.version == (version or artifact.current_version),
            )
        )).scalar_one_or_none()
        if row is None:
            raise NotFoundError("Artifact version not found")
        return artifact, row

    async def versions(self, session: AsyncSession, artifact_id: str) -> list[ArtifactVersion]:
        """Every kept version, newest first, without content."""
        rows = await session.execute(
            select(ArtifactVersion.version, ArtifactVersion.note, ArtifactVersion.size, ArtifactVersion.created_at)
            .where(ArtifactVersion.artifact_id == artifact_id)
            .order_by(ArtifactVersion.version.desc())
        )
        return list(rows.all())

    async def for_thread(self, session: AsyncSession, thread_id: str) -> list[tuple[Artifact, str, dict | None]]:
        """A thread's artifacts with their current content (entry file, other
        files), oldest first (the agent's prompt lists them, with outlines)."""
        rows = await session.execute(
            select(Artifact, ArtifactVersion.content, ArtifactVersion.files)
            .join(ArtifactVersion, and_(
                ArtifactVersion.artifact_id == Artifact.id, ArtifactVersion.version == Artifact.current_version,
            ))
            .where(Artifact.thread_id == thread_id, Artifact.is_active == True)  # noqa: E712
            .order_by(Artifact.created_at)
        )
        return [(artifact, content, files) for artifact, content, files in rows.all()]

    async def page(
        self, session: AsyncSession, user_id: str, *, agent_id: Optional[str] = None, type: Optional[str] = None,
        query: Optional[str] = None, before: Optional[tuple[datetime, str]] = None, limit: int = 24,
    ) -> tuple[list[tuple[Artifact, str, int, str | None]], bool]:
        """(artifact, agent name, current size, excerpt) newest first, after the
        cursor `before` = (updated_at, id); and whether more follow."""
        current = and_(
            ArtifactVersion.artifact_id == Artifact.id, ArtifactVersion.version == Artifact.current_version,
        )
        stmt = (
            select(
                Artifact, Agent.name, ArtifactVersion.size,
                # Documents show their opening lines on the card; pages and components don't.
                func.left(ArtifactVersion.content, EXCERPT_CHARS),
            )
            .join(Agent, Agent.id == Artifact.agent_id)
            .join(ArtifactVersion, current)
            .where(*_owned(user_id, None))
        )
        if agent_id:
            stmt = stmt.where(Artifact.agent_id == agent_id)
        if type:
            stmt = stmt.where(Artifact.type == type)
        if query and query.strip():
            stmt = stmt.where(Artifact.title.ilike(f"%{query.strip()}%"))
        if before:
            updated_at, last_id = before
            stmt = stmt.where(or_(
                Artifact.updated_at < updated_at, and_(Artifact.updated_at == updated_at, Artifact.id < last_id),
            ))
        rows = (await session.execute(
            stmt.order_by(Artifact.updated_at.desc(), Artifact.id.desc()).limit(limit + 1)
        )).all()
        items = [(a, name, size, excerpt if a.type == "markdown" else None) for a, name, size, excerpt in rows[:limit]]
        return items, len(rows) > limit

    # --- thumbnails ---------------------------------------------------------

    async def save_thumbnail(
        self, session: AsyncSession, user_id: str, artifact_id: str, version: int, image: bytes,
    ) -> Artifact:
        """Stores the picture of `version` of a page or component. Only of the
        current version: a picture of an older one would be shown as the current."""
        artifact = await self.get(session, user_id, artifact_id)
        if artifact.type not in PAGE_TYPES:
            raise ArtifactError("Only pages and components have thumbnails.")
        if version != artifact.current_version:
            raise ConflictError(f"Version {version} isn't the current version ({artifact.current_version}).")
        if len(image) > ARTIFACT_THUMBNAIL_MAX_BYTES:
            raise ArtifactError(f"A thumbnail can be at most {ARTIFACT_THUMBNAIL_MAX_BYTES:,} bytes.")
        if image_type(image) is None:
            raise ArtifactError("A thumbnail must be a JPEG, PNG or WebP image.")
        await self._set_quietly(session, artifact.id, thumbnail=image, thumbnail_version=version)
        return artifact

    async def thumbnail(self, session: AsyncSession, user_id: str, artifact_id: str, version: int) -> bytes | None:
        """The stored picture of `version`, or None when there's none of it."""
        artifact = await self.get(session, user_id, artifact_id)
        if artifact.thumbnail_version != version:
            return None
        return (await session.execute(
            select(Artifact.thumbnail).where(Artifact.id == artifact.id)
        )).scalar_one_or_none()

    # --- saved data -----------------------------------------------------------

    async def data(self, session: AsyncSession, user_id: str, artifact_id: str) -> dict[str, str]:
        """What a page or component has saved (its localStorage); {} when nothing."""
        artifact = await self.get(session, user_id, artifact_id)
        if artifact.type not in PAGE_TYPES:
            return {}
        return (await session.execute(
            select(Artifact.data).where(Artifact.id == artifact.id)
        )).scalar_one_or_none() or {}

    async def save_data(self, session: AsyncSession, user_id: str, artifact_id: str, data: object) -> None:
        """Replaces what a page or component has saved: string keys and values,
        at most ARTIFACT_DATA_MAX_BYTES together. Empty clears it."""
        artifact = await self.get(session, user_id, artifact_id)
        if artifact.type not in PAGE_TYPES:
            raise ArtifactError("Only pages and components keep saved data.")
        if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
            raise ArtifactError("Saved data is an object of text keys and text values.")
        if data_size(data) > ARTIFACT_DATA_MAX_BYTES:
            raise ArtifactError(f"Saved data can be at most {ARTIFACT_DATA_MAX_BYTES:,} bytes.")
        await self._set_quietly(session, artifact.id, data=data or None)

    @staticmethod
    async def _set_quietly(session: AsyncSession, artifact_id: str, **values) -> None:
        """Sets columns that aren't the artifact's content (its picture, saved
        data) without touching updated_at: lists stay in the order of edits."""
        await session.execute(
            update(Artifact).where(Artifact.id == artifact_id).values(**values, updated_at=Artifact.updated_at)
            .execution_options(synchronize_session=False)
        )

    # --- managing (the Artifacts screen) -----------------------------------

    async def rename(self, session: AsyncSession, user_id: str, artifact_id: str, title: str) -> Artifact:
        artifact = await self.get(session, user_id, artifact_id)
        if not title.strip():
            raise ValueError("Title can't be empty")
        artifact.title = title.strip()[:ARTIFACT_TITLE_MAX_LENGTH]
        return artifact

    async def restore(self, session: AsyncSession, user_id: str, artifact_id: str, version: int) -> Artifact:
        """An earlier version saved again as the newest (history is never rewritten)."""
        artifact = await self._locked(session, user_id, artifact_id)
        if version == artifact.current_version:
            raise ValueError("That version is already the current one")
        content, files = await self._content(session, artifact.id, version)
        await self._add_version(session, artifact, content, f"Restored version {version}", None, files)
        return artifact

    async def delete(self, session: AsyncSession, user_id: str, artifact_id: str) -> None:
        """Soft-deletes it: hidden everywhere, its versions kept."""
        artifact = await self.get(session, user_id, artifact_id)
        artifact.is_active = False

    async def thread_deleted(self, session: AsyncSession, artifact: Artifact) -> bool:
        """Whether the thread it lives in was deleted (open_in_chat moves it)."""
        active = (await session.execute(
            select(Thread.is_active).where(Thread.id == artifact.thread_id)
        )).scalar_one_or_none()
        return not active

    async def open_in_chat(self, session: AsyncSession, user_id: str, artifact_id: str) -> str:
        """Its thread's id for "Open in chat": when that was deleted, a new
        thread of its agent that it moves to -- so the agent finds it there
        (for_thread) and the next "Open in chat" opens the same one. Locked: a
        double click makes one thread."""
        artifact = await self._locked(session, user_id, artifact_id)
        if not await self.thread_deleted(session, artifact):
            return artifact.thread_id
        thread = Thread(user_id=user_id, agent_id=artifact.agent_id)
        session.add(thread)
        await session.flush()
        await self._set_quietly(session, artifact.id, thread_id=thread.id)
        return thread.id

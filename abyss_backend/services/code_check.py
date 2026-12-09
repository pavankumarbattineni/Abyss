"""The parse check of a page's or component's code (services/artifact_service.py),
run on every save by the agent's artifact tools (abyss_agents/artifacts.py).

A page's scripts -- inline in index.html and its .js files -- and a
component's .jsx/.tsx/.js/.ts files are parsed (tree-sitter, which reads
modern JavaScript, JSX and TypeScript), its .json files read. What doesn't
parse is named by file, line and column with the code around it, so the agent
fixes it before the user opens a broken preview. It never blocks a save: a
rare construct the parser misreads must not stop valid code being saved, and
an already broken artifact must stay editable until it is fixed.
"""
from __future__ import annotations

import json
import re
from functools import cache

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from services.artifact_service import ENTRY_FILES, line_rows

# Which grammar reads a file, by its extension: JavaScript's reads JSX too.
_GRAMMARS = {".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".ts": "typescript", ".tsx": "tsx"}
# An inline <script>'s types that hold JavaScript (none given is JavaScript);
# others (importmap, JSON data, templates, shaders) aren't checked.
_SCRIPT_TYPES = frozenset({
    "", "module", "text/javascript", "application/javascript", "text/ecmascript", "application/ecmascript",
    "text/babel", "text/jsx",
})
_SCRIPT = re.compile(r"<script\b([^>]*)>(.*?)</script\s*>", re.IGNORECASE | re.DOTALL)
_SCRIPT_TYPE = re.compile(r"""\btype\s*=\s*["']?([^"'\s>]+)""", re.IGNORECASE)
_SRC = re.compile(r"\bsrc\s*=", re.IGNORECASE)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_CAUSE = (
    "An unclosed string, template literal (`), comment or bracket before it can make an error show up "
    "later than its cause."
)


@cache
def _language(grammar: str) -> Language:
    if grammar == "javascript":
        return Language(tree_sitter_javascript.language())
    if grammar == "typescript":
        return Language(tree_sitter_typescript.language_typescript())
    return Language(tree_sitter_typescript.language_tsx())


def _first_error(root: Node) -> Node | None:
    """The first node the parser couldn't read (or found missing), in reading order."""
    stack = [root]
    while stack:
        node = stack.pop()
        if node.is_error or node.is_missing:
            return node
        stack.extend(reversed([child for child in node.children if child.has_error or child.is_missing]))
    return None


def _syntax_error(code: str, grammar: str) -> tuple[int, str] | None:
    """Where `code` stops parsing (a character offset) and what is wrong there; None when it parses."""
    data = code.encode("utf-8", "surrogatepass")
    node = _first_error(Parser(_language(grammar)).parse(data).root_node)
    if node is None:
        return None
    offset = len(data[: node.start_byte].decode("utf-8", "ignore"))
    if node.is_missing:
        return offset, f"a {node.type!r} is missing here"
    return offset, "the code doesn't parse here"


def _problem(path: str, text: str, offset: int, what: str) -> str:
    """'index.html line 38, column 227: ...' with the line before it and the code around the place."""
    line = text.count("\n", 0, offset) + 1
    column = offset - (text.rfind("\n", 0, offset) + 1)
    lines = text.split("\n")
    width = len(str(len(lines)))
    shown = line_rows(line - 1, lines[line - 2], width, [len(lines[line - 2])]) if line > 1 else []
    shown += line_rows(line, lines[line - 1], width, [column])
    return f"{path} line {line}, column {column + 1}: {what}. {_CAUSE}\n" + "\n".join(shown)


def _page_problem(page: str) -> tuple[int, str] | None:
    """The first syntax error in a page's inline scripts, as an offset in the page."""
    # Comments are blanked out (keeping offsets): a commented-out script never runs.
    visible = _HTML_COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), page)
    for match in _SCRIPT.finditer(visible):
        attrs, body = match.group(1), match.group(2)
        kind = _SCRIPT_TYPE.search(attrs)
        if (kind and kind.group(1).lower() not in _SCRIPT_TYPES) or (_SRC.search(attrs) and not body.strip()):
            continue
        if found := _syntax_error(body, "javascript"):
            return match.start(2) + found[0], found[1]
    return None


def _file_problem(path: str, text: str) -> tuple[int, str] | None:
    if path.endswith(".json"):
        try:
            json.loads(text)
        except json.JSONDecodeError as exc:
            return exc.pos, f"it isn't valid JSON ({exc.msg})"
        return None
    grammar = _GRAMMARS.get(path[path.rfind("."):])
    return _syntax_error(text, grammar) if grammar else None


def code_problems(type: str, entry: str, files: dict[str, str] | None = None) -> list[str]:
    """What doesn't parse in a page or component (its entry file and other
    files), one problem per file at its first error; [] for other types."""
    if type not in ENTRY_FILES:
        return []
    named = [(ENTRY_FILES[type], entry)] + sorted((files or {}).items())
    problems = []
    for path, text in named:
        found = _page_problem(text) if path.endswith(".html") else _file_problem(path, text)
        if found:
            problems.append(_problem(path, text, *found))
    return problems

"""Artifacts: exact edits, how the agent reads them, and what the chat keeps of
their calls (abyss_agents/artifacts.py, services/artifact_service.py)."""
import json
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage

from abyss_agents.artifacts import build_artifact_tools, thread_artifacts_note
from abyss_agents.prompts import build_parent_prompt
from abyss_agents.tool_display import ARTIFACT, is_artifact_step, shown_input, shown_output
from abyss_agents.visual_specs import spec_for
from services.artifact_service import (
    ArtifactError, Edit, apply_edits, changed_lines, find_lines, numbered, outline,
)
from services.stream_projector import StreamProjector

PAGE = "<h1 style='color:red'>Hi</h1>\n<p>One</p>\n<p>Two</p>\n"


def test_edits_apply_in_order_as_one_change():
    edited, spans = apply_edits(PAGE, [Edit("color:red", "color:blue"), Edit("<p>One</p>", "<p>First</p>")])
    assert edited == "<h1 style='color:blue'>Hi</h1>\n<p>First</p>\n<p>Two</p>\n"
    assert [edited[a:b] for a, b in spans] == ["color:blue", "<p>First</p>"]


def test_changed_spans_follow_later_edits():
    text = "aaa\nbbb\nccc\nddd"
    # A later edit before an earlier one moves it; one inside it merges with it.
    edited, spans = apply_edits(text, [Edit("ccc", "C1\nC2"), Edit("aaa", "A"), Edit("C2", "C2!")])
    assert edited == "A\nbbb\nC1\nC2!\nddd"
    assert [edited[a:b] for a, b in spans] == ["A", "C1\nC2!"]
    # Deleting text leaves an empty span where it was.
    edited, spans = apply_edits(text, [Edit("bbb\n", "")])
    assert edited == "aaa\nccc\nddd" and spans == [(4, 4)]


def test_spaces_and_line_endings_at_line_ends_may_differ_when_the_match_is_unique():
    # A Markdown line break is two trailing spaces; copies of it often lose them (seen in prod).
    doc = "# PRD\n**Version:** 1.0  \n**Owner:** TBD  \n**Updated:** today\n\nBody\n"
    edited, spans = apply_edits(doc, [Edit("**Version:** 1.0\n**Owner:** TBD\n", "**Version:** 1.1  \n**Owner:** Ana  \n")])
    assert edited == "# PRD\n**Version:** 1.1  \n**Owner:** Ana  \n**Updated:** today\n\nBody\n"
    assert [edited[a:b] for a, b in spans] == ["**Version:** 1.1  \n**Owner:** Ana  \n"]
    # The replacement lost them too: line for line, it gets them back (the line breaks stay).
    edited, _ = apply_edits(doc, [Edit("**Version:** 1.0\n**Owner:** TBD", "**Version:** 1.1\n**Owner:** Ana")])
    assert edited == "# PRD\n**Version:** 1.1  \n**Owner:** Ana  \n**Updated:** today\n\nBody\n"
    # Lines that don't pair up: the replacement as written.
    edited, _ = apply_edits(doc, [Edit("**Version:** 1.0\n**Owner:** TBD", "**Version:** 1.1")])
    assert edited == "# PRD\n**Version:** 1.1  \n**Updated:** today\n\nBody\n"
    # Windows line endings in the copy, or in the artifact (kept in the replacement).
    assert apply_edits("a\nb\nc", [Edit("a\r\nb", "x")])[0] == "x\nc"
    assert apply_edits("a\r\nb\r\nc", [Edit("a\nb", "x")])[0] == "x\r\nc"
    assert apply_edits("a\r\nb\r\nc", [Edit("a\nb\n", "x\ny\n")])[0] == "x\r\ny\r\nc"
    # Exact matches win: "b " is exactly there once, so the loose reading isn't needed.
    assert apply_edits("b \nb\n", [Edit("b \n", "x\n")])[0] == "x\nb\n"
    # Loose but not unique: still rejected.
    with pytest.raises(ArtifactError, match="appears 2 times"):
        apply_edits("x  \nx\t\n", [Edit("x\n", "y\n")])
    # Spaces inside a line, or indentation, still have to match.
    with pytest.raises(ArtifactError, match="wasn't found"):
        apply_edits("  if (a) {\n", [Edit("if (a)  {", "x")])


@pytest.mark.parametrize(
    ("edits", "why"),
    [
        ([Edit("color:green", "x")], "wasn't found"),
        ([Edit("<p>", "<div>")], "appears 2 times"),
        ([Edit("", "x")], "is empty"),
        ([], "No edits"),
        # The second edit is checked against the text after the first: nothing is applied.
        ([Edit("<p>One</p>", "<p>Two</p>"), Edit("<p>Two</p>", "x")], "appears 2 times"),
    ],
)
def test_an_edit_that_doesnt_match_exactly_once_changes_nothing(edits, why):
    with pytest.raises(ArtifactError, match=why):
        apply_edits(PAGE, edits)


def test_a_rejected_edit_shows_the_closest_text():
    doc = "\n".join(f"line {n}: filler text" for n in range(1, 40)) + "\nThe checkout total is shown before payment.\nEnd"
    with pytest.raises(ArtifactError) as failed:
        apply_edits(doc, [Edit("The checkout totals are shown before paying.\nEnd", "x")])
    message = str(failed.value)
    assert "wasn't found. Nothing was changed. The closest text" in message
    assert "40| The checkout total is shown before payment.\n41| End" in message  # its lines, numbered
    with pytest.raises(ArtifactError, match="No similar lines: find the current text"):
        apply_edits(doc, [Edit("Something else entirely", "x")])


def test_the_agent_reads_with_line_numbers():
    assert numbered("a\nb") == "1| a\n2| b"
    assert numbered("\n".join("x" * 12)).splitlines()[11] == "12| x"
    # A range keeps the numbers (and their width) of the whole text.
    assert numbered("\n".join("abcdefghijkl"), 9, 10) == " 9| i\n10| j"
    assert numbered("a\nb\nc", 2, 99) == "2| b\n3| c"


def test_find_shows_matching_lines_with_their_surroundings():
    doc = "\n".join(f"row {n}" for n in range(1, 21)) + "\nTotal: 42\nrow 22"
    found, count = find_lines(doc, "total")
    assert count == 1 and found.splitlines() == ["18| row 18", "19| row 19", "20| row 20", "21| Total: 42", "22| row 22"]
    assert find_lines(doc, "missing") == ("", 0)
    found, count = find_lines(doc, "row 1", context=0)  # row 1, row 10..19
    assert count == 11 and found.startswith(" 1| row 1\n...\n10| row 10")


def test_an_edit_returns_its_changed_lines():
    doc = "\n".join(f"line {n}" for n in range(1, 31))
    edited, spans = apply_edits(doc, [Edit("line 10", "line ten"), Edit("line 25", "line 25\nline 25b")])
    shown = changed_lines(edited, spans).splitlines()
    assert shown[:5] == [" 8| line 8", " 9| line 9", "10| line ten", "11| line 11", "12| line 12"]
    assert shown[5] == "..." and "26| line 25b" in shown and shown[-1] == "28| line 27"
    # A large change is cut, and says where to read on.
    big, spans = apply_edits(doc, [Edit("line 1\n", "x" * 100 + "\n" + ("y" * 100 + "\n") * 40)])
    cut = changed_lines(big, spans)
    assert len(cut) < 1700 and cut.endswith("for the rest)")


def test_outlines_name_the_parts_with_their_lines():
    markdown = "# Plan\n\n## Goals\n- a\n```\n# not a heading\n```\n### Detail\n## Risks"
    assert outline("markdown", markdown) == [(1, "# Plan"), (3, "## Goals"), (8, "### Detail"), (9, "## Risks")]
    html = (
        "<html><head>\n<style>\n</style></head><body>\n<header class='top'>\n<h1>Pricing <em>plans</em></h1>\n"
        "<section id=\"faq\">\n<h2>FAQ</h2></section>\n<script>\n</script>"
    )
    assert outline("html", html) == [
        (2, "<style>"), (4, "<header>"), (5, "<h1> Pricing plans"), (6, '<section "faq">'), (7, "<h2> FAQ"),
        (8, "<script>"),
    ]
    react = "import x from 'y';\nconst COLORS = {};\nfunction Card({ a }) {\n}\nexport default function App() {\n}"
    assert outline("react", react) == [
        (2, "const COLORS = {};"), (3, "function Card({ a })"), (5, "export default function App()"),
    ]
    # Too many entries: the deepest level goes first.
    many = "\n".join(["# Top"] + [f"## Part {n}\n### Sub {n}" for n in range(20)])
    entries = outline("markdown", many)
    assert len(entries) == 21 and not any(label.startswith("###") for _, label in entries)


def test_artifact_tools_are_marked_and_their_large_arguments_never_kept():
    tools = build_artifact_tools("u", "a", lambda: None)
    assert [t.name for t in tools] == ["write_artifact", "edit_artifact", "read_artifact"]
    assert all(is_artifact_step(t.metadata) for t in tools)
    meta = {ARTIFACT: True}
    assert shown_input({"mode": "create", "title": "T", "content": "x" * 500}, meta) == {
        "mode": "create", "title": "T", "content_chars": 500,
    }
    assert shown_input({"artifact_id": "1", "edits": [{"old": "a", "new": "b"}] * 3, "note": "n"}, meta) == {
        "artifact_id": "1", "note": "n", "edits_count": 3,
    }
    assert shown_input({"content": "kept"}, {}) == {"content": "kept"}  # other tools: as they are
    # Results: the card's data without the agent's changed lines; a read or error: its first line.
    edited = json.dumps({"artifact_id": "1", "version": 2, "note": "n", "changed_lines": "1| a\n2| b"})
    assert json.loads(shown_output(edited, meta)) == {"artifact_id": "1", "version": 2, "note": "n"}
    assert shown_output("Error: Edit 1: not found.\n1| a", meta) == "Error: Edit 1: not found."
    assert shown_output("line one\nline two", {}) == "line one\nline two"


class _Tools:
    """The artifact tools on a stand-in service, by name."""

    def __init__(self, monkeypatch, content: str, type: str = "markdown"):
        from abyss_agents import artifacts

        self.content, self.edits, self.saved = content, None, content
        artifact = SimpleNamespace(id="a1", title="Doc", type=type, current_version=4)
        tools = self

        class Service:
            async def version(self, session, user_id, artifact_id, version=None, agent_id=None):
                return artifact, SimpleNamespace(version=4, content=tools.content, files=None, size=len(tools.content))

            async def edit(self, session, user_id, artifact_id, edits, *, note=None, stream_id=None, path=None, agent_id=None):
                tools.edits = edits
                tools.saved, spans = apply_edits(tools.content, edits)
                return artifact, changed_lines(tools.saved, spans)

            async def write(self, session, user_id, artifact_id, content, *, append=False, **_):
                tools.saved = (tools.saved if append else "") + content
                return artifact

            async def files(self, session, artifact):
                return tools.saved, {}

        class Session:
            async def commit(self):
                pass

        @asynccontextmanager
        async def session_factory():
            yield Session()

        monkeypatch.setattr(artifacts, "_service", Service())
        self.by_name = {t.name: t for t in build_artifact_tools("u", "a", session_factory)}

    async def call(self, name: str, **args) -> str:
        return await self.by_name[name].ainvoke(args)


async def test_read_artifact_reads_a_range_or_finds_text(monkeypatch):
    doc = "\n".join(f"line {n}" for n in range(1, 101))
    tools = _Tools(monkeypatch, doc)
    whole = await tools.call("read_artifact", artifact_id="a1")
    assert whole.startswith('"Doc" (markdown), version 4 of 4, ') and "100 lines. Line numbers" in whole
    assert whole.endswith("100| line 100")
    part = await tools.call("read_artifact", artifact_id="a1", start_line=40, end_line=42)
    assert "Lines 40-42." in part and part.splitlines()[1:] == [" 40| line 40", " 41| line 41", " 42| line 42"]
    tail = await tools.call("read_artifact", artifact_id="a1", start_line=99)
    assert tail.splitlines()[1:] == [" 99| line 99", "100| line 100"]
    assert "No lines 120-" in await tools.call("read_artifact", artifact_id="a1", start_line=120)
    found = await tools.call("read_artifact", artifact_id="a1", find="LINE 77")
    assert "1 line(s) contain 'LINE 77'" in found and " 77| line 77" in found and " 74| line 74" in found
    assert "No line contains 'nothing'" in await tools.call("read_artifact", artifact_id="a1", find="nothing")


async def test_edit_artifact_returns_the_card_and_the_changed_lines(monkeypatch):
    tools = _Tools(monkeypatch, "# Doc\n\nOld line\nEnd")
    result = json.loads(await tools.call(
        "edit_artifact", artifact_id="a1", edits=[{"old": "Old line", "new": "New line"}], note="Reworded",
    ))
    assert result == {
        "artifact_id": "a1", "title": "Doc", "type": "markdown", "version": 4, "note": "Reworded",
        "changed_lines": "1| # Doc\n2| \n3| New line\n4| End",
    }
    failed = await tools.call("edit_artifact", artifact_id="a1", edits=[{"old": "Old lines!", "new": "x"}], note="n")
    assert failed.startswith("Error: Edit 1: the text to replace wasn't found.") and "3| Old line" in failed


async def test_find_looks_only_within_the_range_given(monkeypatch):
    """A find with a range searches that range (a thread's agent asked for
    line 54 with find seven times and got the whole page's matches)."""
    tools = _Tools(monkeypatch, "\n".join(f"line {n}" for n in range(1, 101)))
    found = await tools.call("read_artifact", artifact_id="a1", start_line=70, end_line=79, find="line 7")
    assert "10 line(s) in lines 70-79 contain 'line 7'" in found
    numbers = [int(row.split("|")[0]) for row in found.splitlines()[1:]]
    assert numbers == list(range(70, 80))  # line 7 itself and the lines around the range: not shown
    none = await tools.call("read_artifact", artifact_id="a1", start_line=1, end_line=5, find="line 50")
    assert "No line in lines 1-5 contains 'line 50'" in none
    assert "No lines 120-" in await tools.call("read_artifact", artifact_id="a1", start_line=120, find="line")


def test_a_long_line_is_shown_around_the_match_never_crowded_out():
    """Minified code: the matching line always shows, around the match, with
    the columns shown; long lines around it show their start only."""
    lines = ["x" * 9000 for _ in range(5)] + ["y" * 5000 + "case'save':go()" + "z" * 5000]
    found, count = find_lines("\n".join(lines), "CASE'SAVE'")
    assert count == 1 and len(found) < 2500
    rows = found.splitlines()
    # The match at column 5,001, with 150 characters either side.
    assert rows[-1] == "6| [columns 4,851-5,150 of 10,015] " + "y" * 150 + "case'save':go()" + "z" * 135
    assert all(row.startswith(f"{n}| [columns 1-300 of 9,000] xxx") for n, row in zip(range(3, 6), rows))
    # The text after a [columns ...] header is exact: an edit can copy it.
    assert rows[-1].split("] ", 1)[1] in lines[5]


def test_a_cut_names_the_matching_lines_left_out():
    # A match every 8th line among lines too long to fit 8,000 characters' worth.
    lines = [f"{n} {'needle ' if n % 8 == 0 else ''}" + "w" * 380 for n in range(1, 201)]
    found, count = find_lines("\n".join(lines), "needle")
    assert count == 25 and "(cut: lines " in found and "also contain it -- read with start_line and end_line" in found
    shown = [int(row.split("|")[0]) for row in found.splitlines() if row.split("|")[0].strip().isdigit()]
    left = found.rsplit("(cut: lines ", 1)[1].split(" also")[0]
    # From the first match not shown: every match after the last line shown.
    first_left = next(n for n in range(shown[-1] + 1, 201) if n % 8 == 0)
    assert left.startswith(f"{first_left}, {first_left + 8}, ") and left.endswith(" more")
    # More matches than are shown, without a cut: the rest are named.
    few, count = find_lines("\n".join(f"hit {n}" for n in range(1, 21)), "hit", context=0)
    assert count == 20 and few.endswith("... (8 more: lines 13, 14, 15, 16, 17, 18, 19, 20)")


def test_an_edit_in_a_long_line_shows_the_part_it_changed():
    line = "a=1;" * 3000 + "b=2;" + "c=3;" * 3000
    edited, spans = apply_edits(f"start\n{line}\nend", [Edit("b=2;", "b=9;")])
    shown = changed_lines(edited, spans)
    assert shown.splitlines() == [
        "1| start",
        # 150 characters either side of the change, at column 12,001.
        "2| [columns 11,851-12,150 of 24,004] 1;" + "a=1;" * 37 + "b=9;" + "c=3;" * 36 + "c=",
        "3| end",
    ]


async def test_the_tools_report_code_that_doesnt_parse_and_the_card_never_shows_it(monkeypatch):
    page = "<script>\nfunction a(){return `<p>${1}</p>`}\n</script>"
    tools = _Tools(monkeypatch, page, type="html")
    broken = json.loads(await tools.call(
        "edit_artifact", artifact_id="a1", edits=[{"old": "</p>`}", "new": "</p>}"}], note="Oops",
    ))
    assert broken["version"] == 4  # saved all the same: an edit can fix it next
    note, problem = broken["problems"]
    assert note.startswith("Saved, but this code doesn't parse") and problem.startswith("index.html line 2, column ")
    # The chat's card: no changed lines, no problems.
    card = json.loads(shown_output(json.dumps(broken), {ARTIFACT: True}))
    assert "problems" not in card and "changed_lines" not in card
    fixed = json.loads(await tools.call(
        "edit_artifact", artifact_id="a1", edits=[{"old": "<p>${1}", "new": "<p>${2}"}], note="Two",
    ))
    assert "problems" not in fixed


async def test_a_part_appended_is_not_told_to_fix_code_still_to_come(monkeypatch):
    tools = _Tools(monkeypatch, "", type="react")

    async def write(content, mode):
        return json.loads(await tools.call("write_artifact", artifact_id="a1", mode=mode, content=content))

    first = await write("export default function App() {\n  return (\n    <div>\n", "replace")
    assert first["problems"][0].startswith("Saved, but this code doesn't parse")  # a whole write: fix now
    part = await write("      <h1>Hi</h1>\n", "append")  # still more to come: carry on
    assert part["problems"][0].startswith("Saved. The code doesn't parse yet") and "After the last part" in part["problems"][0]
    assert part["problems"][1].startswith("App.jsx line ")
    last = await write("    </div>\n  );\n}\n", "append")
    assert "problems" not in last  # complete: nothing to fix
    broken = await write("const x = ;\n", "append")  # a last part with a real mistake is still named
    assert broken["problems"][1].startswith("App.jsx line 8, column 9")


def test_the_chat_gets_a_card_and_never_the_page():
    sent = []
    projector = StreamProjector(sent.append)
    meta = {ARTIFACT: True, "langgraph_checkpoint_ns": ""}
    result = json.dumps({"artifact_id": "a1", "title": "Pricing", "type": "html", "version": 2, "note": "Blue header"})

    def run(run_id, args, output):
        projector.handle({"event": "on_tool_start", "name": "write_artifact", "run_id": run_id,
                          "metadata": meta, "data": {"input": args}})
        projector.handle({"event": "on_tool_end", "name": "write_artifact", "run_id": run_id,
                          "metadata": meta, "data": {"output": ToolMessage(output, tool_call_id=run_id)}})

    run("r1", {"mode": "create", "title": "Pricing", "type": "html", "content": "<html>" + "x" * 50_000}, result)
    run("r2", {"artifact_id": "a1"}, '"Pricing" (html), version 2 of 2, 50,006 characters. Line numbers...:\n1| <html>xxx')
    steps = [s for s in projector.reasoning_steps if s["step"] == "tool_call"]
    assert all(s["artifact"] for s in steps)
    assert json.loads(steps[0]["input"])["content_chars"] == 50_006 and "xxxx" not in steps[0]["input"]
    assert steps[0]["output"] == result  # the card's data
    assert "\n" not in steps[1]["output"]  # a read keeps only its first line
    events = [c for c in sent if c.get("event_type") in ("tool_start", "tool_end")]
    assert len(events) == 4 and all(c["data"]["artifact"] for c in events)


def test_the_prompt_says_when_to_use_artifacts_and_lists_this_threads():
    def row(id, title, type, updated):
        return SimpleNamespace(id=id, title=title, type=type, current_version=3, updated_at=datetime(2026, 12, 1, updated))

    page = "<html>\n<h1>Plans</h1>\n</html>"
    note = thread_artifacts_note([(row("a1", "Pricing page", "html", 9), page, None)])
    assert note == (
        "## Artifacts in this conversation\nOutlines: line number, then the part that starts there.\n"
        '- a1: "Pricing page" (html, version 3, 3 lines)\n  2: <h1> Plans'
    )
    assert thread_artifacts_note([]) == ""
    # Outlines for the three most recently changed only.
    rows = [(row(f"a{n}", f"Doc {n}", "markdown", n), "# Title", None) for n in range(1, 6)]
    outlined = [line for line in thread_artifacts_note(rows).splitlines() if line.startswith("  1:")]
    assert len(outlined) == 3 and "Doc 1\"" in thread_artifacts_note(rows)
    # A page in several files lists them, the outline being its entry's.
    split = thread_artifacts_note([(row("a1", "Pricing page", "html", 9), page, {"styles.css": "a\nb"})])
    assert '(html, version 3, index.html (3 lines), styles.css (2 lines))\n  2: <h1> Plans' in split
    prompt = build_parent_prompt("Role.", [], thread_artifacts=note)
    assert "## Artifacts\n" in prompt and "write_artifact" in prompt
    # How to build one well is the central guide, fetched before creating or rewriting one;
    # a change is an edit that needs no guide.
    assert 'get_visual_format("artifact")' in prompt and "one edit_artifact call" in prompt
    guide = spec_for("artifact")
    assert "Check it as you write it" in guide and "Don't read it back" in guide and "edit_artifact" in guide
    assert spec_for("live-preview") in guide  # the rules pages run under come with it
    assert prompt.endswith(note)  # last: it changes when an artifact is written
    assert "Artifacts in this conversation" not in build_parent_prompt("Role.", [])


def test_the_code_streams_to_the_chat_while_the_call_is_written():
    from langchain_core.messages import AIMessageChunk

    sent = []
    projector = StreamProjector(sent.append)
    page = "<html><body>" + "<p>Hello</p>" * 200 + "</body></html>"
    args = json.dumps({"mode": "create", "title": "Hello page", "type": "html", "content": page})

    def stream(name, text, index=0):
        pieces = [text[i:i + 37] for i in range(0, len(text), 37)]
        for n, piece in enumerate(pieces):
            chunk = AIMessageChunk(content="", tool_call_chunks=[
                {"name": name if n == 0 else None, "args": piece, "id": "c1" if n == 0 else None, "index": index},
            ])
            projector.handle({"event": "on_chat_model_stream", "run_id": "r1", "data": {"chunk": chunk},
                              "metadata": {"langgraph_node": "model", "langgraph_checkpoint_ns": ""}})

    stream("write_artifact", args)
    drafts = [c["data"] for c in sent if c.get("event_type") == "artifact_draft"]
    assert drafts and drafts[0]["title"] == "Hello page" and drafts[0]["tool"] == "write_artifact"
    assert drafts[0]["type"] == "html"  # the code is the last argument: its title and type come first
    assert drafts[0]["path"] == ""  # its entry; another file's path comes before the code too
    shown = "".join(d["text"] for d in drafts)
    assert page.startswith(shown) and len(shown) > len(page) * 0.8  # nearly all, in order, nothing repeated
    sent.clear()
    stream("search_web", json.dumps({"query": "x" * 2000}), index=1)  # other tools: never shown
    assert not [c for c in sent if c.get("event_type") == "artifact_draft"]


async def test_one_answer_makes_one_version():
    from database.models import Artifact, ArtifactVersion
    from services.artifact_service import ArtifactService

    class Session:
        """Just enough of a session: the current version row, and what's added."""
        def __init__(self, current):
            self.current, self.added = current, []

        async def execute(self, statement):
            return SimpleNamespace(scalar_one_or_none=lambda: self.current)

        def add(self, row):
            self.added.append(row)

        async def flush(self):
            pass

    artifact = Artifact(id="a1", current_version=1)
    v1 = ArtifactVersion(artifact_id="a1", version=1, content="<p>v1</p>", size=9, note="First", stream_id="run1")
    # The same answer changes it again (a fix after checking it): version 1 is amended.
    same = Session(v1)
    row = await ArtifactService()._add_version(same, artifact, "<p>fixed</p>", "Fix", "run1")
    assert row is v1 and not same.added and artifact.current_version == 1
    assert (v1.content, v1.size, v1.note) == ("<p>fixed</p>", 12, "First")
    # A later answer (the user asked for a change): version 2.
    later = Session(None)
    row = await ArtifactService()._add_version(later, artifact, "<p>v2</p>", "Blue", "run2")
    assert later.added == [row] and row.version == 2 and artifact.current_version == 2


def test_thumbnails_are_recognised_by_their_bytes_not_their_claimed_type():
    from services.artifact_service import image_type

    assert image_type(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert image_type(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    for not_an_image in (b"", b"<svg onload=alert(1)>", b"<html>", b"RIFF\x00\x00\x00\x00WAVE", b"GIF89a"):
        assert image_type(not_an_image) is None


class Writes:
    """A session that records what an UPDATE of artifacts sets: the values it
    stores (updated_at, kept as it is so lists keep the order of edits, left out)."""

    def __init__(self):
        self.values = []

    async def execute(self, statement):
        sets = {c.key: v for c, v in statement._values.items()}
        updated = sets.pop("updated_at")
        assert str(updated) == "artifacts.updated_at", "updated_at must be left as it is"
        self.values.append({k: getattr(v, "value", v) for k, v in sets.items()})


async def test_a_thumbnail_is_stored_only_for_the_current_version_of_a_page(monkeypatch):
    from database.models import Artifact
    from services.artifact_service import ArtifactService
    from utils.errors import ConflictError

    service = ArtifactService()
    jpeg = b"\xff\xd8\xff" + b"x" * 100
    page = Artifact(id="a1", type="html", current_version=3)

    async def get(session, user_id, artifact_id):
        return page
    monkeypatch.setattr(service, "get", get)

    writes = Writes()
    await service.save_thumbnail(writes, "u1", "a1", 3, jpeg)
    assert writes.values == [{"thumbnail": jpeg, "thumbnail_version": 3}]
    # An older version's picture would show as the current one.
    with pytest.raises(ConflictError, match="isn't the current version"):
        await service.save_thumbnail(writes, "u1", "a1", 2, jpeg)
    with pytest.raises(ArtifactError, match="JPEG, PNG or WebP"):
        await service.save_thumbnail(writes, "u1", "a1", 3, b"<svg/>")
    with pytest.raises(ArtifactError, match="at most"):
        await service.save_thumbnail(writes, "u1", "a1", 3, b"\xff\xd8\xff" + b"x" * 200_000)
    # Documents show their opening lines instead.
    page.type = "markdown"
    with pytest.raises(ArtifactError, match="Only pages and components"):
        await service.save_thumbnail(writes, "u1", "a1", 3, jpeg)
    assert len(writes.values) == 1  # nothing rejected was stored

    # Reading: only the picture of the version asked for.
    page.type, page.thumbnail_version = "html", 3

    class Session:
        async def execute(self, statement):
            return SimpleNamespace(scalar_one_or_none=lambda: jpeg)
    assert await service.thumbnail(Session(), "u1", "a1", 3) == jpeg
    assert await service.thumbnail(Session(), "u1", "a1", 4) is None


WORKBOOK = """{
  "filename": "Budget 2027",
  "sheets": [
    {
      "name": "Summary",
      "columns": [{"label": "Item"}, {"label": "Amount", "type": "currency", "currency": "INR"}],
      "rows": [
        ["Rent", 25000],
        ["Food", 12000.5],
        ["Notes", null]
      ]
    },
    {
      "name": "Q1",
      "columns": ["Month", {"label": "Spent", "type": "number"}],
      "rows": [["Jan", 1], {"Month": "Feb", "Spent": 2}]
    }
  ]
}
"""


def test_a_spreadsheet_is_a_workbook_the_viewer_can_show():
    from services.artifact_service import check_workbook

    check_workbook(WORKBOOK)  # labels or column objects, rows as lists or keyed by label
    bad = {
        '{"sheets": [': "isn't valid JSON (line 1",
        '{"sheets": []}': "No sheets",
        "[1, 2]": "No sheets",
        '{"sheets": [{"name": "A", "rows": []}]}': "Sheet 1 (A) has no columns",
        '{"sheets": [{"columns": [{"type": "text"}]}]}': 'column 1: give it a "label"',
        '{"sheets": [{"columns": [{"label": "x", "type": "money"}]}]}': "type 'money' isn't one of",
        '{"sheets": [{"columns": ["x"], "rows": [[1, 2]]}]}': "row 1 has 2 cells for 1 columns",
        '{"sheets": [{"columns": ["x"], "rows": [[{"f": "SUM(A1)"}]]}]}': "a cell is text, a number",
        '{"sheets": [{"columns": ["x"], "rows": "1,2"}]}': '"rows" must be a list',
        '{"sheets": [{"columns": ["x"], "rows": [5]}]}': "a row is a list of cells",
    }
    for content, why in bad.items():
        with pytest.raises(ArtifactError, match=__import__("re").escape(why)):
            check_workbook(content)
    with pytest.raises(ArtifactError, match="501 rows; at most 500 per sheet"):
        check_workbook(json.dumps({"sheets": [{"columns": ["x"], "rows": [[i] for i in range(501)]}]}))
    with pytest.raises(ArtifactError, match="at most 10"):
        check_workbook(json.dumps({"sheets": [{"columns": ["x"]}] * 11}))


CELLS_WORKBOOK = {
    "filename": "Household Budget",
    "sheets": [
        {
            "name": "Summary",
            "widths": [28, 16, None],
            "freeze": 4,
            "merges": ["A1:C1"],
            "cells": [
                [{"v": "Monthly Household Budget", "style": "title"}],
                [{"v": "Sample figures - replace with your own.", "style": "note"}],
                [],
                [{"v": "Category", "style": "header"}, {"v": "Budget", "style": "header"}, {"v": "Share", "style": "header"}],
                ["Rent", {"v": 25000, "fmt": "INR", "style": "input"}, {"f": "=B5/$B$7", "fmt": "percent"}],
                ["Food", {"v": 12000, "fmt": "INR", "style": "input"}, {"f": "B6/$B$7", "fmt": "percent", "decimals": 1}],
                [{"v": "Total", "style": "total"}, {"f": "=SUM(B5:B6)", "fmt": "INR", "style": "total"}, {"f": "=SUM(C5:C6)", "fmt": "percent"}],
            ],
        },
        {
            "name": "Jan-Mar Spending",
            "cells": [
                ["Rent", 25000, {"f": "=Summary!B5-B1"}, {"f": "='Jan-Mar Spending'!B1*2"}, {"f": "=IFERROR(B1/0,#N/A)"}],
                [None, {"v": "2026-01-15", "fmt": "date"}, {"f": "=XLOOKUP(\"Rent\",A1:A2,B1:B2,\"none\")"}, {"f": "=SUM(B:B)+1.5E+3"}, True],
            ],
        },
    ],
}


def test_a_spreadsheet_in_cells_has_working_formulas_formats_and_styles():
    from services.artifact_service import check_workbook

    check_workbook(json.dumps(CELLS_WORKBOOK))

    def broken(sheet: int, change) -> str:
        book = json.loads(json.dumps(CELLS_WORKBOOK))
        change(book["sheets"][sheet])
        return json.dumps(book)

    def cell(row: int, col: int, value):
        def change(sheet):
            sheet["cells"][row][col] = value

        return change

    bad = {
        broken(0, cell(4, 2, "=B5/B7")): 'text is always text; write a formula as {"f": "=B5/B7"}',
        broken(0, cell(4, 2, {"v": "=B5"})): 'put a formula in "f"',
        broken(0, cell(4, 2, {"f": "=VLOOKUPX(A1)"})): "VLOOKUPX() isn't a function the viewer can work out",
        broken(0, cell(4, 2, {"f": "=SUM(B5:B6"})): "unbalanced parentheses",
        broken(0, cell(4, 2, {"f": "=Budget!B5"})): "refers to sheet 'Budget', which isn't one of Summary, Jan-Mar Spending",
        broken(0, cell(4, 2, {"f": "=Jan-Mar Spending!B1"})): "Quote a name with spaces or dashes",
        broken(0, cell(4, 2, {"f": "=Total*2"})): "uses 'Total', which isn't a cell, a range or a function",
        broken(0, cell(4, 2, {"f": "=[Book1]Sheet1!A1"})): "uses [ ] or { }",
        broken(0, cell(4, 2, {"f": '="open'})): 'has an unclosed "text"',
        broken(0, cell(4, 2, {"f": "=C7*2"})): "A circular reference: Summary!C5 -> Summary!C7 -> Summary!C5.",
        broken(0, cell(4, 2, {"f": "=C5+1"})): "A circular reference: Summary!C5 -> Summary!C5.",
        broken(0, cell(4, 2, {"fmt": "money"})): "\"fmt\" 'money' isn't one of text, number, integer, percent, date or a currency code",
        broken(0, cell(4, 2, {"style": "fancy"})): "\"style\" 'fancy' isn't one of title, note, header, input, total, bold",
        broken(0, cell(4, 2, {"value": 1})): "'value' isn't a cell key",
        broken(0, cell(4, 2, {"v": "Jan 5", "fmt": "date"})): 'a date is "YYYY-MM-DD"',
        broken(0, cell(4, 2, {"v": 1, "decimals": 12})): '"decimals" is a whole number from 0 to 10',
        broken(0, cell(4, 2, [1])): "a cell is null, text, a number, true/false or an object",
        broken(0, lambda s: s.update(merges=["A1:B1", "B1:C1"])): "merge 'B1:C1' overlaps another merge",
        broken(0, lambda s: s.update(merges=["A1"])): "isn't a range like",
        broken(0, lambda s: s.update(merges=["A1:A1"])): "must cover two or more cells",
        broken(0, lambda s: s.update(freeze=9)): '"freeze" is how many top rows stay in view, from 0 to its 7 rows',
        broken(0, lambda s: s.update(widths=[500])): "a column width is from 2 to 100 characters",
        broken(0, lambda s: s.update(name="Q1/Q2")): "can't be an Excel sheet name",
        broken(0, lambda s: s.update(name="jan-mar spending")): 'Two sheets are named "Jan-Mar Spending"',
        broken(0, lambda s: s.pop("cells")): 'Sheet "Summary" has no "cells"',
        broken(1, lambda s: s["cells"].append([1] * 51)): "row 3 has 51 cells; at most 50",
    }
    for content, why in bad.items():
        with pytest.raises(ArtifactError, match=__import__("re").escape(why)):
            check_workbook(content)
    with pytest.raises(ArtifactError, match="501 rows; at most 500 per sheet"):
        check_workbook(json.dumps({"sheets": [{"name": "S", "cells": [[i] for i in range(501)]}]}))
    with pytest.raises(ArtifactError, match="at most 1,000"):
        check_workbook(json.dumps({"sheets": [{"name": "S", "cells": [[{"f": "=" + "+".join(["A1"] * 400)}]]}]}))
    # A long chain is fine (no recursion limit), and a loop through a range is found.
    chain = [[1]] + [[{"f": f"=A{r}+1"}] for r in range(1, 500)]
    check_workbook(json.dumps({"sheets": [{"name": "S", "cells": chain}]}))
    loop = {"sheets": [{"name": "S", "cells": [[1, {"f": "=SUM(A1:A3)"}], [2], [{"f": "=B1*2"}]]}]}
    with pytest.raises(ArtifactError, match=r"A circular reference: S!B1 -> S!A3 -> S!B1\."):
        check_workbook(json.dumps(loop))


def test_a_spreadsheets_outline_names_its_sheets():
    assert outline("spreadsheet", WORKBOOK) == [(5, 'sheet "Summary"'), (14, 'sheet "Q1"')]


async def test_a_spreadsheet_is_checked_on_every_save_and_never_appended(monkeypatch):
    from database.models import Artifact
    from services.artifact_service import ArtifactService

    service = ArtifactService()

    class Session:
        def add(self, row):
            pass

        async def flush(self):
            pass

        async def execute(self, statement):
            return SimpleNamespace(
                scalar_one_or_none=lambda: None, one_or_none=lambda: SimpleNamespace(content=WORKBOOK, files=None),
            )

    sheet = Artifact(id="s1", type="spreadsheet", current_version=1)
    async def locked(session, user_id, artifact_id, agent_id=None):
        return sheet
    monkeypatch.setattr(service, "_locked", locked)

    with pytest.raises(ArtifactError, match="saved whole"):
        await service.write(Session(), "u1", "s1", '], "x": 1}', append=True)
    with pytest.raises(ArtifactError, match="isn't valid JSON"):
        await service.write(Session(), "u1", "s1", "{not json", append=False)
    assert sheet.current_version == 1  # nothing saved
    await service.write(Session(), "u1", "s1", WORKBOOK, append=False)
    assert sheet.current_version == 2


async def test_a_pages_saved_data_is_text_kept_quietly_and_capped(monkeypatch):
    from constants import ARTIFACT_DATA_MAX_BYTES
    from database.models import Artifact
    from services.artifact_service import ArtifactService, data_size

    service = ArtifactService()
    page = Artifact(id="a1", type="react", current_version=2)

    async def get(session, user_id, artifact_id):
        return page
    monkeypatch.setattr(service, "get", get)

    writes = Writes()
    await service.save_data(writes, "u1", "a1", {"todos": '[{"t":"milk"}]', "theme": "dark"})
    assert writes.values == [{"data": {"todos": '[{"t":"milk"}]', "theme": "dark"}}]
    await service.save_data(writes, "u1", "a1", {})  # cleared
    assert writes.values[-1] == {"data": None}

    # Counted as the preview counts it: the UTF-8 bytes of keys and values.
    assert data_size({"k": "é", "₹": ""}) == 1 + 2 + 3
    await service.save_data(writes, "u1", "a1", {"k": "x" * (ARTIFACT_DATA_MAX_BYTES - 1)})
    with pytest.raises(ArtifactError, match="at most"):
        await service.save_data(writes, "u1", "a1", {"k": "x" * ARTIFACT_DATA_MAX_BYTES})
    for not_text in ([], "x", {"n": 1}, {"o": {"a": "b"}}, {"none": None}):
        with pytest.raises(ArtifactError, match="text keys and text values"):
            await service.save_data(writes, "u1", "a1", not_text)
    page.type = "spreadsheet"
    with pytest.raises(ArtifactError, match="Only pages and components"):
        await service.save_data(writes, "u1", "a1", {"a": "b"})
    assert len(writes.values) == 3  # nothing rejected was stored

    # Reading: {} when nothing is saved, and for types without a page.
    assert await service.data(None, "u1", "a1") == {}
    page.type = "html"

    class Session:
        def __init__(self, stored):
            self.stored = stored

        async def execute(self, statement):
            return SimpleNamespace(scalar_one_or_none=lambda: self.stored)
    assert await service.data(Session({"a": "b"}), "u1", "a1") == {"a": "b"}
    assert await service.data(Session(None), "u1", "a1") == {}


class _Versions:
    """A session holding one artifact's versions in memory: what the service's
    writes save (session.add), read back by _content."""

    def __init__(self, artifact, content, files=None):
        from database.models import ArtifactVersion

        self.artifact = artifact
        self.rows = {1: ArtifactVersion(artifact_id=artifact.id, version=1, content=content, files=files, size=0)}

    def add(self, row):
        self.rows[row.version] = row

    async def flush(self):
        pass

    @property
    def current(self):
        return self.rows[self.artifact.current_version]

    def install(self, monkeypatch, service):
        async def locked(session, user_id, artifact_id, agent_id=None):
            return self.artifact

        async def content(session, artifact_id, version):
            row = self.rows[version]
            return row.content, dict(row.files or {})
        monkeypatch.setattr(service, "_locked", locked)
        monkeypatch.setattr(service, "_content", content)


async def test_a_page_in_several_files_is_written_edited_and_read_by_path(monkeypatch):
    from constants import ARTIFACT_MAX_CHARS, ARTIFACT_MAX_FILES
    from database.models import Artifact
    from services.artifact_service import ArtifactService

    service = ArtifactService()
    page = Artifact(id="a1", type="html", current_version=1)
    store = _Versions(page, "<link rel=stylesheet href=styles.css>")
    store.install(monkeypatch, service)

    # A new file; the entry is unchanged and the size counts every file.
    await service.write(store, "u", "a1", "body { color: red; }", append=False, path="styles.css")
    assert (store.current.version, store.current.content) == (2, "<link rel=stylesheet href=styles.css>")
    assert store.current.files == {"styles.css": "body { color: red; }"}
    assert store.current.size == len("<link rel=stylesheet href=styles.css>") + len("body { color: red; }")
    # Appended to, edited, and the entry named or not is the same file.
    await service.write(store, "u", "a1", "\nh1 { margin: 0; }", append=True, path="./styles.css")
    _, changed = await service.edit(store, "u", "a1", [Edit("red", "blue")], path="styles.css")
    assert store.current.files["styles.css"] == "body { color: blue; }\nh1 { margin: 0; }" and "blue" in changed
    await service.edit(store, "u", "a1", [Edit("stylesheet", "stylesheet")], path="index.html")
    await service.write(store, "u", "a1", "app();", append=False, path="js/app.js")
    assert sorted(store.current.files) == ["js/app.js", "styles.css"]
    # The older versions keep what they had.
    assert store.rows[2].files == {"styles.css": "body { color: red; }"}

    # Paths: relative, a kind the page can use, never the way out.
    for bad in ("../x.css", "/x.css", "x.py", "about.html", "a/b/c/d/e.css", ".env.js", "a//b.css", "a b.css"):
        with pytest.raises(ArtifactError, match="isn't a file this page can have"):
            await service.write(store, "u", "a1", "x", append=False, path=bad)
    with pytest.raises(ArtifactError, match="no file 'missing.css'.*Its files: js/app.js, styles.css"):
        await service.edit(store, "u", "a1", [Edit("a", "b")], path="missing.css")

    # Deleting: a file, never the entry.
    await service.remove_file(store, "u", "a1", "js/app.js", note="No script")
    assert list(store.current.files) == ["styles.css"]
    with pytest.raises(ArtifactError, match="entry and can't be deleted"):
        await service.remove_file(store, "u", "a1", "index.html")
    with pytest.raises(ArtifactError, match="no file 'js/app.js'"):
        await service.remove_file(store, "u", "a1", "js/app.js")
    await service.remove_file(store, "u", "a1", "styles.css")
    assert store.current.files is None  # a single file again

    # Limits: the size is all files together; a number of files.
    before = page.current_version
    with pytest.raises(ArtifactError, match="all its files together"):
        await service.write(store, "u", "a1", "x" * ARTIFACT_MAX_CHARS, append=False, path="big.css")
    for n in range(ARTIFACT_MAX_FILES):
        await service.write(store, "u", "a1", "x", append=False, path=f"f{n}.css")
    with pytest.raises(ArtifactError, match=f"at most {ARTIFACT_MAX_FILES} files"):
        await service.write(store, "u", "a1", "x", append=False, path="one-more.css")
    assert page.current_version == before + ARTIFACT_MAX_FILES

    # Components import their own kinds of file; documents and workbooks are one file.
    page.type = "react"
    await service.write(store, "u", "a1", "export const x = 1;", append=False, path="f0.css")
    for n in range(1, ARTIFACT_MAX_FILES):
        await service.remove_file(store, "u", "a1", f"f{n}.css")
    await service.write(store, "u", "a1", "export const x = 1;", append=False, path="components/Header.tsx")
    with pytest.raises(ArtifactError, match="ending in .jsx, .tsx, .js, .ts, .css, .json"):
        await service.write(store, "u", "a1", "x", append=False, path="logo.svg")
    page.type = "markdown"
    with pytest.raises(ArtifactError, match="Only pages and components can have more files"):
        await service.write(store, "u", "a1", "x", append=False, path="notes.md")


async def test_the_tools_name_the_files_and_read_one(monkeypatch):
    from abyss_agents import artifacts

    page = SimpleNamespace(id="a1", title="Shop", type="react", current_version=2)
    row = SimpleNamespace(
        version=2, content="import Header from './Header';\nexport default App;", size=0,
        files={"Header.jsx": "export default function Header() {}"},
    )

    class Service:
        async def version(self, session, user_id, artifact_id, version=None, agent_id=None):
            return page, row

    @asynccontextmanager
    async def session_factory():
        yield None

    monkeypatch.setattr(artifacts, "_service", Service())
    tools = {t.name: t for t in build_artifact_tools("u", "a", session_factory)}
    whole = await tools["read_artifact"].ainvoke({"artifact_id": "a1"})
    assert "files: App.jsx (2 lines), Header.jsx (1 lines). Reading App.jsx:" in whole and "./Header" in whole
    header = await tools["read_artifact"].ainvoke({"artifact_id": "a1", "path": "Header.jsx"})
    assert "Reading Header.jsx:" in header and "function Header" in header
    missing = await tools["read_artifact"].ainvoke({"artifact_id": "a1", "path": "Footer.jsx"})
    assert missing == "Error: there's no file 'Footer.jsx' in version 2; its files: App.jsx, Header.jsx."
    # A new one starts with its entry.
    created = await tools["write_artifact"].ainvoke(
        {"mode": "create", "title": "X", "type": "html", "path": "styles.css", "content": "a{}"},
        config={"configurable": {"thread_id": "t1"}},
    )
    assert created.startswith("Error: create the artifact with its entry (index.html")
    deleting = await tools["write_artifact"].ainvoke({"mode": "delete", "artifact_id": "a1"})
    assert deleting == "Error: give the path of the file to delete."


async def test_the_tools_reach_only_the_running_agents_artifacts(monkeypatch):
    """An artifact belongs to the agent that wrote it: every read, write, edit
    and file delete the tools make is scoped to their own agent."""
    from abyss_agents import artifacts

    artifact = SimpleNamespace(id="a1", title="Page", type="markdown", current_version=1)
    scoped = []

    class Service:
        async def version(self, session, user_id, artifact_id, version=None, agent_id=None):
            scoped.append(("read", agent_id))
            return artifact, SimpleNamespace(version=1, content="hello", files=None, size=5)

        async def edit(self, session, user_id, artifact_id, edits, *, agent_id=None, **_):
            scoped.append(("edit", agent_id))
            return artifact, ""

        async def write(self, session, user_id, artifact_id, content, *, agent_id=None, **_):
            scoped.append(("write", agent_id))
            return artifact

        async def remove_file(self, session, user_id, artifact_id, path, *, agent_id=None, **_):
            scoped.append(("delete", agent_id))
            return artifact

        async def files(self, session, artifact):
            return "hello", {}

    class Session:
        async def commit(self):
            pass

    @asynccontextmanager
    async def session_factory():
        yield Session()

    monkeypatch.setattr(artifacts, "_service", Service())
    tools = {t.name: t for t in build_artifact_tools("u", "agent-7", session_factory)}
    await tools["read_artifact"].ainvoke({"artifact_id": "a1"})
    await tools["edit_artifact"].ainvoke({"artifact_id": "a1", "edits": [{"old": "hello", "new": "hi"}], "note": "n"})
    await tools["write_artifact"].ainvoke({"artifact_id": "a1", "mode": "replace", "content": "x"})
    await tools["write_artifact"].ainvoke({"artifact_id": "a1", "mode": "delete", "path": "notes.md"})
    assert scoped == [("read", "agent-7"), ("edit", "agent-7"), ("write", "agent-7"), ("delete", "agent-7")]

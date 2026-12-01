"""Artifacts: exact edits, how the agent reads them, and what the chat keeps of
their calls (abyss_agents/artifacts.py, services/artifact_service.py)."""
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import ToolMessage

from abyss_agents.artifacts import build_artifact_tools, thread_artifacts_note
from abyss_agents.prompts import build_parent_prompt
from abyss_agents.tool_display import ARTIFACT, is_artifact_step, shown_input
from abyss_agents.visual_specs import spec_for
from services.artifact_service import ArtifactError, Edit, apply_edits, numbered
from services.stream_projector import StreamProjector

PAGE = "<h1 style='color:red'>Hi</h1>\n<p>One</p>\n<p>Two</p>\n"


def test_edits_apply_in_order_as_one_change():
    edited = apply_edits(PAGE, [Edit("color:red", "color:blue"), Edit("<p>One</p>", "<p>First</p>")])
    assert edited == "<h1 style='color:blue'>Hi</h1>\n<p>First</p>\n<p>Two</p>\n"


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


def test_the_agent_reads_with_line_numbers():
    assert numbered("a\nb") == "1| a\n2| b"
    assert numbered("\n".join("x" * 12)).splitlines()[11] == "12| x"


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
    rows = [SimpleNamespace(id="a1", title="Pricing page", type="html", current_version=3)]
    note = thread_artifacts_note(rows)
    assert note == '## Artifacts in this conversation\n- a1: "Pricing page" (html, version 3)'
    assert thread_artifacts_note([]) == ""
    prompt = build_parent_prompt("Role.", [], thread_artifacts=note)
    assert "## Artifacts\n" in prompt and "write_artifact" in prompt
    # How to build one well is the central guide, fetched before writing or changing one.
    assert 'get_visual_format("artifact")' in prompt and "edit_artifact" not in prompt
    guide = spec_for("artifact")
    assert "Before saving, check it" in guide and "edit_artifact" in guide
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

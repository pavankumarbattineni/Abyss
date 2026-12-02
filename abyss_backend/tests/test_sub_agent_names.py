"""Sub-agent names under one agent must map to different tool names
(services/agent_service.py ensure_unique_sub_agent_names: create, add, rename)."""
import pytest

from services.agent_service import ensure_unique_sub_agent_names
from utils.errors import ConflictError


def test_different_names_pass():
    ensure_unique_sub_agent_names(["Researcher", "Copywriter", "Web Agent"])
    ensure_unique_sub_agent_names([])


@pytest.mark.parametrize("names", [["Researcher", "Researcher"], ["Web Agent", "web-agent"], ["Copy Writer", "copy_writer!"]])
def test_names_that_map_to_the_same_tool_are_refused(names):
    with pytest.raises(ConflictError, match=f'A sub-agent named "{names[0]}" already exists'):
        ensure_unique_sub_agent_names(names)

"""Personalization (Settings): what agents call the user and what they do,
saved on the user and added to the main agent's prompt only when set."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from abyss_agents.prompts import about_the_user, build_parent_prompt
from schemas.auth import UpdateSettingsRequest

NOW = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)


def test_section_only_with_something_set():
    assert about_the_user(None, None) == ""
    assert about_the_user("  ", "") == ""
    both = about_the_user("Pavan", "AI engineer building agent platforms")
    assert "Call them: Pavan" in both and "What they do (in their words): AI engineer" in both
    assert "Never steer" in both  # a context, not a topic to push
    assert "Call them" not in about_the_user(None, "Teacher")


def test_a_name_in_capitals_is_written_as_a_name():
    assert "Call them: Pavan Kumar\n" in about_the_user("PAVAN KUMAR", None)
    assert "Call them: AJ Smith\n" in about_the_user("AJ SMITH", None)  # initials stay
    assert "Call them: McDonald\n" in about_the_user("McDonald", None)  # typed with care: as typed
    assert "Call them: pavan\n" in about_the_user("pavan", None)


def test_section_comes_last_after_the_static_rules():
    base = build_parent_prompt("You are helpful.", [])
    personal = build_parent_prompt("You are helpful.", [], user_context=about_the_user("Pavan", None))
    assert "About the user" not in base
    # The static rules stay an unchanged (cacheable) prefix; the section follows them.
    assert personal.startswith(base.rstrip() + "\n\n## About the user")


def test_settings_tidy_limit_and_clear():
    req = UpdateSettingsRequest(preferred_name="  Pavan   Kumar ", about="AI\n\nengineer ")
    assert (req.preferred_name, req.about) == ("Pavan Kumar", "AI engineer")
    cleared = UpdateSettingsRequest(preferred_name="")
    assert cleared.preferred_name == "" and "preferred_name" in cleared.model_fields_set
    with pytest.raises(ValidationError):
        UpdateSettingsRequest(preferred_name="x" * 51)
    with pytest.raises(ValidationError):
        UpdateSettingsRequest(about="y" * 401)

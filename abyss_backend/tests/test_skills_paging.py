"""The Skills list a page at a time (GET /skills, SkillService.list_skills): no
per-user limit, so the library is read in pages, newest first, optionally
searched by name or description."""
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from services.skill_service import SkillService, _escape_like
from utils.pagination import decode_cursor, encode_cursor


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _Session:
    def __init__(self, total, rows):
        self.total, self.rows = total, rows
        self.statements = []

    async def scalar(self, statement):
        self.statements.append(statement)
        return self.total

    async def execute(self, statement):
        self.statements.append(statement)
        return _Result(self.rows)


def _sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))


def _skill(day: int):
    return SimpleNamespace(id=f"s{day:02d}", updated_at=datetime(2026, 12, day, 9, 0))


async def test_a_full_page_has_a_cursor_to_the_next():
    rows = [(_skill(day), day % 3) for day in (20, 19, 18)]  # LIMIT 2 + 1 fetched 3: there is more
    db = _Session(7, rows)
    page, cursor, total = await SkillService().list_skills(db, "user-1", None, 2)
    assert [skill.id for skill, _ in page] == ["s20", "s19"] and total == 7
    assert decode_cursor(cursor) == (datetime(2026, 12, 19, 9, 0), "s19")
    listing = _sql(db.statements[1])
    assert "ORDER BY skills.updated_at DESC, skills.id DESC" in listing and "LIMIT 3" in listing


async def test_the_last_page_has_no_cursor():
    db = _Session(2, [(_skill(5), 0)])
    page, cursor, _ = await SkillService().list_skills(db, "user-1", None, 10)
    assert len(page) == 1 and cursor is None


async def test_the_next_page_starts_after_the_cursor():
    db = _Session(30, [])
    cursor = encode_cursor(datetime(2026, 12, 19, 9, 0), "s19")
    await SkillService().list_skills(db, "user-1", cursor, 10)
    listing = _sql(db.statements[1])
    assert "skills.updated_at < '2026-12-19 09:00:00'" in listing
    assert "skills.id < 's19'" in listing


async def test_search_matches_name_or_description_literally_and_counts_matches_only():
    db = _Session(1, [])
    await SkillService().list_skills(db, "user-1", None, 10, "  50%_off ")
    for statement in db.statements[:2]:  # the total and the page use the same filter
        compiled = statement.compile(dialect=postgresql.dialect())
        sql = str(compiled)
        assert "skills.name ILIKE" in sql and "skills.description ILIKE" in sql and " OR " in sql
        patterns = [value for value in compiled.params.values() if isinstance(value, str) and "off" in value]
        assert patterns == [r"%50\%\_off%", r"%50\%\_off%"]  # trimmed; % and _ match themselves
        assert compiled.params.get("user_id_1") == "user-1"


async def test_a_blank_search_lists_everything():
    db = _Session(4, [])
    await SkillService().list_skills(db, "user-1", None, 10, "   ")
    assert "LIKE" not in _sql(db.statements[1])


def test_escape_like_makes_wildcards_literal():
    assert _escape_like(r"a%b_c\d") == r"a\%b\_c\\d"


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"cursor": "x" * 201}, {"q": "q" * 201}])
def test_out_of_range_list_parameters_are_rejected(params):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routers import skills
    from utils.auth import get_current_user_flexible

    app = FastAPI()
    app.include_router(skills.router)
    app.dependency_overrides[get_current_user_flexible] = lambda: "user-1"
    assert TestClient(app).get("/skills", params=params).status_code == 422

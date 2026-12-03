from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from constants import SKILLS_PAGE_MAX, SKILLS_PAGE_SIZE
from database.session import get_async_session
from schemas.skill import SkillPage, SkillResponse, SkillUpsert
from services.skill_service import SkillService
from utils.auth import get_current_user, get_current_user_flexible
from utils.idempotency import idempotency_key, run_once

router = APIRouter(prefix="/skills", tags=["skills"])
skill_service = SkillService()


@router.post("", response_model=SkillResponse, status_code=status.HTTP_201_CREATED)
async def upsert_skill(
    request: SkillUpsert,
    response: Response,
    user_id: str = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
    key: str | None = Depends(idempotency_key),
):
    """Create a skill, or update one when `id` is given.

    Skills live in the user's library. With `agent_id` (Agent Studio) the
    skill is also assigned to that agent only; without it (the Skills screen)
    it is not assigned to any agent. An update reaches every agent the skill
    is assigned to from their next message.

    Args:
        request: id (omit to create), agent_id (optional), name, description
            and instructions.
        response: Set to 200 when an existing skill is updated.
        user_id: JWT-authenticated user ID (injected by dependency).
        db: Async database session (injected by dependency).

    Returns:
        The saved skill. 201 when created, 200 when updated.

    Raises:
        HTTPException 422: Invalid fields, unknown skill or agent, a name
            already used by this user.
    """
    async def save() -> SkillResponse:
        skill, created = await skill_service.upsert_skill(db, user_id, request)
        if not created:
            response.status_code = status.HTTP_200_OK
        count = await skill_service.agent_count(db, skill.id)
        return SkillResponse.model_validate(skill).model_copy(update={"agent_count": count})

    # Only a create needs a key (an update is the same however often it's sent):
    # a retried create (same Idempotency-Key) returns the same skill.
    if request.id:
        return await save()
    return await run_once(db, user_id, key, "skills.create", save, status.HTTP_201_CREATED)


@router.get("", response_model=SkillPage)
async def list_skills(
    q: Optional[str] = Query(None, max_length=200, description="Only skills whose name or description contains this."),
    cursor: Optional[str] = Query(None, max_length=200, description="next_cursor of the previous page."),
    limit: int = Query(SKILLS_PAGE_SIZE, ge=1, le=SKILLS_PAGE_MAX),
    user_id: str = Depends(get_current_user_flexible),
    db: AsyncSession = Depends(get_async_session),
):
    """One page of the user's skills library, most recently updated first.

    Args:
        q: Optional search (name or description, any case).
        cursor: The previous page's next_cursor (omit for the first page).
        limit: Skills per page.
        user_id: JWT or API-key authenticated user ID (injected by dependency).
        db: Async database session (injected by dependency).

    Returns:
        SkillPage: the skills (each with the number of agents it is assigned
        to), next_cursor (null on the last page) and total (how many match).
    """
    rows, next_cursor, total = await skill_service.list_skills(db, user_id, cursor, limit, q)
    return SkillPage(
        items=[SkillResponse.model_validate(skill).model_copy(update={"agent_count": count}) for skill, count in rows],
        next_cursor=next_cursor,
        total=total,
    )


@router.get("/{skill_id}", response_model=SkillResponse)
async def get_skill(
    skill_id: str,
    user_id: str = Depends(get_current_user_flexible),
    db: AsyncSession = Depends(get_async_session),
):
    """One of the user's skills, with its instructions.

    Raises:
        HTTPException 422: If not found or not owned by the user.
    """
    skill, count = await skill_service.get_skill(db, user_id, skill_id)
    return SkillResponse.model_validate(skill).model_copy(update={"agent_count": count})


@router.delete("/{skill_id}")
async def delete_skill(
    skill_id: str,
    user_id: str = Depends(get_current_user),
    db: AsyncSession = Depends(get_async_session),
):
    """Delete a skill from the library and unassign it from every agent.

    To remove a skill from one agent only, use DELETE /agents/{agent_id}/skills/{skill_id}.

    Args:
        skill_id: The skill's unique identifier.
        user_id: JWT-authenticated user ID (injected by dependency).
        db: Async database session (injected by dependency).

    Returns:
        Confirmation message including the skill name.

    Raises:
        HTTPException 422: If not found or not owned by the user.
    """
    name = await skill_service.delete_skill(db, user_id, skill_id)
    return {"message": f"Skill '{name}' deleted"}

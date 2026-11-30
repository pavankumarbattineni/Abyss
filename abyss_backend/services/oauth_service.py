"""Application session operations used by the authentication router."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import User
from schemas.auth import TokenPairResponse, UpdateSettingsRequest, UserResponse
from services.llm_credential_service import DEFAULT_CHOICES, validate_default_slot, validate_model_selection
from utils.jwt import REFRESH, create_access_token, create_refresh_token, decode_token


class OAuthService:
    """Manage Abyss users and stateless application token pairs."""

    def _issue_token_pair(self, user_id: str) -> TokenPairResponse:
        """Create an access token and refresh token for an application user.

        Args:
            user_id: Abyss user identifier to place in both token subjects.

        Returns:
            A signed application token pair.
        """
        return TokenPairResponse(
            access_token=create_access_token(user_id),
            refresh_token=create_refresh_token(user_id),
        )

    async def _get_active_user(self, session: AsyncSession, user_id: str) -> User:
        """Load an active user or raise a validation error.

        Args:
            session: Database session used for the lookup.
            user_id: Abyss user identifier.

        Returns:
            The active user record.

        Raises:
            ValueError: If the user does not exist or is inactive.
        """
        result = await session.execute(
            select(User).where(User.id == user_id, User.is_active == True)
        )
        user = result.scalar_one_or_none()
        if not user:
            raise ValueError("User not found")
        return user

    async def me(self, session: AsyncSession, user_id: str) -> UserResponse:
        """Return the public profile for an active user.

        Args:
            session: Database session used to load the profile.
            user_id: Abyss user identifier.

        Returns:
            Public user profile data.
        """
        user = await self._get_active_user(session, user_id)
        return _user_response(user)

    async def update_settings(
        self, session: AsyncSession, user_id: str, request: UpdateSettingsRequest
    ) -> UserResponse:
        """Update the user's settings (reasoning effort, selected model, personalization).

        Args:
            session: Database session used for the update.
            user_id: Abyss user identifier.
            request: The settings to change; fields left out stay as they are.

        Returns:
            The updated public user profile.

        Raises:
            ValueError: an unknown/inactive model, or no saved key for its provider.
        """
        user = await self._get_active_user(session, user_id)
        if request.reasoning_effort is not None:
            user.reasoning_effort = request.reasoning_effort
        # Personalization: a field sent empty is cleared.
        for field in ("preferred_name", "about"):
            if field in request.model_fields_set:
                setattr(user, field, getattr(request, field) or None)
        if request.llm_model_id is not None:
            # "default" / "default-1" / "default-2" are the platform's models;
            # any other model must be active and its provider's key saved.
            choice = request.llm_model_id
            if choice in DEFAULT_CHOICES:
                await validate_default_slot(session, DEFAULT_CHOICES[choice])
                user.llm_model_id = None
                user.llm_default_slot = DEFAULT_CHOICES[choice] or None
            else:
                await validate_model_selection(session, user_id, choice)
                user.llm_model_id = choice
                user.llm_default_slot = None
        await session.commit()
        await session.refresh(user)
        return _user_response(user)

    async def refresh(self, session: AsyncSession, refresh_token: str) -> TokenPairResponse:
        """Validate a refresh token and issue a replacement token pair.

        Args:
            session: Database session used to verify the user is active.
            refresh_token: Existing signed Abyss refresh token.

        Returns:
            A replacement access-token and refresh-token pair.

        Raises:
            ValueError: If the token is invalid or its user is inactive.
        """
        user_id = decode_token(refresh_token, REFRESH)
        await self._get_active_user(session, user_id)
        return self._issue_token_pair(user_id)


def _user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        reasoning_effort=user.reasoning_effort,
        # The picker's value: a model id, "default-1"/"default-2", or None (Default).
        llm_model_id=user.llm_model_id or (f"default-{user.llm_default_slot}" if user.llm_default_slot else None),
        preferred_name=user.preferred_name,
        about=user.about,
        created_at=user.created_at,
    )

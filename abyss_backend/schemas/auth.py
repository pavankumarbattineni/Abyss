"""Pydantic schemas used by authentication and session APIs."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

Effort = Literal["low", "medium", "high"]


class FirebaseTokenRequest(BaseModel):
    """Request body containing a Firebase ID token for token exchange."""

    id_token: str = Field(min_length=1)


class RefreshRequest(BaseModel):
    """Request body used to exchange a refresh token."""

    refresh_token: str = Field(min_length=1)


class UserResponse(BaseModel):
    """Public application user representation."""

    id: str
    username: Optional[str] = None
    email: EmailStr
    # Reasoning effort for all of the user's agents and chats (BYOK models).
    reasoning_effort: Effort = "medium"
    # The model used by all of the user's agents and chats; None = Default.
    llm_model_id: Optional[str] = None
    # Personalization: how agents address the user, and what they do.
    preferred_name: Optional[str] = None
    about: Optional[str] = None
    created_at: datetime


class UpdateSettingsRequest(BaseModel):
    """Partial update of the user's application settings: only fields sent change."""

    # Reasoning effort: low (the model's lowest level), medium or high.
    reasoning_effort: Optional[Effort] = None
    # The model for all of the user's agents and chats: a provider_models.id,
    # or "default" for the platform default.
    llm_model_id: Optional[str] = Field(default=None, min_length=1, max_length=36)
    # Personalization; "" clears a field (left out: unchanged).
    preferred_name: Optional[str] = Field(default=None, max_length=50)
    about: Optional[str] = Field(default=None, max_length=400)

    @field_validator("preferred_name", "about", mode="before")
    @classmethod
    def _tidy(cls, value):
        # Collapse runs of spaces/newlines; the length limit applies to the tidy text.
        return " ".join(value.split()) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _not_empty(self) -> "UpdateSettingsRequest":
        if not self.model_fields_set & {"reasoning_effort", "llm_model_id", "preferred_name", "about"}:
            raise ValueError("Send at least one setting to change")
        return self


class TokenPairResponse(BaseModel):
    """Application access and refresh token response."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"

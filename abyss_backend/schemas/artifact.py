from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from constants import ARTIFACT_TITLE_MAX_LENGTH

ArtifactType = Literal["html", "react", "markdown", "spreadsheet"]


class ArtifactSummary(BaseModel):
    """An artifact as listed (cards): no content, except a document's opening lines."""
    id: str
    title: str
    type: ArtifactType
    agent_id: str
    agent_name: str
    thread_id: str
    current_version: int
    size: int
    excerpt: Optional[str] = None
    # The version the stored thumbnail shows (GET /artifacts/{id}/thumbnail), if any.
    thumbnail_version: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class ArtifactListResponse(BaseModel):
    items: list[ArtifactSummary]
    # Pass back as `cursor` for the next page; None when there is no more.
    next_cursor: Optional[str] = None


class ArtifactVersionInfo(BaseModel):
    version: int
    note: Optional[str] = None
    size: int
    created_at: datetime


class ArtifactDetail(BaseModel):
    """An artifact with its version history (newest first), without content."""
    id: str
    title: str
    type: ArtifactType
    agent_id: str
    thread_id: str
    # Its thread was deleted: "Open in chat" starts a new one (POST /artifacts/{id}/chat).
    thread_deleted: bool = False
    current_version: int
    created_at: datetime
    updated_at: datetime
    versions: list[ArtifactVersionInfo]


class ArtifactChat(BaseModel):
    """The thread "Open in chat" opens the artifact in."""
    thread_id: str


class ArtifactContent(BaseModel):
    version: int
    # The entry file (index.html, App.jsx) of a page or component in several files.
    content: str
    # Its other files, path -> text; null for a single file.
    files: Optional[dict[str, str]] = None
    note: Optional[str] = None
    size: int
    created_at: datetime


class ArtifactRename(BaseModel):
    title: str = Field(min_length=1, max_length=ARTIFACT_TITLE_MAX_LENGTH)


class ArtifactRestore(BaseModel):
    version: int = Field(ge=1)

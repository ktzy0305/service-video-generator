from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

JobStatus = Literal[
    "pending", "in_progress", "completed", "failed", "cancelled", "expired"
]


class OpenRouterJob(BaseModel):
    id: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$")]
    polling_url: str
    status: JobStatus
    error: str | None = None
    generation_id: str | None = None
    unsigned_urls: list[str] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)
    expires_at: int | None = None
    usage: dict | None = None
    progress: float | None = None
    status_detail: str | None = None

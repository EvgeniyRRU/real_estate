from datetime import datetime

from pydantic import BaseModel


class TokenRead(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_at: datetime


class CurrentUserRead(BaseModel):
    id: int
    username: str


class AuthenticatedSession(BaseModel):
    token: str
    user: CurrentUserRead

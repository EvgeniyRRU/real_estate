from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.repositories.auth import SqlAlchemyAuthRepository
from app.schemas.auth import AuthenticatedSession
from app.services.auth import AuthService

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")
DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
BearerTokenDep = Annotated[str, Depends(oauth2_scheme)]


def get_auth_service(db: DatabaseDep) -> AuthService:
    return AuthService(SqlAlchemyAuthRepository(db))


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


async def get_current_session(token: BearerTokenDep, service: AuthServiceDep) -> AuthenticatedSession:
    session = await service.authenticate(token)
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return session


CurrentSessionDep = Annotated[AuthenticatedSession, Depends(get_current_session)]

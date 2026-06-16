from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.v1.dependencies import AuthServiceDep, CurrentSessionDep, get_auth_service
from app.schemas.auth import CurrentUserRead, TokenRead

router = APIRouter(prefix="/auth", tags=["auth"])
LoginFormDep = Annotated[OAuth2PasswordRequestForm, Depends()]


@router.post("/token", response_model=TokenRead)
async def login(form: LoginFormDep, service: AuthServiceDep) -> TokenRead:
    token = await service.login(form.username, form.password)
    if token is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


@router.get("/me", response_model=CurrentUserRead)
async def me(session: CurrentSessionDep) -> CurrentUserRead:
    return session.user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(session: CurrentSessionDep, service: AuthServiceDep) -> Response:
    await service.logout(session.token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["get_auth_service", "router"]

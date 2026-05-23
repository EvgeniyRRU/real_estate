from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.session import get_db

router = APIRouter(tags=["health"])

DatabaseDep = Annotated[Session, Depends(get_db)]


@router.get("/ping")
def ping() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(db: DatabaseDep) -> dict[str, str]:
    try:
        db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database is not ready",
        ) from exc

    return {"status": "ready"}

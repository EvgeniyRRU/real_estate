from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.repositories.uploads import AbstractUploadRepository, SqlAlchemyUploadRepository
from app.schemas.upload import UploadRead
from app.services.uploads import UploadService

router = APIRouter(tags=["uploads"])

DatabaseDep = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def get_upload_repository(db: DatabaseDep) -> AbstractUploadRepository:
    return SqlAlchemyUploadRepository(db)


UploadRepositoryDep = Annotated[
    AbstractUploadRepository,
    Depends(get_upload_repository),
]


def get_upload_service(uploads: UploadRepositoryDep, settings: SettingsDep) -> UploadService:
    return UploadService(uploads_repo=uploads, settings=settings)


UploadServiceDep = Annotated[UploadService, Depends(get_upload_service)]
UploadFileDep = Annotated[UploadFile, File()]


@router.post(
    "/upload",
    response_model=UploadRead,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image(file: UploadFileDep, service: UploadServiceDep) -> UploadRead:
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only image uploads are supported",
        )

    try:
        return UploadRead.model_validate(await service.save(file))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty",
        ) from exc

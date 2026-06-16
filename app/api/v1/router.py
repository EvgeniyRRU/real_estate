from fastapi import APIRouter, Depends

from app.api.v1.advertisement_generation import router as advertisement_generation_router
from app.api.v1.auth import router as auth_router
from app.api.v1.dependencies import get_current_session
from app.api.v1.health import router as health_router
from app.api.v1.image_processing import router as image_processing_router
from app.api.v1.normalization import router as normalization_router
from app.api.v1.real_estates import router as real_estates_router
from app.api.v1.uploads import router as uploads_router

router = APIRouter(prefix="/v1")
router.include_router(health_router)
router.include_router(auth_router)

protected_router = APIRouter(dependencies=[Depends(get_current_session)])
protected_router.include_router(advertisement_generation_router)
protected_router.include_router(image_processing_router)
protected_router.include_router(normalization_router)
protected_router.include_router(real_estates_router)
protected_router.include_router(uploads_router)
router.include_router(protected_router)

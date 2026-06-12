from fastapi import APIRouter

from app.api.v1.advertisement_generation import router as advertisement_generation_router
from app.api.v1.health import router as health_router
from app.api.v1.image_processing import router as image_processing_router
from app.api.v1.normalization import router as normalization_router
from app.api.v1.real_estates import router as real_estates_router
from app.api.v1.uploads import router as uploads_router

router = APIRouter(prefix="/v1")
router.include_router(advertisement_generation_router)
router.include_router(health_router)
router.include_router(image_processing_router)
router.include_router(normalization_router)
router.include_router(real_estates_router)
router.include_router(uploads_router)

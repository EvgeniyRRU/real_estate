from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI

from app.api.router import router as api_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.middleware.logging import RequestLoggingMiddleware

configure_logging(get_settings())
logger = structlog.get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Log API process startup and shutdown."""
    logger.info("application_started")
    yield
    logger.info("application_stopped")


app = FastAPI(title="Diplome API", lifespan=lifespan)
app.add_middleware(RequestLoggingMiddleware)
app.include_router(api_router)

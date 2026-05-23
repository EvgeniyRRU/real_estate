from fastapi import FastAPI

from app.api.router import router as api_router

app = FastAPI(title="Diplome API")
app.include_router(api_router)

from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.errors import register_error_handlers
from app.logger import logger
from app.routers import extract, health


@asynccontextmanager
async def lifespan(app:FastAPI):
    # startup
    # eagerly load settings and validate settings as the app starts up
    try:
        settings = get_settings()
        logger.info(f"Settings loaded successfully: {settings}")
    except Exception as e:
        logger.critical(f"Error loading settings: {e}")
        raise
    yield

    # shutdown
    logger.info("Application is shutting down...")

app = FastAPI(
    title="Sabana Ai service",
    description="AI service API for sabana hiking gear rental.",
    version="1.0.0",
    lifespan=lifespan
)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(extract.router)

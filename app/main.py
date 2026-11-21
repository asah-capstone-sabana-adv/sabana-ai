from fastapi import FastAPI
from contextlib import asynccontextmanager
from app.config import get_settings
from app.routers import health
from app.logger import logger

@asynccontextmanager
async def lifespan(app:FastAPI):
    # startup
    # eagerly load settings and validate settings as the app starts up
    try:
        settings = get_settings()
        logger.info(f"Settings loaded successfully: {settings}")
    except Exception as e:
        logger.critical(f"Error loading settings: {e}")
        raise e
    yield

    # shutdown
    logger.info("Application is shutting down...")

app = FastAPI(
    title="Sabana Ai service",
    description="AI service API for sabana hiking gear rental.",
    version="1.0.0",
    lifespan=lifespan
)
app.include_router(health.router)

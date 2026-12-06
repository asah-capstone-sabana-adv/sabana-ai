from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.errors import register_error_handlers
from app.intent.router import get_router
from app.logger import logger
from app.matching.ranker import get_ranker
from app.routers import assistant, extract, health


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
    
    try:
        ranker = get_ranker()
        logger.info(f"Ranker loaded: {ranker.version}, t_auto={ranker.t_auto}, t_review={ranker.t_review}, top_k={ranker.top_k}")
    except Exception: # noqa: BLE001
        logger.opt(exception=True).critical("Gagal memuat ranker; layanan tetap jalan dengan readiness DOWN")
    
    try:
        router = get_router()
        logger.info(f"Router loaded: {router.version}, t_clarify={router.t_clarify}")
    except Exception: # noqa: BLE001
        logger.opt(exception=True).critical("Gagal memuat router; layanan tetap jalan dengan readiness DOWN")

    yield

    # shutdown
    logger.info("Application is shutting down...")

settings = get_settings()
docs = settings.enable_docs

app = FastAPI(
    title="Sabana Ai service",
    description="AI service API for sabana hiking gear rental.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if docs else None,
    redoc_url="/redoc" if docs else None,
    openapi_url="/openapi.json" if docs else None
)
register_error_handlers(app)
app.include_router(health.router)
app.include_router(extract.router)
app.include_router(assistant.router)

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.config import get_settings
from app.errors import register_error_handlers
from app.intent.router import get_router
from app.llm.gate import build_gate
from app.llm.metering import utcnow
from app.logger import logger
from app.matching.ranker import get_ranker
from app.observability import configure_tracing
from app.routers import assistant, extract, health
from app.services.assistant import AssistantDeps
from app.services.fs_client import FsClient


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

    tracer = configure_tracing(settings)

    http = httpx.AsyncClient()
    gate = None
    app.state.extraction_gate = None
    try:
        if settings.assistant_llm_enabled or settings.extraction_llm_enabled:
            gate = build_gate(settings, http)  # one gate, so both features share the model quotas
        if settings.extraction_llm_enabled:
            app.state.extraction_gate = gate
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).critical("Gerbang LLM tidak dibangun; asisten dan ekstraksi jalan tanpa LLM")
        gate = None

    try:
        if not settings.fs_base_url:
            logger.warning("FS_BASE_URL is not set; stock, recap, and order questions will answer with an error")
        app.state.assistant = AssistantDeps(
            router=get_router(),
            matcher=ranker,
            fs=FsClient(http, settings.fs_base_url or "http://fs-not-configured.invalid"),
            gate=gate if settings.assistant_llm_enabled else None,
            llm_enabled=settings.assistant_llm_enabled,
            deadline_s=settings.assistant_deadline_s,
            now=utcnow,
            split_enabled=settings.assistant_split_enabled,
        )
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).critical("Asisten tidak dibangun; endpoint menjawab 503")

    yield

    # shutdown
    await http.aclose()
    await asyncio.to_thread(tracer.shutdown)  # sends buffered traces; blocks up to the SDK timeout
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

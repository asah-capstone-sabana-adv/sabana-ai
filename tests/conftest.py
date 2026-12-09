import os

# Harus dijalankan sebelum app diimpor, karena main.py memanggil get_settings()
# saat import. Tanpa ini, Settings() gagal karena AI_API_KEY belum ada.
# Panjangnya 39 karakter, jadi lolos batas minimum 32 di config.py.
os.environ["AI_API_KEY"] = "test-key-" + "0123456789" * 3
os.environ["ENABLE_DOCS"] = "false"
# Tests never send traces, even when a local .env holds Langfuse keys (tests/test_observability.py
# builds its own tracer on an in-memory exporter).
os.environ["LANGFUSE_TRACING_ENABLED"] = "false"

from app.intent.router import get_router
from app.matching.ranker import get_ranker

get_ranker()
try:
    get_router()
except FileNotFoundError:
    pass  # router.joblib is written by `train_router --lock`; test_intent_router reports it missing

FROM python:3.12-slim

# uv dari image resmi. Cek `uv --version` lokalmu dan samakan tag-nya.
COPY --from=ghcr.io/astral-sh/uv:0.11.25 /uv /usr/local/bin/uv

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    TZ=Asia/Jakarta \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# 1) dependency dulu, supaya layer ini ter-cache selama lock tidak berubah
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project

# 2) user non-root, dan folder log yang bisa ditulis (loguru menulis logs/app.log)
RUN useradd --create-home --uid 1000 appuser \
 && mkdir -p /app/logs && chown appuser:appuser /app/logs

# 3) kode aplikasi (paling sering berubah, jadi paling akhir)
COPY --chown=appuser:appuser app ./app

USER appuser
EXPOSE 8001

# image slim tidak punya curl, jadi pakai python
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:${PORT:-8001}/health/ready')" || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8001}"]
"""Fake FS backend for the pre-MVP curl test (ASST-12).

Serves the fixtures in `tests/fixtures/fs/` at the same paths as the FS read routes
(`/api/v1/items/{id}`, `/api/v1/orders`, `/api/v1/orders/{id}`, `/api/v1/recaps/daily`) and
rejects requests without an Authorization header.

Run: uv run uvicorn --factory scripts.fake_fs:create_app --port 4010
"""

from fastapi import FastAPI


def create_app() -> FastAPI:
    raise NotImplementedError

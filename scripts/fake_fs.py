"""Fake FS backend for the pre-MVP curl test (ASST-12).

Serves the fixtures in `tests/fixtures/fs/` at the same paths as the FS read routes
(`/api/v1/items/{id}`, `/api/v1/orders`, `/api/v1/orders/{id}`, `/api/v1/recaps/daily`) and
rejects requests without an Authorization header.

Run: uv run uvicorn --factory scripts.fake_fs:create_app --port 4010
"""

import json
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "fs"
EMPTY_PAGE = {"data": [], "pagination": {"page": 1, "limit": 100, "total_items": 0, "total_pages": 0}}
NOT_FOUND = {"code": "NOT_FOUND", "message": "tidak ada"}


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def require_authorization(authorization: str | None = Header(default=None)) -> None:
    if not (authorization or "").lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="token asisten wajib")


def create_app() -> FastAPI:
    app = FastAPI(title="Fake FS", dependencies=[Depends(require_authorization)])

    @app.get("/api/v1/items/{item_id}")
    def item(item_id: str):
        data = fixture("item_tnd03.json")
        if item_id != data["data"]["id_alat"]:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return data

    @app.get("/api/v1/orders")
    def orders():
        return EMPTY_PAGE

    @app.get("/api/v1/orders/{order_id}")
    def order(order_id: str):
        return fixture("order_detail.json")

    @app.get("/api/v1/recaps/daily")
    def recap():
        return fixture("recap_daily.json")

    return app

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.extract import CatalogItem


# enums
class AssistantStatus(StrEnum):
    ANSWERED = "answered"
    CLARIFY = "clarify"
    REJECTED = "rejected"
    ERROR = "error"


class AssistantFunction(StrEnum):
    CARI_STOK = "cari_stok"
    INFO_ALAT = "info_alat"
    REKAP_HARIAN = "rekap_harian"
    CARI_PESANAN = "cari_pesanan"
    DAFTAR_ANOMALI = "daftar_anomali"
    BRIEFING = "briefing"
    KONDISI_STOK = "kondisi_stok"


class AnsweredBy(StrEnum):
    TEMPLATE = "template"
    LLM = "llm"


# Request
class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500, description="Pertanyaan pegawai, maksimal 500 karakter.")
    today: date | None = None
    catalog_version: datetime
    catalog: list[CatalogItem] = Field(min_length=1, max_length=500, description="Daftar alat dari backend.")


# Response
class DataRow(BaseModel):
    label: str
    value: str


class DataCard(BaseModel):
    function: AssistantFunction
    as_of: datetime = Field(description="Waktu data diambil dari backend.")
    rows: list[DataRow] = Field(max_length=5, description="Baris yang ditampilkan, maksimal 5.")
    total_rows: int = Field(ge=0, description="Jumlah baris sebelum dipotong.")
    truncated: bool = Field(description="True bila baris dipotong dari total_rows.")


class Option(BaseModel):
    label: str
    query: str = Field(description="Teks pertanyaan yang dikirim bila tombol diketuk.")


class AskMeta(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    request_id: str
    function: AssistantFunction | None
    args: dict[str, Any]
    answered_by: AnsweredBy
    router_confidence: float | None = Field(ge=0, le=1)


class AskResponse(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    status: AssistantStatus
    answer: str
    data: DataCard | None
    options: list[Option] = Field(default_factory=list)
    meta: AskMeta

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


# enums
class ItemFlag(StrEnum):
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    ITEM_NOT_FOUND = "ITEM_NOT_FOUND"
    QUANTITY_MISSING = "QUANTITY_MISSING"
    ATTRIBUTE_MISSING = "ATTRIBUTE_MISSING"

class DraftWarning(StrEnum):
    NAME_MISSING = "NAME_MISSING"
    PICKUP_DATE_PAST = "PICKUP_DATE_PAST"
    DURATION_UNCLEAR = "DURATION_UNCLEAR"
    LLM_SKIPPED = "LLM_SKIPPED"  # LLM seharusnya membaca chat ini tetapi dilewati atau keluarannya ditolak
    ITEMS_NOT_EXTRACTED = "ITEMS_NOT_EXTRACTED"  # semua tahap selesai dan daftar barang tetap kosong


# Request
class CatalogItem(BaseModel):
    model_config = ConfigDict(coerce_numbers_to_str=True)
    
    item_id: str
    name: str
    category: str
    capacity: str | None = None
    price_per_day: int | None = Field(default=None, ge=0, description="Price per day")
    price_3day: int | None = Field(default=None, ge=0, description="Price for 3 days") 


class ExtractOrderRequest(BaseModel):
    chat_text: str = Field(min_length=10, max_length=8000, description="The input text to extract information from.")
    today: date | None = None
    catalog_version: datetime
    catalog: list[CatalogItem] = Field(min_length=1, max_length=500, description="A list of catalog items to extract from the text.")


# Response
class CandidateItem(BaseModel):
    item_id: str
    name: str
    confidence: float = Field(ge=0, le=1, description="Confidence score of the extracted item.")

class DraftOrderItem(BaseModel):
    model_config = ConfigDict(
        json_schema_serialization_defaults_required=True,
    )
    raw_name: str
    item_id: str | None     # required but nullable: no default
    matched_name: str | None
    attribute: str | None
    quantity: int | None = Field(ge=1, description="Quantity of the item. Must be greater than or equal to 1.")
    confidence: float = Field(ge=0, le=1, description="Confidence score of the extracted item.")
    needs_review: bool = Field(description="Indicates whether the item needs review due to low confidence or missing information.")
    flags: list[ItemFlag] = Field(default_factory=list, description="List of flags indicating issues with the item.")
    candidates: list[CandidateItem] = Field(default_factory=list, max_length=3, description="List of candidate items that may match the extracted item.")

class OrderDraft(BaseModel):
    customer_name: str | None = None
    customer_phone: str | None = None
    customer_city: str | None = None
    pickup_date: date | None = None
    return_date: date | None = None
    mentioned_duration_days: int | None = None
    notes: str | None = None
    warnings: list[DraftWarning] = Field(default_factory=list)
    items: list[DraftOrderItem]

class ExtractionMeta(BaseModel):
    request_id: str
    model: str
    catalog_version: datetime
    processing_time_ms: int

class ExtractData(BaseModel):
    draft: OrderDraft
    meta: ExtractionMeta


class ExtractOrderResponse(BaseModel):
    data: ExtractData


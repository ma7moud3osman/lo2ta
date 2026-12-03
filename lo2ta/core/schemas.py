"""Wire format shared by the hub API and workers."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from lo2ta.core.models import StockStatus


class Offer(BaseModel):
    """One seller's offer as read from a store page or search result."""

    url: str | None = None  # defaults to the task URL (search results carry their own)
    title: str = ""
    seller_name: str = ""
    # True = sold by the store itself; False = marketplace third party; None = unknown.
    first_party: bool | None = None
    price_piasters: int = Field(gt=0)
    was_price_piasters: int | None = Field(default=None, gt=0)
    stock: StockStatus = StockStatus.UNKNOWN
    shipping_piasters: int | None = Field(default=None, ge=0)
    coupon_piasters: int | None = Field(default=None, ge=0)
    image_url: str | None = None
    brand: str | None = None
    model: str | None = None
    category_hint: str | None = None


class TaskOut(BaseModel):
    id: int
    kind: str
    site_domain: str
    adapter: str
    url: str
    payload: dict
    delivery_zone: str | None
    min_request_interval_s: int = 20
    lease_expires_at: datetime


class ResultIn(BaseModel):
    outcome: Literal["ok", "failed", "blocked"]
    offers: list[Offer] = []
    error: str | None = None


class LeaseRequest(BaseModel):
    adapters: list[str] | None = None  # adapters this worker has installed; None = all

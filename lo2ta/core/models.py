"""Data model (spec §7.9, §7.11; plan step 2).

Money is always stored as integer piasters (1 EGP = 100 piasters) to avoid float errors.
Enums are stored as plain strings so adding a value never needs a schema change.
"""

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    false as sa_false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes on every backend (SQLite drops tzinfo on read)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


NAMING = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(
        cls,
        native_enum=False,
        create_constraint=False,
        length=32,
        values_callable=lambda e: [m.value for m in e],
    )


class Role(enum.StrEnum):
    ADMIN = "admin"
    MEMBER = "member"


class Category(enum.StrEnum):
    ELECTRONICS = "electronics"
    APPLIANCES = "appliances"
    GROCERY = "grocery"
    FASHION = "fashion"


ALL_CATEGORIES = [c.value for c in Category]


class SellerType(enum.StrEnum):
    FIRST_PARTY = "first_party"
    TRUSTED = "trusted"
    THIRD_PARTY = "third_party"


class MatchStatus(enum.StrEnum):
    CONFIRMED = "confirmed"
    AUTO = "auto"
    UNCERTAIN = "uncertain"


class StockStatus(enum.StrEnum):
    IN_STOCK = "in_stock"
    OUT_OF_STOCK = "out_of_stock"
    UNKNOWN = "unknown"


class TaskKind(enum.StrEnum):
    FETCH_PAGE = "fetch_page"  # one product page -> offers per seller
    FETCH_LISTING = "fetch_listing"  # search / category / deals page -> one offer per product


class TaskStatus(enum.StrEnum):
    PENDING = "pending"
    LEASED = "leased"
    DONE = "done"
    FAILED = "failed"


class AlertKind(enum.StrEnum):
    TARGET_REACHED = "target_reached"
    ALL_TIME_LOW = "all_time_low"
    LO2TA = "lo2ta"  # shared instant deal alert
    SEARCH_WATCH = "search_watch"  # a result of one of the user's search watches


class DealLevel(enum.StrEnum):
    INSTANT = "instant"  # sent at once to everyone subscribed to the category
    HELD = "held"  # would be instant, waiting for the admin to confirm a cross-store match
    DIGEST = "digest"  # a smaller deal; sent instantly like the rest (no daily digest any more)


class CandidateStatus(enum.StrEnum):
    PENDING = "pending"
    ADDED = "added"
    PARKED = "parked"  # generic adapter could not read it; listed for review


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[Role] = mapped_column(_enum(Role), default=Role.MEMBER)
    language: Mapped[str] = mapped_column(String(8), default="ar")
    # Categories that send this user shared alerts and the digest (spec §7.13).
    alert_categories: Mapped[list[str]] = mapped_column(JSON, default=lambda: list(ALL_CATEGORIES))
    shared_alerts_muted: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    watches: Mapped[list["Watch"]] = relationship(back_populates="user")


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    adapter: Mapped[str] = mapped_column(String(64))
    tier: Mapped[int] = mapped_column(Integer, default=1)
    needs_residential_ip: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_browser: Mapped[bool] = mapped_column(Boolean, default=False)
    # Minimum seconds between two requests to this site from one worker.
    min_request_interval_s: Mapped[int] = mapped_column(Integer, default=20)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_failure_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class TrustedSeller(Base):
    """Admin allowlist of official brand stores on marketplaces (spec §7.11)."""

    __tablename__ = "trusted_sellers"
    __table_args__ = (UniqueConstraint("site_id", "seller_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id", ondelete="CASCADE"))
    seller_key: Mapped[str] = mapped_column(String(200))
    seller_name: Mapped[str] = mapped_column(String(200))


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(500))
    category: Mapped[Category | None] = mapped_column(_enum(Category))
    brand: Mapped[str | None] = mapped_column(String(120))
    model: Mapped[str | None] = mapped_column(String(120), index=True)
    # Identity-defining variant attributes: storage, ram, colour, warranty, region, condition.
    variant: Mapped[dict] = mapped_column(JSON, default=dict)
    # Grocery unit pricing (spec §7.3): e.g. 500 + "g".
    unit_size: Mapped[int | None] = mapped_column(Integer)
    unit: Mapped[str | None] = mapped_column(String(8))
    # brand|model|storage|ram — candidates for cross-store matching share it (spec §7.3).
    match_key: Mapped[str | None] = mapped_column(String(200), index=True)
    # Last time other stores were searched for this product.
    cross_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    listings: Mapped[list["Listing"]] = relationship(back_populates="product")


class Listing(Base):
    """One store page + one seller (spec §7.11): each seller keeps its own price history."""

    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("site_id", "url", "seller_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    url: Mapped[str] = mapped_column(String(1000))
    # Normalised seller name; "" when the page names no seller.
    seller_key: Mapped[str] = mapped_column(String(200), default="")
    seller_name: Mapped[str] = mapped_column(String(200), default="")
    seller_type: Mapped[SellerType] = mapped_column(
        _enum(SellerType), default=SellerType.FIRST_PARTY
    )
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), index=True)
    match_status: Mapped[MatchStatus] = mapped_column(
        _enum(MatchStatus), default=MatchStatus.CONFIRMED
    )
    title: Mapped[str] = mapped_column(String(500), default="")
    image_url: Mapped[str | None] = mapped_column(String(1000))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    site: Mapped[Site] = relationship()
    product: Mapped[Product | None] = relationship(back_populates="listings")
    observations: Mapped[list["PriceObservation"]] = relationship(back_populates="listing")


class PriceObservation(Base):
    __tablename__ = "price_observations"
    __table_args__ = (Index("ix_price_observations_listing_time", "listing_id", "observed_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    observed_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    price_piasters: Mapped[int] = mapped_column(Integer)
    # The store's claimed "was" price — stored, never trusted (spec §7.4).
    was_price_piasters: Mapped[int | None] = mapped_column(Integer)
    stock: Mapped[StockStatus] = mapped_column(_enum(StockStatus), default=StockStatus.UNKNOWN)
    shipping_piasters: Mapped[int | None] = mapped_column(Integer)
    coupon_piasters: Mapped[int | None] = mapped_column(Integer)
    worker_id: Mapped[int | None] = mapped_column(ForeignKey("workers.id", ondelete="SET NULL"))

    listing: Mapped[Listing] = relationship(back_populates="observations")


class Watch(Base):
    __tablename__ = "watches"
    __table_args__ = (UniqueConstraint("user_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    target_price_piasters: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    user: Mapped[User] = relationship(back_populates="watches")
    product: Mapped[Product] = relationship()


class AlertLog(Base):
    """Every alert sent; used for de-duplication (spec §7.5). user_id NULL = shared alert."""

    __tablename__ = "alert_log"
    __table_args__ = (Index("ix_alert_log_dedup", "user_id", "listing_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    kind: Mapped[AlertKind] = mapped_column(_enum(AlertKind))
    price_piasters: Mapped[int] = mapped_column(Integer)
    sent_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # SHA-256 of the worker's bearer token; the token itself is never stored.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    # e.g. ["residential", "browser"]
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class Task(Base):
    """A unit of work leased to one worker at a time (spec §7.1)."""

    __tablename__ = "tasks"
    __table_args__ = (Index("ix_tasks_queue", "status", "not_before"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[TaskKind] = mapped_column(_enum(TaskKind), default=TaskKind.FETCH_PAGE)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    url: Mapped[str] = mapped_column(String(1000))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[TaskStatus] = mapped_column(_enum(TaskStatus), default=TaskStatus.PENDING)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    not_before: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    # Workers that already failed this task; it is retried elsewhere first.
    failed_worker_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    lease_worker_id: Mapped[int | None] = mapped_column(
        ForeignKey("workers.id", ondelete="SET NULL")
    )
    lease_expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow, onupdate=utcnow)

    site: Mapped[Site] = relationship()


class Search(Base):
    """A cross-store search: free-text query from a user, or other stores for one product."""

    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger)
    query: Mapped[str] = mapped_column(String(300))
    # Set when searching other stores for an existing product (add-by-link follow-up).
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    tasks_total: Mapped[int] = mapped_column(Integer, default=0)
    tasks_done: Mapped[int] = mapped_column(Integer, default=0)
    listing_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    # Set when the search is a silent re-run of a search watch.
    watch_id: Mapped[int | None] = mapped_column(
        ForeignKey("search_watches.id", ondelete="CASCADE")
    )
    completed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class SearchWatch(Base):
    """Follow a whole kind of product (design: docs/superpowers/specs/2026-12-08-search-watches).

    Results whose title passes the rules are sent when they are a real discount or cost at most
    `max_price_piasters`.
    """

    __tablename__ = "search_watches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(100))
    queries: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Each group must match at least one of its words (lower-case, substring of the title).
    require_any: Mapped[list[list[str]]] = mapped_column(JSON, default=list)
    exclude: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Results cheaper than this are skipped (e.g. small generic mice in a large-mouse watch).
    min_price_piasters: Mapped[int | None] = mapped_column(Integer)
    max_price_piasters: Mapped[int | None] = mapped_column(Integer)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_run_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    user: Mapped[User] = relationship()


class MatchFeedback(Base):
    """A human answer to «same product?» — confirmed aliases and confirmed non-matches."""

    __tablename__ = "match_feedback"
    __table_args__ = (UniqueConstraint("listing_id", "product_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"))
    same: Mapped[bool] = mapped_column(Boolean)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)


class DealEvent(Base):
    """A real discount found by deal discovery (spec §7.5)."""

    __tablename__ = "deal_events"
    __table_args__ = (Index("ix_deal_events_level_time", "level", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    listing_id: Mapped[int] = mapped_column(ForeignKey("listings.id", ondelete="CASCADE"))
    category: Mapped[str | None] = mapped_column(String(32))
    level: Mapped[DealLevel] = mapped_column(_enum(DealLevel))
    price_piasters: Mapped[int] = mapped_column(Integer)
    reference_piasters: Mapped[int | None] = mapped_column(Integer)
    discount_pct: Mapped[int | None] = mapped_column(Integer)
    honesty_score: Mapped[int | None] = mapped_column(Integer)
    # e.g. {"kind": "below_reference"|"below_others"|"price_error", "other_listing_id": 3}
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    all_time_low: Mapped[bool] = mapped_column(Boolean, default=False)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    digested_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)

    listing: Mapped[Listing] = relationship()


class SiteCandidate(Base):
    """A store domain found by discovery or a user link, before/after probing (spec §7.2)."""

    __tablename__ = "site_candidates"

    id: Mapped[int] = mapped_column(primary_key=True)
    domain: Mapped[str] = mapped_column(String(255), unique=True)
    example_url: Mapped[str] = mapped_column(String(1000))
    source: Mapped[str] = mapped_column(String(32))  # "user" | "searxng"
    status: Mapped[CandidateStatus] = mapped_column(
        _enum(CandidateStatus), default=CandidateStatus.PENDING
    )
    reason: Mapped[str | None] = mapped_column(Text)
    reported_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Outbox(Base):
    """Telegram messages waiting to be sent. Persisted so restarts never lose an alert."""

    __tablename__ = "outbox"
    __table_args__ = (Index("ix_outbox_pending", "sent_at", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text)
    # Inline keyboard: [[{"text": ..., "data": ...}], ...]
    buttons: Mapped[list | None] = mapped_column(JSON)
    # Optional photo URL sent with the text as caption.
    photo_url: Mapped[str | None] = mapped_column(String(1000))
    # Text uses Telegram HTML (bold, links); every dynamic value in it is escaped.
    html: Mapped[bool] = mapped_column(Boolean, default=False, server_default=sa_false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)


class Setting(Base):
    """Hub-wide settings (e.g. delivery zone, residential fallback delay)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[object] = mapped_column(JSON, nullable=True)


# Defaults inserted by the first migration when missing.
DEFAULT_SETTINGS: dict[str, object] = {
    # Governorate/zone all prices are read for (spec §7.10); set by the owner.
    "delivery_zone": None,
    # How long a residential-only task waits before cloud workers may take it (spec §7.1).
    "residential_fallback_seconds": 3 * 60 * 60,
    # Lease length before an unfinished task returns to the queue.
    "lease_seconds": 10 * 60,
}

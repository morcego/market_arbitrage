from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        datetime: DateTime(timezone=True),
        Decimal: Numeric(12, 2),
        dict[str, Any]: JSONB,
    }


class Entity(Base):
    __abstract__ = True
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    synthetic: Mapped[bool] = mapped_column(default=False)


class Product(Entity):
    __tablename__ = "products"
    gtin: Mapped[str] = mapped_column(unique=True)
    brand: Mapped[str]
    mpn: Mapped[str]
    name: Mapped[str]
    category: Mapped[str] = mapped_column(index=True)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(9, 3))
    dimensions_cm: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now()
    )
    __table_args__ = (
        CheckConstraint("weight_kg>0 AND gtin ~ '^([0-9]{8}|[0-9]{12,14})$'"),
    )


class Marketplace(Entity):
    __tablename__ = "marketplaces"
    name: Mapped[str] = mapped_column(unique=True)
    country: Mapped[str] = mapped_column(index=True)
    currency: Mapped[str]
    base_url: Mapped[str]
    enabled: Mapped[bool] = mapped_column(default=True)
    __table_args__ = (
        CheckConstraint("country ~ '^[A-Z]{2}$' AND currency ~ '^[A-Z]{3}$'"),
    )


class Pricing:
    price: Mapped[Decimal]
    shipping: Mapped[Decimal]
    currency: Mapped[str]
    available: Mapped[bool]
    observed_at: Mapped[datetime] = mapped_column(index=True)


def valid_price() -> CheckConstraint:
    return CheckConstraint("price>0 AND shipping>=0 AND currency ~ '^[A-Z]{3}$'")


class Offer(Entity, Pricing):
    __tablename__ = "offers"
    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"), index=True)
    marketplace_id: Mapped[UUID] = mapped_column(ForeignKey("marketplaces.id"))
    external_id: Mapped[str]
    seller: Mapped[str]
    url: Mapped[str]
    condition: Mapped[str]
    __table_args__ = (
        UniqueConstraint("marketplace_id", "external_id"),
        valid_price(),
        CheckConstraint("condition IN ('new','used','refurbished')"),
    )


class PriceObservation(Entity, Pricing):
    __tablename__ = "observations"
    offer_id: Mapped[UUID] = mapped_column(ForeignKey("offers.id"))
    __table_args__ = (UniqueConstraint("offer_id", "observed_at"), valid_price())


class ExchangeRate(Entity):
    __tablename__ = "rates"
    base: Mapped[str]
    quote: Mapped[str]
    rate: Mapped[Decimal] = mapped_column(Numeric(16, 8))
    observed_at: Mapped[datetime]
    source: Mapped[str]
    __table_args__ = (
        UniqueConstraint("base", "quote", "observed_at", "synthetic"),
        CheckConstraint(
            "base<>quote AND rate>0 AND base ~ '^[A-Z]{3}$' AND quote ~ '^[A-Z]{3}$'"
        ),
    )


class Strategy(Base):
    __tablename__ = "strategy"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    settings: Mapped[dict[str, Any]]
    __table_args__ = (CheckConstraint("id=1"),)


class DiscoveryRun(Entity):
    __tablename__ = "discovery_runs"
    source: Mapped[str]
    destination: Mapped[str]
    calculated_at: Mapped[datetime]
    completed_at: Mapped[datetime]
    calculated: Mapped[int]
    eligible: Mapped[int]
    rejected: Mapped[dict[str, Any]]
    __table_args__ = (
        Index("latest_run", "synthetic", "source", "destination", "completed_at", "id"),
    )


class ArbitrageOpportunity(Entity):
    __tablename__ = "opportunities"
    run_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("discovery_runs.id", name="fk_discovery_run")
    )
    source_id: Mapped[UUID] = mapped_column(ForeignKey("offers.id"), index=True)
    destination_id: Mapped[UUID] = mapped_column(ForeignKey("offers.id"), index=True)
    calculated_at: Mapped[datetime]
    assumptions: Mapped[dict[str, Any]]
    currency: Mapped[str]
    selling_price: Mapped[Decimal] = mapped_column(Numeric)
    revenue: Mapped[Decimal] = mapped_column(Numeric)
    profit: Mapped[Decimal] = mapped_column(Numeric)
    landed_cost: Mapped[Decimal] = mapped_column(Numeric)
    margin: Mapped[Decimal] = mapped_column(Numeric)
    roi: Mapped[Decimal] = mapped_column(Numeric)
    break_even: Mapped[Decimal] = mapped_column(Numeric)
    max_purchase: Mapped[Decimal | None] = mapped_column(Numeric)
    eligible: Mapped[bool]
    __table_args__ = (
        CheckConstraint("source_id<>destination_id"),
        UniqueConstraint("run_id", "source_id", name="one_result_per_source"),
        Index("discovery", "calculated_at", "eligible", "profit"),
    )


class CollectionRun(Entity):
    __tablename__ = "collection_runs"
    completed_at: Mapped[datetime] = mapped_column(index=True)
    success: Mapped[bool]
    report: Mapped[dict[str, Any]]

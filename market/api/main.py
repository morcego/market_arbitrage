import csv
from collections.abc import Iterator
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field
from sqlalchemy import Select, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware

from market.adapters.feeds import CSVAdapter
from market.application.discovery import discover, latest_run, policy
from market.application.imports import ingest
from market.domain.catalog import Condition, Country, MarketData, ProductData, RateData
from market.domain.finance import Result, Simulation, StrategyConfiguration, calculate
from market.infrastructure.db import SessionFactory
from market.infrastructure.models import (
    ArbitrageOpportunity,
    CollectionRun,
    DiscoveryRun,
    ExchangeRate,
    Marketplace,
    Offer,
    PriceObservation,
    Product,
    Strategy,
)

app = FastAPI(title="Market Arbitrage", version="1.0")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
router = APIRouter(prefix="/api/v1")


def session() -> Iterator[Session]:
    with SessionFactory.begin() as db:
        yield db


DB = Annotated[Session, Depends(session, scope="function")]


@app.exception_handler(IntegrityError)
async def conflict(request: Request, exc: IntegrityError) -> JSONResponse:
    return JSONResponse({"detail": "Duplicate key or constraint violation"}, 409)


@app.exception_handler(OperationalError)
async def offline(request: Request, exc: OperationalError) -> JSONResponse:
    return JSONResponse({"detail": "Database unavailable"}, 503)


@app.exception_handler(csv.Error)
@app.exception_handler(ValueError)
async def invalid(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 422)


class EntityView(BaseModel):
    id: UUID
    synthetic: bool


class ProductView(ProductData, EntityView):
    gtin: str  # Keep legacy catalog entries readable.
    created_at: datetime
    updated_at: datetime


class MarketView(MarketData, EntityView):
    pass


class RateView(RateData, EntityView):
    pass


class PriceView(EntityView):
    price: Decimal
    currency: str
    shipping: Decimal
    observed_at: datetime
    available: bool


class OfferView(PriceView):
    product_id: UUID
    marketplace_id: UUID
    external_id: str
    seller: str
    url: str
    condition: Condition


class ObservationView(PriceView):
    offer_id: UUID


class OpportunityView(Result, EntityView):
    run_id: UUID | None
    calculated_at: datetime
    source_id: UUID
    destination_id: UUID
    assumptions: dict[str, Any]


class Page(BaseModel):
    limit: int = Field(50, ge=1, le=200)
    offset: int = Field(0, ge=0)
    descending: bool = False
    synthetic: bool | None = None

    def load(self, db: Session, q: Select[Any], model: Any, key: Any) -> list[Any]:
        if self.synthetic is not None:
            q = q.filter_by(synthetic=self.synthetic)
        return list(
            db.scalars(
                q.order_by(key.desc() if self.descending else key, model.id)
                .limit(self.limit)
                .offset(self.offset)
            )
        )


Paging = Annotated[Page, Depends()]


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready(db: DB) -> JSONResponse:
    if not db.scalar(text("select to_regclass('collection_runs') is not null")):
        return JSONResponse({"status": "migrations required"}, 503)
    return JSONResponse({"status": "ready"})


@router.post("/products", response_model=ProductView, status_code=201)
def add_product(data: ProductData, db: DB) -> Product:
    row = Product(
        **data.model_dump(exclude={"dimensions_cm"}),
        dimensions_cm=data.dimensions_cm.model_dump(mode="json"),
    )
    db.add(row)
    db.flush()
    return row


@router.get("/products", response_model=list[ProductView])
def products(
    db: DB,
    page: Paging,
    category: str | None = None,
    gtin: str | None = None,
    sort: Literal["name", "brand", "created_at"] = "name",
) -> list[Any]:
    q = select(Product)
    if category:
        q = q.filter_by(category=category)
    if gtin:
        q = q.filter_by(gtin=gtin)
    return page.load(db, q, Product, getattr(Product, sort))


@router.post("/marketplaces", response_model=MarketView, status_code=201)
def add_market(data: MarketData, db: DB) -> Marketplace:
    row = Marketplace(**data.model_dump(mode="json"))
    db.add(row)
    db.flush()
    return row


@router.get("/marketplaces", response_model=list[MarketView])
def markets(db: DB, page: Paging, country: Country | None = None) -> list[Any]:
    q = select(Marketplace)
    if country:
        q = q.filter_by(country=country)
    return page.load(db, q, Marketplace, Marketplace.name)


@router.post("/rates", response_model=RateView, status_code=201)
def rate(data: RateData, db: DB, synthetic: bool = False) -> ExchangeRate:
    row = ExchangeRate(synthetic=synthetic, **data.model_dump())
    db.add(row)
    db.flush()
    return row


@router.get("/offers", response_model=list[OfferView])
def offers(
    db: DB,
    page: Paging,
    product_id: UUID | None = None,
    marketplace_id: UUID | None = None,
    available: bool | None = None,
    sort: Literal["price", "observed_at"] = "price",
) -> list[Any]:
    q = select(Offer)
    if product_id:
        q = q.filter_by(product_id=product_id)
    if marketplace_id:
        q = q.filter_by(marketplace_id=marketplace_id)
    if available is not None:
        q = q.filter_by(available=available)
    return page.load(db, q, Offer, getattr(Offer, sort))


@router.get("/offers/{offer_id}/history", response_model=list[ObservationView])
def history(offer_id: UUID, db: DB, page: Paging) -> list[Any]:
    return page.load(
        db,
        select(PriceObservation).filter_by(offer_id=offer_id),
        PriceObservation,
        PriceObservation.observed_at,
    )


@router.post("/calculate")
def simulate(data: Simulation) -> Result:
    return calculate(data)


@router.get("/strategy")
def get_strategy(db: DB) -> StrategyConfiguration:
    return policy(db)


@router.put("/strategy")
def configure(data: StrategyConfiguration, db: DB) -> StrategyConfiguration:
    values = data.model_dump(mode="json")
    db.execute(
        insert(Strategy)
        .values(id=1, settings=values)
        .on_conflict_do_update(index_elements=["id"], set_={"settings": values})
    )
    return data


@router.post("/imports/csv")
def upload(
    db: DB,
    content: Annotated[bytes, Body(media_type="text/csv")],
    synthetic: bool = False,
) -> dict[str, int]:
    return ingest(db, CSVAdapter(content.decode()), synthetic)


class DiscoverySummary(BaseModel):
    run_id: UUID = Field(validation_alias="id")
    source: str
    destination: str
    synthetic: bool
    completed_at: datetime
    calculated_at: datetime
    calculated: int
    eligible: int
    rejected: dict[str, int]


@router.post("/opportunities/discover", response_model=DiscoverySummary)
def run(
    db: DB, source: Country = "DE", destination: Country = "BG", synthetic: bool = False
) -> DiscoveryRun:
    return discover(db, source, destination, synthetic)


@router.get("/discovery-runs/latest", response_model=DiscoverySummary | None)
def latest(
    db: DB, source: Country = "DE", destination: Country = "BG", synthetic: bool = False
) -> DiscoveryRun | None:
    return latest_run(db, source, destination, synthetic)


@router.get("/opportunities", response_model=list[OpportunityView])
def opportunities(
    db: DB,
    page: Paging,
    eligible: bool | None = True,
    run_id: UUID | None = None,
    latest: bool | None = None,
    source: Country = "DE",
    destination: Country = "BG",
    calculated_at: AwareDatetime | None = None,
    sort: Literal["profit", "margin", "roi", "calculated_at"] = "profit",
) -> list[Any]:
    synthetic = bool(page.synthetic)
    q = select(ArbitrageOpportunity).filter_by(synthetic=synthetic)
    if latest or (latest is None and not run_id and not calculated_at):
        if run_id or calculated_at:
            raise ValueError("latest conflicts with run_id or calculated_at")
        current = latest_run(db, source, destination, synthetic)
        if current is None:
            return []
        run_id = current.id
    if run_id:
        q = q.filter_by(run_id=run_id)
    if eligible is not None:
        q = q.filter_by(eligible=eligible)
    if calculated_at:
        q = q.filter_by(calculated_at=calculated_at)
    return page.load(db, q, ArbitrageOpportunity, getattr(ArbitrageOpportunity, sort))


class CollectionView(EntityView):
    completed_at: datetime
    success: bool
    report: dict[str, Any]


@router.get("/collections", response_model=list[CollectionView])
def collections(
    db: DB,
    synthetic: bool = False,
    limit: Annotated[int, Field(ge=1, le=200)] = 20,
    offset: Annotated[int, Field(ge=0)] = 0,
) -> list[CollectionRun]:
    return list(
        db.scalars(
            select(CollectionRun)
            .filter_by(synthetic=synthetic)
            .order_by(CollectionRun.completed_at.desc())
            .limit(limit)
            .offset(offset)
        )
    )


app.include_router(router)

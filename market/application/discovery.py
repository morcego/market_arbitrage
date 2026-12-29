from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from market.domain.finance import Quote, Simulation, StrategyConfiguration, calculate
from market.infrastructure.models import (
    ArbitrageOpportunity,
    ExchangeRate,
    Marketplace,
    Offer,
    Product,
    Strategy,
)


def policy(db: Session) -> StrategyConfiguration:
    row = db.get(Strategy, 1)
    return StrategyConfiguration.model_validate(row.settings if row else {})


def quote(offer: Offer) -> Quote:
    return Quote(currency=offer.currency, price=offer.price, shipping=offer.shipping)


def discover(db: Session, source: str, destination: str) -> dict[str, Any]:
    if source == destination:
        raise ValueError("countries must differ")
    strategy = policy(db)
    now = datetime.now(UTC)
    cutoff = now - timedelta(hours=strategy.max_age_hours)
    rates = list(
        db.scalars(
            select(ExchangeRate)
            .where(
                ExchangeRate.quote == strategy.currency,
                ExchangeRate.observed_at.between(cutoff, now),
            )
            .order_by(ExchangeRate.observed_at)
        )
    )
    targets: dict[UUID, list[Offer]] = defaultdict(list)
    sources = []
    query = (
        select(Offer, Product, Marketplace.country)
        .join(Product, Offer.product_id == Product.id)
        .join(Marketplace, Offer.marketplace_id == Marketplace.id)
        .where(Marketplace.enabled, Marketplace.country.in_([source, destination]))
    )
    for offer, product, country in db.execute(query):
        if country == source:
            sources.append((offer, product))
        else:
            targets[product.id].append(offer)

    rejected: Counter[str] = Counter()
    calculated = eligible = 0
    for buy, item in sources:
        for sell in targets[item.id]:
            if not buy.available or not sell.available:
                rejected["unavailable"] += 1
                continue
            if min(buy.observed_at, sell.observed_at) < cutoff:
                rejected["stale"] += 1
                continue
            if buy.condition != sell.condition:
                rejected["condition"] += 1
                continue
            fx = {
                r.base: r
                for r in rates
                if r.synthetic == buy.synthetic
                and r.base in (buy.currency, sell.currency)
            }
            data = Simulation(
                purchase=quote(buy),
                competition=quote(sell),
                weight_kg=item.weight_kg,
                rates={code: r.rate for code, r in fx.items()},
                strategy=strategy,
            )
            try:
                result = calculate(data)
            except ValueError as exc:
                rejected[str(exc)] += 1
                continue
            snapshot = data.model_dump(mode="json")
            snapshot.update(
                source_at=buy.observed_at.isoformat(),
                destination_at=sell.observed_at.isoformat(),
                rate_ids=[str(r.id) for r in fx.values()],
            )
            db.add(
                ArbitrageOpportunity(
                    source_id=buy.id,
                    destination_id=sell.id,
                    calculated_at=now,
                    assumptions=snapshot,
                    synthetic=buy.synthetic,
                    **result.model_dump(),
                )
            )
            calculated += 1
            eligible += result.eligible
    db.flush()
    return {
        "calculated_at": now,
        "calculated": calculated,
        "eligible": eligible,
        "rejected": rejected,
    }

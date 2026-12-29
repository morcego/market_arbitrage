from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from market.domain.finance import Quote, Simulation, StrategyConfiguration, calculate
from market.infrastructure.models import (
    ArbitrageOpportunity,
    DiscoveryRun,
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


def latest_run(
    db: Session, source: str, destination: str, synthetic: bool
) -> DiscoveryRun | None:
    return db.scalar(
        select(DiscoveryRun)
        .filter_by(source=source, destination=destination, synthetic=synthetic)
        .order_by(DiscoveryRun.completed_at.desc(), DiscoveryRun.id.desc())
        .limit(1)
    )


def discover(
    db: Session, source: str, destination: str, synthetic: bool = False
) -> DiscoveryRun:
    if source == destination:
        raise ValueError("countries must differ")
    strategy = policy(db)
    now = datetime.now(UTC)
    cutoff = now - timedelta(hours=strategy.max_age_hours)
    rates = {
        r.base: r
        for r in db.scalars(
            select(ExchangeRate)
            .where(
                ExchangeRate.synthetic == synthetic,
                ExchangeRate.quote == strategy.currency,
                ExchangeRate.observed_at.between(cutoff, now),
            )
            .distinct(ExchangeRate.base)
            .order_by(ExchangeRate.base, ExchangeRate.observed_at.desc())
        )
    }
    multipliers = {code: r.rate for code, r in rates.items()}
    multipliers[strategy.currency] = Decimal(1)

    # Rank delivered prices before applying the sale discount or rounding.
    references: dict[tuple[UUID, str], tuple[Decimal, str, str, Offer]] = {}
    incomplete: set[tuple[UUID, str]] = set()
    sources = []
    query = (
        select(Offer, Product, Marketplace)
        .join(Product, Offer.product_id == Product.id)
        .join(Marketplace, Offer.marketplace_id == Marketplace.id)
        .where(
            Marketplace.enabled,
            Marketplace.country.in_([source, destination]),
            Marketplace.synthetic == synthetic,
            Product.synthetic == synthetic,
            Offer.synthetic == synthetic,
        )
    )
    for offer, product, market in db.execute(query):
        if market.country == source:
            sources.append((offer, product))
            continue
        if not offer.available or not cutoff <= offer.observed_at <= now:
            continue
        key = (product.id, offer.condition)
        if offer.currency not in multipliers:
            incomplete.add(key)
            continue
        delivered = (offer.price + offer.shipping) * multipliers[offer.currency]
        candidate = (delivered, market.name, offer.external_id, offer)
        if key not in references or candidate[:3] < references[key][:3]:
            references[key] = candidate

    run_id = uuid4()
    rejected: Counter[str] = Counter()
    results = []
    for buy, item in sources:
        key = (item.id, buy.condition)
        if not buy.available:
            rejected["unavailable"] += 1
            continue
        if not cutoff <= buy.observed_at <= now:
            rejected["stale"] += 1
            continue
        if key in incomplete:
            rejected["incomplete_competitor_coverage"] += 1
            continue
        if key not in references:
            rejected["no_valid_competitor"] += 1
            continue
        sell = references[key][3]
        fx = {
            code: rates[code]
            for code in sorted({buy.currency, sell.currency})
            if code in rates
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
        results.append(
            ArbitrageOpportunity(
                run_id=run_id,
                source_id=buy.id,
                destination_id=sell.id,
                calculated_at=now,
                assumptions=snapshot,
                synthetic=synthetic,
                **result.model_dump(),
            )
        )

    # Only committed runs are visible, even when there are no results.
    run = DiscoveryRun(
        id=run_id,
        synthetic=synthetic,
        source=source,
        destination=destination,
        calculated_at=now,
        completed_at=datetime.now(UTC),
        calculated=len(results),
        eligible=sum(row.eligible for row in results),
        rejected=dict(rejected),
    )
    db.add(run)
    db.flush()
    db.add_all(results)
    db.flush()
    run.completed_at = datetime.now(UTC)
    return run

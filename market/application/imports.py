from typing import Any
from uuid import UUID

from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from market.domain.catalog import Adapter, Listing
from market.infrastructure.models import Marketplace, Offer, PriceObservation, Product


def price_fields(row: Listing) -> dict[str, Any]:
    return row.model_dump(
        include={"price", "shipping", "currency", "observed_at", "available"}
    )


def ingest(db: Session, adapter: Adapter, synthetic: bool = False) -> dict[str, int]:
    rows = list(adapter.listings())
    if not rows:
        raise ValueError("empty import")
    products = dict(
        db.execute(
            select(Product.gtin, Product.id).where(
                Product.synthetic == synthetic, Product.gtin.in_({r.gtin for r in rows})
            )
        )
        .tuples()
        .all()
    )
    markets = {
        m.name: m
        for m in db.scalars(
            select(Marketplace).where(
                Marketplace.synthetic == synthetic,
                Marketplace.name.in_({r.marketplace for r in rows}),
            )
        )
    }
    listings: dict[tuple[UUID, str], Listing] = {}
    for row in rows:
        market = markets.get(row.marketplace)
        if not market or market.currency != row.currency or row.gtin not in products:
            raise ValueError("unknown product, marketplace or currency mismatch")
        key = market.id, row.external_id
        existing = listings.get(key)
        if existing and (existing.gtin, existing.condition) != (
            row.gtin,
            row.condition,
        ):
            raise ValueError("listing identity changed")
        if not existing or row.observed_at > existing.observed_at:
            listings[key] = row

    # Insert missing identities first. Both phases acquire keys in a stable order.
    keys = sorted(listings)
    initial = []
    for key in keys:
        row = listings[key]
        initial.append(
            dict(
                product_id=products[row.gtin],
                marketplace_id=key[0],
                external_id=row.external_id,
                condition=row.condition,
                synthetic=synthetic,
                seller=row.seller,
                url=str(row.url),
                **price_fields(row),
            )
        )
    db.execute(
        insert(Offer).on_conflict_do_nothing(
            index_elements=["marketplace_id", "external_id"]
        ),
        initial,
    )
    locked = (
        select(Offer)
        .where(tuple_(Offer.marketplace_id, Offer.external_id).in_(keys))
        .order_by(Offer.marketplace_id, Offer.external_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    offers = {(o.marketplace_id, o.external_id): o for o in db.scalars(locked)}
    for key, offer in offers.items():
        row = listings[key]
        if (offer.product_id, offer.condition, offer.synthetic) != (
            products[row.gtin],
            row.condition,
            synthetic,
        ):
            raise ValueError("listing identity changed")
        if row.observed_at > offer.observed_at:
            offer.seller = row.seller
            offer.url = str(row.url)
            for name, value in price_fields(row).items():
                setattr(offer, name, value)

    history = [
        dict(
            offer_id=offers[markets[row.marketplace].id, row.external_id].id,
            synthetic=synthetic,
            **price_fields(row),
        )
        for row in rows
    ]
    db.flush()
    stmt = (
        insert(PriceObservation)
        .on_conflict_do_nothing(index_elements=["offer_id", "observed_at"])
        .returning(PriceObservation.id)
    )
    return {"received": len(rows), "inserted": len(db.scalars(stmt, history).all())}

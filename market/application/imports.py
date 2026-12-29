from typing import Any
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from market.domain.catalog import Adapter
from market.infrastructure.models import Marketplace, Offer, PriceObservation, Product


def ingest(db: Session, adapter: Adapter, synthetic: bool = False) -> dict[str, int]:
    db.execute(text("LOCK TABLE offers IN SHARE ROW EXCLUSIVE MODE"))
    products = {
        p.gtin: p.id for p in db.scalars(select(Product).filter_by(synthetic=synthetic))
    }
    markets = {
        m.name: m
        for m in db.scalars(select(Marketplace).filter_by(synthetic=synthetic))
    }
    offers = {(o.marketplace_id, o.external_id): o for o in db.scalars(select(Offer))}
    history: list[dict[str, Any]] = []
    for row in adapter.listings():
        market = markets.get(row.marketplace)
        if not market or market.currency != row.currency or row.gtin not in products:
            raise ValueError("unknown product, marketplace or currency mismatch")
        key = market.id, row.external_id
        offer = offers.get(key)
        price = row.model_dump(
            include={"price", "shipping", "currency", "observed_at", "available"}
        )
        if offer is None:
            offer = Offer(
                id=uuid4(),
                product_id=products[row.gtin],
                marketplace_id=market.id,
                external_id=row.external_id,
                condition=row.condition,
                synthetic=synthetic,
                seller=row.seller,
                url=str(row.url),
                **price,
            )
            db.add(offer)
            offers[key] = offer
        if offer.product_id != products[row.gtin] or offer.condition != row.condition:
            raise ValueError("listing identity changed")
        if row.observed_at > offer.observed_at:
            offer.seller = row.seller
            offer.url = str(row.url)
            for name, value in price.items():
                setattr(offer, name, value)
        history.append(dict(offer_id=offer.id, synthetic=synthetic, **price))
    if not history:
        raise ValueError("empty import")
    db.flush()
    stmt = (
        insert(PriceObservation)
        .on_conflict_do_nothing(index_elements=["offer_id", "observed_at"])
        .returning(PriceObservation.id)
    )
    return {"received": len(history), "inserted": len(db.scalars(stmt, history).all())}

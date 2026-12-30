import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError

import httpx
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from market.adapters.merchant import FeedError, MerchantAdapter, Plan, catalog, download
from market.application.discovery import policy
from market.application.imports import ingest
from market.domain.catalog import ProductData
from market.infrastructure.models import CollectionRun, Marketplace, Offer, Product


def sync_catalog(db: Session, products: dict[str, ProductData], plan: Plan) -> None:
    existing = {
        p.gtin: p
        for p in db.scalars(select(Product).where(Product.gtin.in_(products.keys())))
    }
    for gtin, data in products.items():
        product = existing.get(gtin)
        if product is None:
            db.add(
                Product(
                    **data.model_dump(exclude={"dimensions_cm"}),
                    dimensions_cm=data.dimensions_cm.model_dump(mode="json"),
                    synthetic=plan.synthetic,
                )
            )
        elif (
            product.synthetic != plan.synthetic
            or product.brand.casefold() != "lego"
            or product.mpn != data.mpn
            or product.weight_kg != data.weight_kg
        ):
            raise FeedError("catalog identity conflict")
    for feed in plan.feeds:
        market = db.scalar(select(Marketplace).filter_by(name=feed.name))
        if market is None:
            db.add(
                Marketplace(
                    **feed.model_dump(
                        mode="json", exclude={"location", "bearer", "shipping"}
                    ),
                    synthetic=plan.synthetic,
                )
            )
        elif (
            market.synthetic != plan.synthetic
            or market.country != feed.country
            or market.currency != feed.currency
            or not market.enabled
            or market.base_url.rstrip("/") != str(feed.base_url).rstrip("/")
        ):
            raise FeedError("marketplace conflict")
    db.flush()


def publish(
    db: Session,
    plan: Plan,
    products: dict[str, ProductData],
    feeds: list[MerchantAdapter],
) -> dict[str, Any]:
    # Serialize only collection publication, leaving network I/O outside transactions.
    db.execute(
        text("SELECT pg_advisory_xact_lock(724821, :dataset)"),
        {"dataset": int(plan.synthetic)},
    )
    cutoff = datetime.now(UTC) - timedelta(hours=policy(db).max_age_hours)
    sync_catalog(db, products, plan)
    report: dict[str, Any] = {}
    for adapter in feeds:
        first = adapter.rows[0]
        if first.observed_at < cutoff:
            raise FeedError("stale export")
        incoming = {r.external_id: r for r in adapter.rows}
        previous = (
            select(Offer)
            .join(Marketplace)
            .where(
                Marketplace.name == first.marketplace,
                Offer.external_id.startswith("lego:"),
            )
        )
        for old in db.scalars(previous):
            current = incoming.get(old.external_id)
            if not current or old.observed_at > current.observed_at:
                raise FeedError("incomplete or older snapshot")
            if old.observed_at == current.observed_at and (
                old.price,
                old.shipping,
                old.available,
            ) != (current.price, current.shipping, current.available):
                raise FeedError("conflicting snapshot")
        report[first.marketplace] = {
            **ingest(db, adapter, plan.synthetic),
            "ignored": adapter.ignored,
            "observed_at": first.observed_at.isoformat(),
        }
    matched = set.intersection(*({r.gtin for r in feed.rows} for feed in feeds))
    return {"feeds": report, "matched_all": len(matched), "catalog": len(products)}


def collect(
    folder: Path, plan: Plan, sessions: sessionmaker[Session], client: httpx.Client
) -> CollectionRun:
    stage = "catalog"
    try:
        products = catalog(folder)
        feeds = []
        for feed in plan.feeds:
            client.cookies.clear()
            stage = f"download {feed.name}"
            payload = download(folder, feed, client)
            stage = f"validate {feed.name}"
            feeds.append(MerchantAdapter(feed, products, payload))
        stage = "publish"
        with sessions.begin() as db:
            report = publish(db, plan, products, feeds)
            run = CollectionRun(
                completed_at=datetime.now(UTC),
                success=True,
                report=report,
                synthetic=plan.synthetic,
            )
            db.add(run)
        return run
    except (
        ValueError,
        OSError,
        ParseError,
        httpx.HTTPError,
        httpx.InvalidURL,
        csv.Error,
        SQLAlchemyError,
        OverflowError,
        LookupError,
    ) as exc:
        # HTTP errors and validation traces may contain signed URLs or private feed rows.
        report = {"stage": stage, "error": type(exc).__name__}
        if isinstance(exc, FeedError):
            report["reason"] = str(exc)
        if isinstance(exc, httpx.HTTPStatusError):
            report["status"] = exc.response.status_code
        with sessions.begin() as db:
            run = CollectionRun(
                completed_at=datetime.now(UTC),
                success=False,
                report=report,
                synthetic=plan.synthetic,
            )
            db.add(run)
        return run

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from market.application.discovery import policy
from market.application.imports import ingest
from market.domain.collection import Batch, CollectionError, Provider
from market.infrastructure.models import CollectionRun, Marketplace, Offer, Product


def sync_catalog(db: Session, batch: Batch, synthetic: bool) -> None:
    existing = {
        p.gtin: p
        for p in db.scalars(
            select(Product).where(Product.gtin.in_(batch.products.keys()))
        )
    }
    for gtin, data in batch.products.items():
        product = existing.get(gtin)
        if product is None:
            db.add(
                Product(
                    **data.model_dump(exclude={"dimensions_cm"}),
                    dimensions_cm=data.dimensions_cm.model_dump(mode="json"),
                    synthetic=synthetic,
                )
            )
        elif (
            product.synthetic != synthetic
            or product.brand.casefold() != data.brand.casefold()
            or product.mpn != data.mpn
            or product.weight_kg != data.weight_kg
        ):
            raise CollectionError("catalog identity conflict")
    for snapshot in batch.snapshots:
        feed = snapshot.market
        market = db.scalar(select(Marketplace).filter_by(name=feed.name))
        if market is None:
            db.add(
                Marketplace(
                    **feed.model_dump(
                        mode="json",
                        include={"name", "country", "base_url", "currency", "enabled"},
                    ),
                    synthetic=synthetic,
                )
            )
        elif (
            market.synthetic != synthetic
            or market.country != feed.country
            or market.currency != feed.currency
            or not market.enabled
            or market.base_url.rstrip("/") != str(feed.base_url).rstrip("/")
        ):
            raise CollectionError("marketplace conflict")
    db.flush()


def publish(
    db: Session,
    batch: Batch,
    synthetic: bool,
) -> dict[str, Any]:
    # Serialize only collection publication, leaving network I/O outside transactions.
    db.execute(
        text("SELECT pg_advisory_xact_lock(724821, :dataset)"),
        {"dataset": int(synthetic)},
    )
    cutoff = datetime.now(UTC) - timedelta(hours=policy(db).max_age_hours)
    sync_catalog(db, batch, synthetic)
    report: dict[str, Any] = {}
    for snapshot in batch.snapshots:
        first = snapshot.rows[0]
        if first.observed_at < cutoff:
            raise CollectionError("stale export")
        incoming = {r.external_id: r for r in snapshot.rows}
        previous = (
            select(Offer)
            .join(Marketplace)
            .where(
                Marketplace.name == first.marketplace,
                Offer.external_id.startswith(snapshot.namespace, autoescape=True),
            )
        )
        for old in db.scalars(previous):
            current = incoming.get(old.external_id)
            if not current or old.observed_at > current.observed_at:
                raise CollectionError("incomplete or older snapshot")
            if old.observed_at == current.observed_at and (
                old.price,
                old.shipping,
                old.available,
            ) != (current.price, current.shipping, current.available):
                raise CollectionError("conflicting snapshot")
        report[first.marketplace] = {
            **ingest(db, snapshot, synthetic),
            "ignored": snapshot.ignored,
            "observed_at": first.observed_at.isoformat(),
        }
    matched = set.intersection(
        *({r.gtin for r in feed.rows} for feed in batch.snapshots)
    )
    return {
        "feeds": report,
        "matched_all": len(matched),
        "catalog": len(batch.products),
    }


def collect(provider: Provider, sessions: sessionmaker[Session]) -> CollectionRun:
    try:
        batch = provider.fetch()
        with sessions.begin() as db:
            report = publish(db, batch, provider.synthetic)
            run = CollectionRun(
                completed_at=datetime.now(UTC),
                success=True,
                report=report,
                synthetic=provider.synthetic,
            )
            db.add(run)
        return run
    except (ValueError, SQLAlchemyError) as exc:
        report = {"stage": "publish", "error": type(exc).__name__}
        if isinstance(exc, CollectionError):
            report.update(stage=exc.stage, reason=str(exc))
            if exc.status is not None:
                report["status"] = exc.status
        with sessions.begin() as db:
            run = CollectionRun(
                completed_at=datetime.now(UTC),
                success=False,
                report=report,
                synthetic=provider.synthetic,
            )
            db.add(run)
        return run

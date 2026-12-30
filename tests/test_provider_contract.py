"""Exercise the collection contract without parsing a document or making requests."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from market.application.collection import collect
from market.domain.catalog import Listing, MarketData, ProductData
from market.domain.collection import Batch, CollectionError, Snapshot
from market.domain.pricing import Pricing

NOW = datetime(2025, 1, 1, tzinfo=UTC)


def test_price_boundaries():
    end = NOW + timedelta(days=1)
    terms = Pricing.model_validate(
        {"regular": "50", "sale": "40", "starts_at": NOW, "ends_at": end}
    )
    assert terms.at(NOW - timedelta(seconds=1)) == 50
    assert terms.at(NOW) == 40
    assert terms.at(end - timedelta(microseconds=1)) == 40
    assert terms.at(end) == 50
    with pytest.raises(ValueError):
        terms.at(NOW.replace(tzinfo=None))


@pytest.mark.parametrize(
    "data",
    [
        {"sale": "51"},
        {"sale": "0"},
        {"sale": "40", "starts_at": NOW},
        {"starts_at": NOW, "ends_at": NOW + timedelta(hours=1)},
        {"sale": "40", "starts_at": NOW, "ends_at": NOW},
        {"sale": "40", "starts_at": "2025-01-01", "ends_at": NOW},
    ],
)
def test_invalid_terms(data):
    with pytest.raises(ValueError):
        Pricing.model_validate({"regular": "50", **data})


@dataclass
class FixtureProvider:
    synthetic = True
    batch: Batch

    def fetch(self) -> Batch:
        return self.batch


@pytest.fixture
def batch():
    observed = datetime.now(UTC) - timedelta(minutes=5)
    item = ProductData.model_validate(
        {
            "gtin": "2999999999991",
            "brand": "LEGO",
            "category": "Toys",
            "mpn": "99991",
            "name": "Synthetic lab",
            "weight_kg": "1.2",
            "dimensions_cm": {"length": 32, "width": 28, "height": 12},
        }
    )
    snapshots = []
    for name, country, regular, sale, shipping in [
        ("source", "DE", 55, 45, 3),
        ("first", "BG", 110, None, 4),
        ("second", "BG", 120, 100, 2),
    ]:
        market = MarketData.model_validate(
            {
                "name": name,
                "country": country,
                "currency": "EUR",
                "base_url": f"https://{name}.example/",
            }
        )
        terms = Pricing.model_validate({"regular": regular, "sale": sale})
        row = Listing.model_validate(
            {
                "gtin": item.gtin,
                "marketplace": name,
                "seller": name,
                "external_id": "fixture:1",
                "condition": "new",
                "price": terms.at(observed),
                "currency": "EUR",
                "shipping": shipping,
                "observed_at": observed,
                "available": True,
                "url": market.base_url,
            }
        )
        snapshots.append(Snapshot(market, (row,), "fixture:"))
    return Batch({item.gtin: item}, tuple(snapshots))


def test_independent_provider(api, batch):
    client, sessions = api
    report = collect(FixtureProvider(batch), sessions)
    assert report.success and report.report["matched_all"] == 1
    assert client.post("opportunities/discover?synthetic=true").json()["eligible"] == 1
    (result,) = client.get("opportunities?synthetic=true").json()
    assert (result["selling_price"], result["landed_cost"], result["profit"]) == (
        "96.90",
        "52.40",
        "34.66",
    )
    last = batch.snapshots[-1]
    renamed = last.rows[0].model_copy(update={"external_id": "fixture:2"})
    partial = replace(
        batch, snapshots=(*batch.snapshots[:-1], replace(last, rows=(renamed,)))
    )
    rejected = collect(FixtureProvider(partial), sessions)
    assert (
        not rejected.success
        and rejected.report["reason"] == "incomplete or older snapshot"
    )


def test_snapshot_identity(batch):
    first = batch.snapshots[0]
    with pytest.raises(CollectionError):
        replace(first, rows=first.rows * 2)
    with pytest.raises(CollectionError):
        replace(first, namespace="other:")
    with pytest.raises(CollectionError):
        replace(batch, snapshots=batch.snapshots[:-1])
    with pytest.raises(CollectionError):
        replace(batch, products={})

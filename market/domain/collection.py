"""Contracts shared by snapshot producers and the collection service."""

from dataclasses import dataclass
from typing import Protocol

from market.domain.catalog import Listing, MarketData, ProductData


class CollectionError(ValueError):
    """Only operator-safe messages may be included in collection reports."""

    def __init__(
        self, reason: str, *, stage: str = "publish", status: int | None = None
    ):
        super().__init__(reason)
        self.stage = stage
        self.status = status


@dataclass(frozen=True)
class Snapshot:
    market: MarketData
    rows: tuple[Listing, ...]
    namespace: str
    ignored: int = 0

    def __post_init__(self) -> None:
        if not self.namespace or not self.namespace.endswith(":"):
            raise CollectionError("expected a listing namespace")
        if not self.rows:
            raise CollectionError("no catalog matches")
        if any(
            not row.external_id.startswith(self.namespace)
            or row.external_id == self.namespace
            or row.marketplace != self.market.name
            or row.currency != self.market.currency
            or row.observed_at != self.rows[0].observed_at
            for row in self.rows
        ):
            raise CollectionError("inconsistent snapshot metadata")
        if len({row.external_id for row in self.rows}) != len(self.rows):
            raise CollectionError("duplicate listing identifier")

    def listings(self) -> tuple[Listing, ...]:
        return self.rows


@dataclass(frozen=True)
class Batch:
    products: dict[str, ProductData]
    snapshots: tuple[Snapshot, ...]

    def __post_init__(self) -> None:
        markets = [s.market for s in self.snapshots]
        if (
            sorted(m.country for m in markets) != ["BG", "BG", "DE"]
            or len({m.name for m in markets}) != 3
            or not all(m.enabled for m in markets)
        ):
            raise CollectionError("expected three distinct enabled DE/BG/BG sources")
        if any(gtin != data.gtin for gtin, data in self.products.items()):
            raise CollectionError("catalog GTIN mismatch")
        if any(
            row.gtin not in self.products
            for snapshot in self.snapshots
            for row in snapshot.rows
        ):
            raise CollectionError("unknown catalog product")


class Provider(Protocol):
    @property
    def synthetic(self) -> bool: ...

    def fetch(self) -> Batch: ...

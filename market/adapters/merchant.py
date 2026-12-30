"""Read operator-configured merchant exports. Product links are never fetched."""

import csv
import time
import tomllib
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Self
from xml.etree.ElementTree import Element, ParseError

import httpx
from defusedxml.ElementTree import fromstring
from pydantic import Field, SecretStr, model_validator

from market.domain.catalog import Listing, MarketData, ProductData
from market.domain.collection import Batch, CollectionError, Snapshot
from market.domain.finance import Money, Record
from market.domain.pricing import Pricing

G = "{http://base.google.com/ns/1.0}"
MAX_BYTES = 16 * 1024 * 1024


class FeedError(CollectionError):
    """Diagnostic containing only operator-safe text."""


class Feed(MarketData):
    location: SecretStr
    bearer: SecretStr | None = None
    shipping: Money | None = None


class Plan(Record):
    synthetic: bool = False
    interval_minutes: int = Field(default=360, ge=15, le=1440)
    feeds: list[Feed]

    @model_validator(mode="after")
    def validate_route(self) -> Self:
        if (
            sorted(f.country for f in self.feeds) != ["BG", "BG", "DE"]
            or len({f.name for f in self.feeds}) != 3
        ):
            raise FeedError("expected three distinct DE/BG/BG feeds")
        if len({f.location for f in self.feeds}) != 3 or not all(
            f.enabled for f in self.feeds
        ):
            raise FeedError("expected distinct enabled feeds")
        return self


def read_plan(folder: Path) -> Plan:
    with (folder / "feeds.toml").open("rb") as stream:
        return Plan.model_validate(tomllib.load(stream))


def catalog(folder: Path) -> dict[str, ProductData]:
    products = {}
    with (folder / "catalog.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, strict=True):
            product = ProductData.model_validate(
                {
                    "brand": "LEGO",
                    "category": "Toys",
                    "name": row["name"],
                    "mpn": row["mpn"],
                    "gtin": row["gtin"],
                    "weight_kg": row["weight_kg"],
                    "dimensions_cm": {
                        key: row[key] for key in ("length", "width", "height")
                    },
                }
            )
            if product.gtin in products or not product.mpn.isdecimal():
                raise FeedError("duplicate GTIN or invalid LEGO set number")
            products[product.gtin] = product
    if not products:
        raise FeedError("empty catalog")
    return products


def download(folder: Path, feed: Feed, client: httpx.Client) -> bytes:
    location = feed.location.get_secret_value()
    if not location.startswith("https://"):
        path = (folder / location).resolve()
        if (
            "://" in location
            or not path.is_relative_to(folder.resolve())
            or feed.bearer
        ):
            raise FeedError("expected HTTPS or local export")
        with path.open("rb") as stream:
            return stream.read(MAX_BYTES + 1)
    headers = {"Accept-Encoding": "identity"}
    if feed.bearer:
        headers["Authorization"] = "Bearer " + feed.bearer.get_secret_value()
    for attempt in range(3):
        try:
            with client.stream(
                "GET", location, headers=headers, follow_redirects=False
            ) as response:
                response.raise_for_status()
                data = bytearray()
                for chunk in response.iter_bytes(chunk_size=65536):
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise FeedError("feed exceeds size limit")
                return bytes(data)
        except httpx.HTTPStatusError as exc:
            if (
                exc.response.status_code not in (429, 500, 502, 503, 504)
                or attempt == 2
            ):
                raise
        except httpx.TransportError:
            if attempt == 2:
                raise
        time.sleep(2**attempt)
    raise RuntimeError("unreachable")


def field(item: Element, key: str) -> str:
    return (item.findtext(G + key) or item.findtext(key) or "").strip()


def amount(value: str, currency: str) -> str:
    number, unit = value.split()
    if unit != currency:
        raise FeedError("unexpected currency")
    return number


def pricing(item: Element, feed: Feed) -> Pricing:
    sale = field(item, "sale_price")
    period = field(item, "sale_price_effective_date")
    start, end = period.split("/") if period else (None, None)
    return Pricing.model_validate(
        {
            "regular": amount(field(item, "price"), feed.currency),
            "sale": amount(sale, feed.currency) if sale else None,
            "starts_at": start,
            "ends_at": end,
        }
    )


def shipping(item: Element, feed: Feed) -> str:
    if feed.shipping is not None:
        return str(feed.shipping)
    options = [
        node
        for node in item.findall(G + "shipping")
        if field(node, "country") == feed.country
    ]
    if len(options) != 1:
        raise FeedError("expected one domestic shipping option")
    return amount(field(options[0], "price"), feed.currency)


class MerchantAdapter:
    def __init__(self, feed: Feed, products: dict[str, ProductData], payload: bytes):
        if len(payload) > MAX_BYTES:
            raise FeedError("feed exceeds size limit")
        channel = fromstring(payload, forbid_dtd=True).find("channel")
        if channel is None:
            raise FeedError("expected RSS channel")
        observed = parsedate_to_datetime(channel.findtext("lastBuildDate") or "")
        self.rows: list[Listing] = []
        self.ignored = 0
        seen = set()
        approved_numbers = {product.mpn for product in products.values()}
        for item in channel.findall("item"):
            gtin = field(item, "gtin")
            product = products.get(gtin)
            if not product:
                if (
                    field(item, "brand").casefold() == "lego"
                    and field(item, "mpn") in approved_numbers
                ):
                    raise FeedError("approved set has missing or inconsistent GTIN")
                self.ignored += 1
                continue
            if (
                field(item, "brand").casefold() != "lego"
                or field(item, "mpn") != product.mpn
                or field(item, "is_bundle").lower() not in ("", "no", "false", "0")
                or field(item, "multipack") not in ("", "1")
                or len(item.findall(G + "gtin")) > 1
            ):
                raise FeedError("ambiguous LEGO identity")
            availability = field(item, "availability").replace(" ", "_").lower()
            if availability not in (
                "in_stock",
                "out_of_stock",
                "preorder",
                "backorder",
            ):
                raise FeedError("unknown availability")
            row = Listing.model_validate(
                {
                    "gtin": gtin,
                    "marketplace": feed.name,
                    "seller": feed.name,
                    "external_id": "lego:" + field(item, "id"),
                    "url": field(item, "link"),
                    "condition": field(item, "condition"),
                    "observed_at": observed,
                    "price": pricing(item, feed).at(observed),
                    "currency": feed.currency,
                    "shipping": shipping(item, feed),
                    "available": availability == "in_stock",
                }
            )
            if row.external_id == "lego:" or row.external_id in seen:
                raise FeedError("missing or duplicate identifier")
            seen.add(row.external_id)
            self.rows.append(row)
        if not self.rows:
            raise FeedError("no catalog matches")

    def listings(self) -> list[Listing]:
        return self.rows


@dataclass
class MerchantProvider:
    folder: Path
    plan: Plan
    client: httpx.Client

    @property
    def synthetic(self) -> bool:
        return self.plan.synthetic

    def fetch(self) -> Batch:
        stage = "catalog"
        try:
            products = catalog(self.folder)
            snapshots = []
            for feed in self.plan.feeds:
                self.client.cookies.clear()
                stage = f"download {feed.name}"
                payload = download(self.folder, feed, self.client)
                stage = f"validate {feed.name}"
                adapter = MerchantAdapter(feed, products, payload)
                market = MarketData.model_validate(
                    feed.model_dump(include=set(MarketData.model_fields))
                )
                snapshots.append(
                    Snapshot(
                        market, tuple(adapter.listings()), "lego:", adapter.ignored
                    )
                )
            return Batch(products, tuple(snapshots))
        except (
            ValueError,
            OSError,
            ParseError,
            httpx.HTTPError,
            httpx.InvalidURL,
            csv.Error,
            OverflowError,
            LookupError,
        ) as exc:
            # Do not expose signed URLs, credentials or validation inputs.
            reason = (
                str(exc) if isinstance(exc, CollectionError) else type(exc).__name__
            )
            status = (
                exc.response.status_code
                if isinstance(exc, httpx.HTTPStatusError)
                else None
            )
            raise CollectionError(reason, stage=stage, status=status) from None

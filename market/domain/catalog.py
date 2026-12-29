from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol

from pydantic import AwareDatetime, Field, HttpUrl, field_validator

from market.domain.finance import Currency, Quote, Rate, Record, Weight

Text = Annotated[str, Field(min_length=1, max_length=200)]
GTIN = Annotated[str, Field(pattern=r"^([0-9]{8}|[0-9]{12,14})$")]
Country = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]
Condition = Literal["new", "used", "refurbished"]


class Dimensions(Record):
    length: Weight
    width: Weight
    height: Weight


class ProductData(Record):
    gtin: GTIN
    brand: Text
    mpn: Text
    name: Text
    category: Text
    weight_kg: Weight
    dimensions_cm: Dimensions


class MarketData(Record):
    name: Text
    country: Country
    currency: Currency
    base_url: HttpUrl
    enabled: bool = True


class Timed(Record):
    observed_at: AwareDatetime

    @field_validator("observed_at")
    @classmethod
    def past(cls, value: datetime) -> datetime:
        if value > datetime.now(UTC):
            raise ValueError("future timestamp")
        return value.astimezone(UTC)


class RateData(Timed):
    base: Currency
    quote: Currency
    source: Text
    rate: Rate


class Listing(Quote, Timed):
    gtin: GTIN
    marketplace: Text
    external_id: Text
    seller: Text
    url: HttpUrl
    available: bool
    condition: Condition


class Adapter(Protocol):
    def listings(self) -> Iterable[Listing]: ...

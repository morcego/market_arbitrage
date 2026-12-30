"""Provider-independent price selection for a dated quote."""

from datetime import datetime
from decimal import Decimal
from typing import Self

from pydantic import AwareDatetime, model_validator

from market.domain.finance import Price, Record


class Pricing(Record):
    regular: Price
    sale: Price | None = None
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        if self.sale is not None and self.sale > self.regular:
            raise ValueError("sale exceeds regular price")
        if self.starts_at is None and self.ends_at is None:
            return self
        if (
            self.sale is None
            or self.starts_at is None
            or self.ends_at is None
            or self.starts_at >= self.ends_at
        ):
            raise ValueError("invalid sale period")
        return self

    def at(self, instant: datetime) -> Decimal:
        if instant.utcoffset() is None:
            raise ValueError("timezone required")
        if self.sale is None:
            return self.regular
        if (
            self.starts_at is not None
            and self.ends_at is not None
            and not self.starts_at <= instant < self.ends_at
        ):
            return self.regular
        return self.sale

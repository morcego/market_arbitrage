from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, localcontext
from decimal import Decimal as D
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Money = Annotated[D, Field(ge=0, max_digits=12, decimal_places=2)]
Price = Annotated[Money, Field(gt=0)]
Fraction = Annotated[D, Field(ge=0, lt=1, decimal_places=6)]
Rate = Annotated[D, Field(gt=0, max_digits=16, decimal_places=8)]
Weight = Annotated[D, Field(gt=0, max_digits=9, decimal_places=3)]
CENT = D("0.01")


class Record(BaseModel):
    model_config = ConfigDict(
        extra="forbid", frozen=True, allow_inf_nan=False, str_strip_whitespace=True
    )


class StrategyConfiguration(Record):
    currency: Currency = "EUR"
    min_profit: Money = D(25)
    min_margin: Fraction = D(".30")
    max_investment: Price = D(300)
    max_age_hours: int = Field(default=48, gt=0, le=87600)
    international_shipping: Money = D(0)
    last_mile_shipping: Money = D(0)
    per_kg: Money = D("2.20")
    packaging: Money = D(1)
    advertising: Money = D(4)
    commission: Fraction = D(0)
    payment_rate: Fraction = D(0)
    payment_fixed: Money = D(0)
    returns: Fraction = D(".05")
    discount: Fraction = D(".05")
    mode: Literal["gross", "recoverable"] = "gross"
    input_vat: Fraction = D(0)
    output_vat: Fraction = D(0)

    @property
    def scaled_retention(self) -> D:
        return 1 - (1 + self.output_vat) * (
            self.commission + self.payment_rate + self.returns
        )

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        if self.mode == "gross" and (self.input_vat or self.output_vat):
            raise ValueError("gross mode requires zero VAT adjustments")
        if self.mode == "recoverable" and not self.input_vat:
            raise ValueError("set a positive recoverable input VAT rate")
        if self.scaled_retention <= 0:
            raise ValueError("fees exhaust revenue")
        return self


class Quote(Record):
    price: Price
    shipping: Money
    currency: Currency


class Simulation(Record):
    purchase: Quote
    competition: Quote
    weight_kg: Weight
    rates: dict[Currency, Rate] = Field(default_factory=dict)
    strategy: StrategyConfiguration = StrategyConfiguration()


class Result(Record):
    currency: str
    selling_price: D
    revenue: D
    landed_cost: D
    profit: D
    margin: D
    roi: D
    break_even: D
    max_purchase: D | None
    eligible: bool


def calculate(data: Simulation) -> Result:
    s = data.strategy

    def fx(code: str) -> D:
        if code == s.currency:
            return D(1)
        if code not in data.rates:
            raise ValueError(f"missing exchange rate {code}/{s.currency}")
        return data.rates[code]

    with localcontext() as ctx:
        ctx.prec = 80
        ctx.rounding = ROUND_HALF_UP
        purchase = data.purchase
        ref = data.competition
        rate = fx(purchase.currency)
        shipping = (
            purchase.shipping * rate
            + s.international_shipping
            + s.per_kg * data.weight_kg.to_integral_value(rounding=ROUND_CEILING)
        )
        factor = 1 + s.input_vat
        scaled_cost = purchase.price * rate + shipping * factor
        cost = scaled_cost / factor
        sale = (
            (ref.price + ref.shipping) * fx(ref.currency) * (1 - s.discount)
        ).quantize(CENT)
        if sale == 0:
            raise ValueError("selling price rounds to zero")
        # Clear both VAT denominators before comparing exact threshold boundaries.
        output = 1 + s.output_vat
        revenue = sale / output
        fixed = s.packaging + s.advertising + s.payment_fixed + s.last_mile_shipping
        available = sale * s.scaled_retention - fixed * output
        profit = (available * factor - scaled_cost * output) / (factor * output)
        cap = min(
            s.max_investment * output,
            available - max(s.min_profit * output, s.min_margin * sale),
        )
        limit = ((cap - shipping * output) * factor / output).quantize(
            CENT, rounding=ROUND_FLOOR
        )
        return Result(
            currency=s.currency,
            selling_price=sale,
            revenue=revenue.quantize(CENT),
            landed_cost=cost.quantize(CENT),
            profit=profit.quantize(CENT),
            margin=(profit / revenue).quantize(D(".000001")),
            roi=(profit / cost).quantize(D(".000001")),
            break_even=(
                (scaled_cost + fixed * factor) * output / (factor * s.scaled_retention)
            ).quantize(CENT, rounding=ROUND_CEILING),
            max_purchase=limit if limit > 0 else None,
            eligible=scaled_cost * output <= cap * factor,
        )

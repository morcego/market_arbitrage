from decimal import Decimal as D

import pytest

from market.domain.finance import Simulation, StrategyConfiguration, calculate


def example(
    price="50", sale="100", kg="1", shipping="0", currency="EUR", rates=None, **settings
):
    return calculate(
        Simulation.model_validate(
            {
                "purchase": {
                    "price": price,
                    "shipping": shipping,
                    "currency": currency,
                },
                "competition": {"price": sale, "shipping": 0, "currency": "EUR"},
                "weight_kg": kg,
                "rates": rates or {},
                "strategy": settings,
            }
        )
    )


def test_default_metrics():
    r = example()
    assert (r.selling_price, r.revenue, r.landed_cost, r.profit) == (
        95,
        95,
        D("52.20"),
        D("33.05"),
    )
    assert r.margin == D(".347895")
    assert r.roi == D(".633142")
    assert r.max_purchase == D("54.55")
    assert r.break_even == D("60.22")
    assert r.eligible


def test_currency_and_costs():
    r = example(
        price="200",
        shipping="4",
        currency="PLN",
        rates={"PLN": ".25"},
        kg="1.001",
        international_shipping=3,
        commission=".10",
        payment_rate=".02",
        payment_fixed=".3",
    )
    assert r.landed_cost == D("58.40")
    assert r.profit == D("15.15")
    assert not r.eligible


@pytest.mark.parametrize("sale,limit", [("100", "70"), ("50", "25"), ("1000", "300")])
def test_thresholds(sale, limit):
    def run(price):
        return example(
            price, sale, returns=0, advertising=0, packaging=0, per_kg=0, discount=0
        )

    assert run(limit).max_purchase == D(limit)
    assert run(limit).eligible
    assert not run(D(limit) + D(".01")).eligible


def test_vat_boundary():
    r = example(
        "83.30",
        "120",
        mode="recoverable",
        input_vat=".19",
        output_vat=".20",
        discount=0,
        returns=0,
        per_kg=0,
        advertising=0,
        packaging=0,
    )
    assert (r.revenue, r.profit, r.landed_cost, r.break_even) == (100, 30, 70, 84)
    assert r.eligible and r.max_purchase == D("83.30")


@pytest.mark.parametrize(
    "values",
    [
        {"input_vat": ".2"},
        {"output_vat": ".2"},
        {"mode": "recoverable"},
        {"commission": ".95"},
        {"discount": 1},
        {"advertising": -1},
        {"min_margin": "NaN"},
    ],
)
def test_invalid_strategy(values):
    with pytest.raises(ValueError):
        StrategyConfiguration.model_validate(values)


def test_invalid_quotes():
    assert example(sale=2).max_purchase is None
    with pytest.raises(ValueError, match="exchange rate"):
        example(currency="PLN")
    with pytest.raises(ValueError, match="rounds to zero"):
        example(sale=".01", discount=".99")
    with pytest.raises(ValueError):
        example(shipping=None)


def test_last_mile_shipping():
    r = example(last_mile_shipping="4.56")
    assert r.landed_cost == D("52.20")
    assert r.profit == D("28.49")
    assert r.max_purchase == D("49.99")
    assert r.break_even == D("65.02")
    assert not r.eligible
    assert example(last_mile_shipping="4.55").eligible
    with pytest.raises(ValueError):
        example(last_mile_shipping="-1")

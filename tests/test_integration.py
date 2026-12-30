from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from market.api import main
from market.infrastructure import db
from market.seed import seed


@pytest.fixture
def api(monkeypatch):
    schema = "test_" + uuid4().hex
    with db.engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    engine = create_engine(
        db.engine.url,
        connect_args={"options": f"-c search_path={schema} -c timezone=UTC"},
    )
    sessions = sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(main, "SessionFactory", sessions)
    config = Config("alembic.ini")
    try:
        with TestClient(main.app, base_url="http://testserver/api/v1/") as client:
            assert client.get("health").status_code == 200
            assert client.get("ready").status_code == 503
            command.upgrade(config, "head")
            command.check(config)
            assert client.get("ready").status_code == 200
            yield client, sessions
            command.downgrade(config, "base")
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        engine.dispose()


def test_discovery(api):
    c, sessions = api
    with sessions.begin() as session:
        assert seed(session)["inserted"] == 3570
        assert seed(session)["inserted"] == 0
    assert len(c.get("products?synthetic=true").json()) == 30
    assert len(c.get("products?category=Toys").json()) == 5
    assert len(c.get("marketplaces?country=DE").json()) == 2
    offers = {o["id"]: o for o in c.get("offers?limit=200").json()}
    assert len(offers) == 120
    sources = [o for o in offers.values() if o["seller"].startswith("Synthetic DE")]
    assert c.get("offers?available=false").json()
    assert c.post("opportunities/discover").json()["calculated"] == 0
    assert c.get("discovery-runs/latest?synthetic=true").json() is None
    run = c.post("opportunities/discover?synthetic=true").json()
    assert 0 < run["eligible"] < run["calculated"]
    assert run["rejected"]["unavailable"] and run["rejected"]["stale"]
    assert run["calculated"] + sum(run["rejected"].values()) == len(sources)
    assert c.get("opportunities").json() == []
    assert c.get("discovery-runs/latest").json()["synthetic"] is False
    history = "opportunities?synthetic=true&limit=200&run_id=" + run["run_id"]
    hits = c.get(history).json()
    misses = c.get(history + "&eligible=false").json()
    assert len(hits) == run["eligible"]
    # The promotional DE Direct listing for the rover beats the cheapest delivered BG quote.
    (promo,) = [
        r
        for r in hits
        if offers[r["source_id"]]["external_id"] == "sim-4"
        and offers[r["source_id"]]["seller"] == "Synthetic DE Direct"
    ]
    assert offers[promo["destination_id"]]["seller"] == "Synthetic BG Bazaar"
    assert (promo["selling_price"], promo["profit"]) == ("120.65", "54.02")
    assert all(
        r["synthetic"] and r["eligible"] and r["run_id"] == run["run_id"] for r in hits
    )
    assert (
        len({r["source_id"] for r in hits + misses})
        == len(hits + misses)
        == run["calculated"]
    )
    assert len(c.get(f"offers/{hits[0]['destination_id']}/history").json()) == 30
    assert c.put("strategy", json={"min_profit": "500"}).status_code == 200
    assert c.get("strategy").json()["min_profit"] == "500"
    empty = c.post("opportunities/discover?synthetic=true").json()
    assert empty["eligible"] == 0 and empty["calculated"] > 0
    assert c.get("discovery-runs/latest?synthetic=true").json() == empty
    assert c.get("opportunities?latest=true&synthetic=true").json() == []
    assert c.get(history).json() == hits
    with pytest.raises(DBAPIError), sessions.begin() as session:
        session.execute(text("DELETE FROM observations"))


def test_import(api):
    c, _ = api
    item = {
        "gtin": "12345670",
        "name": "Drill",
        "mpn": "X",
        "brand": "Sample",
        "category": "Tools",
        "weight_kg": 1,
        "dimensions_cm": {"length": 20, "width": 20, "height": 8},
    }
    assert c.post("products", json=item).status_code == 201
    assert c.post("products", json=item).status_code == 409
    for country, currency in [("DE", "PLN"), ("BG", "EUR")]:
        assert (
            c.post(
                "marketplaces",
                json={
                    "country": country,
                    "currency": currency,
                    "name": country,
                    "base_url": "https://example.org",
                },
            ).status_code
            == 201
        )
    now = datetime.now(UTC)
    header = "gtin,marketplace,external_id,seller,url,price,currency,shipping,available,condition,observed_at\n"

    def upload(body):
        return c.post(
            "imports/csv", content=header + body, headers={"content-type": "text/csv"}
        )

    row = (
        f"12345670,DE,a,X,https://example.org/a,200,PLN,4,true,new,{now.isoformat()}\n"
    )
    target = row.replace("DE", "BG").replace("PLN", "EUR")
    assert (
        upload(
            row + target + target.replace(",a,", ",b,").replace("new", "used")
        ).json()["inserted"]
        == 3
    )
    assert upload(row).json()["inserted"] == 0
    assert (
        upload(
            row.replace("200", "250", 1).replace(
                now.isoformat(), (now - timedelta(hours=2)).isoformat()
            )
        ).json()["inserted"]
        == 1
    )
    assert all(o["price"] == "200.00" for o in c.get("offers").json())
    assert upload(row.replace("new", "used")).status_code == 422
    assert upload(row.replace("PLN", "EUR")).status_code == 422
    assert upload(row.replace(",4,", ",,")).status_code == 422
    assert upload("").status_code == 422
    assert c.post("opportunities/discover").json()["rejected"] == {
        "missing exchange rate PLN/EUR": 1,
    }
    assert (
        c.post(
            "rates",
            json={
                "base": "PLN",
                "quote": "EUR",
                "rate": "0.25",
                "observed_at": now.isoformat(),
                "source": "test",
            },
        ).status_code
        == 201
    )
    assert c.post("opportunities/discover").json()["eligible"] == 1


def test_validation(api):
    c, _ = api
    assert "/api/v1/calculate" in main.app.openapi()["paths"]
    assert c.get("offers?limit=0").status_code == 422
    assert c.get("products?sort=bad").status_code == 422
    assert c.post("opportunities/discover?destination=DE").status_code == 422
    assert c.post("calculate", json={}).status_code == 422
    q = {"price": "100", "currency": "EUR", "shipping": 0}
    assert (
        c.post(
            "calculate", json={"purchase": q, "competition": q, "weight_kg": 1}
        ).json()["eligible"]
        is False
    )


def test_sample_csv_and_atomicity(api):
    from pathlib import Path

    c, sessions = api
    with sessions.begin() as session:
        seed(session)

    def submit(data):
        return c.post(
            "imports/csv?synthetic=true",
            headers={"content-type": "text/csv"},
            content=data,
        )

    source = Path("examples/source.csv").read_text()
    assert submit(source + "incomplete,row").status_code == 422
    assert submit(source).json()["inserted"] == 2
    assert submit(Path("examples/destination.csv").read_text()).json()["inserted"] == 1
    assert submit(source).json()["inserted"] == 0
    assert submit("bad,header\n").status_code == 422
    assert submit(source.replace("2025-01", "2999-01")).status_code == 422


HEADER = "gtin,marketplace,external_id,seller,url,price,currency,shipping,available,condition,observed_at\n"


def listing(
    market,
    identifier,
    price,
    *,
    shipping=0,
    currency="EUR",
    available=True,
    age=0,
    condition="new",
    at=None,
):
    observed = at or datetime.now(UTC) - timedelta(hours=age)
    return f"12345670,{market},{identifier},X,https://example.org/a,{price},{currency},{shipping},{available},{condition},{observed.isoformat()}\n"


def upload_rows(c, *rows):
    return c.post(
        "imports/csv",
        content=HEADER + "".join(rows),
        headers={"content-type": "text/csv"},
    )


@pytest.fixture
def catalog(api):
    c, sessions = api
    product = {
        "gtin": "12345670",
        "name": "Drill",
        "mpn": "X",
        "brand": "Sample",
        "category": "Tools",
        "weight_kg": 1,
        "dimensions_cm": {"length": 20, "width": 20, "height": 8},
    }
    assert c.post("products", json=product).status_code == 201
    for name, country, currency in [
        ("source", "DE", "EUR"),
        ("local", "BG", "EUR"),
        ("foreign", "BG", "PLN"),
    ]:
        assert (
            c.post(
                "marketplaces",
                json={
                    "country": country,
                    "name": name,
                    "currency": currency,
                    "base_url": "https://example.org",
                },
            ).status_code
            == 201
        )
    return c, sessions


@pytest.mark.parametrize(
    "overrides,expected",
    [
        ({}, False),
        ({"available": False}, True),
        ({"age": 49}, True),
        ({"condition": "used"}, True),
    ],
)
def test_lowest_valid_competitor(catalog, overrides, expected):
    c, _ = catalog
    assert (
        upload_rows(
            c,
            listing("source", "buy", 50),
            listing("local", "high", 100),
            listing("local", "low", 70, **overrides),
        ).json()["inserted"]
        == 3
    )
    run = c.post("opportunities/discover").json()
    assert run["calculated"] == 1 and run["eligible"] == int(expected)
    (result,) = c.get(
        "opportunities", params={"latest": True, "eligible": expected}
    ).json()
    assert result["assumptions"]["competition"]["price"] == (
        "100.00" if expected else "70.00"
    )
    assert result["eligible"] == expected
    assert c.get("opportunities?latest=true&synthetic=true").json() == []
    assert c.get("opportunities?latest=true&run_id=" + run["run_id"]).status_code == 422


def test_delivered_fx_and_missing_coverage(catalog):
    c, _ = catalog
    assert (
        upload_rows(
            c,
            listing("source", "buy", 50),
            listing("local", "high", 100),
            listing("foreign", "cheap", 260, shipping=20, currency="PLN"),
            listing("local", "misleading", 60, shipping=50),
        ).status_code
        == 200
    )
    rate = {
        "base": "PLN",
        "quote": "EUR",
        "rate": "0.25",
        "observed_at": datetime.now(UTC).isoformat(),
        "source": "test",
    }
    assert c.post("rates?synthetic=true", json=rate).status_code == 201
    run = c.post("opportunities/discover").json()
    assert run["rejected"] == {"incomplete_competitor_coverage": 1}
    assert run["calculated"] == 0
    assert c.get("discovery-runs/latest").json() == run
    assert c.post("rates", json=rate).status_code == 201
    run = c.post("opportunities/discover").json()
    assert run["calculated"] == 1 and not run["eligible"]
    (result,) = c.get("opportunities?latest=true&eligible=false").json()
    assert result["selling_price"] == "66.50"
    assert result["assumptions"]["competition"]["currency"] == "PLN"
    assert (
        upload_rows(
            c, listing("foreign", "cheap", 260, shipping=200, currency="PLN")
        ).status_code
        == 200
    )
    assert c.post("opportunities/discover").json()["eligible"] == 1
    assert c.get("opportunities?latest=true").json()[0]["selling_price"] == "95.00"


def test_tie_break_and_empty_latest(catalog):
    c, _ = catalog
    upload_rows(
        c,
        listing("source", "buy", 50),
        listing("local", "z", 100),
        listing("local", "a", 95, shipping=5),
    )
    for _ in range(2):
        run = c.post("opportunities/discover").json()
        (result,) = c.get("opportunities?latest=true").json()
        assert result["assumptions"]["competition"]["price"] == "95.00"
    upload_rows(c, listing("source", "buy", 50, available=False))
    empty = c.post("opportunities/discover").json()
    assert empty["calculated"] == 0
    assert c.get("discovery-runs/latest").json() == empty
    assert c.get("opportunities?latest=true").json() == []
    assert c.get("opportunities").json() == []
    assert len(c.get("opportunities?latest=false").json()) == 2
    assert c.get("opportunities?run_id=" + run["run_id"]).json() == [result]
    upload_rows(
        c,
        listing("source", "buy", 50),
        listing("local", "z", 100, available=False),
        listing("local", "a", 95, available=False),
    )
    assert c.post("opportunities/discover").json()["rejected"] == {
        "no_valid_competitor": 1
    }


def test_concurrent_replay_and_newer_quotes(catalog):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from market.adapters.feeds import CSVAdapter
    from market.application.imports import ingest

    c, sessions = catalog
    now = datetime.now(UTC)
    rows = [
        listing("local", key, 50, at=now - timedelta(hours=2)) for key in ("a", "b")
    ]
    newer = [listing("local", key, 60, at=now) for key in ("b", "a")]
    barrier = Barrier(4)

    def submit(batch):
        with sessions.begin() as session:
            session.execute(text("SET LOCAL lock_timeout='5s'"))
            barrier.wait(timeout=10)
            return ingest(session, CSVAdapter(HEADER + "".join(batch)))["inserted"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert sum(pool.map(submit, [rows, newer, rows, newer])) == 4
    offers = c.get("offers").json()
    assert len(offers) == 2
    for offer in offers:
        assert offer["price"] == "60.00"
        history = c.get(f"offers/{offer['id']}/history").json()
        assert [x["price"] for x in history] == ["50.00", "60.00"]
    conflict = listing("local", "a", 80, condition="used")
    assert (
        upload_rows(c, listing("local", "uncommitted", 99), conflict).status_code == 422
    )
    assert upload_rows(c, rows[0], conflict).status_code == 422
    assert c.get("offers").json() == offers


def test_independent_import_does_not_wait(catalog):
    from market.adapters.feeds import CSVAdapter
    from market.application.imports import ingest

    _, sessions = catalog
    with sessions.begin() as first:
        ingest(first, CSVAdapter(HEADER + listing("local", "held", 10)))
        with sessions.begin() as second:
            second.execute(text("SET LOCAL lock_timeout='1s'"))
            assert (
                ingest(second, CSVAdapter(HEADER + listing("local", "other", 20)))[
                    "inserted"
                ]
                == 1
            )


def test_gtin_inputs(catalog):
    c, _ = catalog
    product = c.get("products").json()[0]
    for field in ("id", "synthetic", "created_at", "updated_at"):
        del product[field]
    for gtin in ("96385074", "036000291452", "4006381333931", "10012345000017"):
        assert c.post("products", json={**product, "gtin": gtin}).status_code == 201
        invalid = gtin[:-1] + str((int(gtin[-1]) + 1) % 10)
        assert c.post("products", json={**product, "gtin": invalid}).status_code == 422
        response = upload_rows(
            c, listing("source", "bad", 1).replace("12345670", invalid)
        )
        assert response.status_code == 422 and "check digit" in response.text


def test_legacy_snapshot_survives_migration(catalog):
    c, _ = catalog
    upload_rows(c, listing("source", "buy", 50), listing("local", "offer", 100))
    c.post("opportunities/discover")
    (snapshot,) = c.get("opportunities").json()
    config = Config("alembic.ini")
    command.downgrade(config, "9eb46fc03693")
    assert c.get("ready").status_code == 503
    command.upgrade(config, "head")
    command.check(config)
    assert c.get("opportunities").json() == []
    assert c.get(
        "opportunities", params={"calculated_at": snapshot["calculated_at"]}
    ).json() == [{**snapshot, "run_id": None}]

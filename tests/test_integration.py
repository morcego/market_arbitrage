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
    assert len(c.get("offers?limit=200").json()) == 120
    assert c.get("offers?available=false").json()
    run = c.post("opportunities/discover").json()
    assert run["eligible"] == 22 and run["calculated"] == 95
    assert run["rejected"] == {"unavailable": 16, "stale": 9}
    hits = c.get(
        "opportunities",
        params={"calculated_at": run["calculated_at"], "descending": True},
    ).json()
    assert len(hits) == 22
    assert all(r["synthetic"] and r["eligible"] for r in hits)
    assert len(c.get("opportunities?eligible=false&limit=200").json()) == 73
    assert len(c.get(f"offers/{hits[0]['destination_id']}/history").json()) == 30
    assert c.put("strategy", json={"min_profit": "500"}).status_code == 200
    assert c.get("strategy").json()["min_profit"] == "500"
    assert c.post("opportunities/discover").json()["eligible"] == 0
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
        "condition": 1,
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

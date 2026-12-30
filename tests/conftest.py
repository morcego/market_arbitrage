from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from market.api import main
from market.infrastructure import db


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

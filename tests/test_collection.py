import shutil
import sys
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from market import collect as cli
from market.adapters.merchant import (
    MerchantAdapter,
    MerchantProvider,
    catalog,
    read_plan,
)
from market.application.collection import collect


@pytest.fixture
def exports(tmp_path):
    folder = tmp_path / "exports"
    shutil.copytree("examples/merchant", folder)
    for path in folder.glob("*.xml"):
        timestamp = format_datetime(datetime.now(UTC) - timedelta(hours=1))
        path.write_text(
            path.read_text().replace("Sat, 01 Jan 2000 00:00:00 GMT", timestamp)
        )
    return folder


def test_three_exports(api, exports):
    c, sessions = api
    plan = read_plan(exports)
    with httpx.Client() as client:
        run = collect(MerchantProvider(exports, plan, client), sessions)
        assert run.success and run.report["matched_all"] == 1
        replay = collect(MerchantProvider(exports, plan, client), sessions)
        assert replay.success and all(
            row["inserted"] == 0 for row in replay.report["feeds"].values()
        )
        assert c.get("collections").json() == []
        assert c.get("collections?synthetic=true&limit=1").json()[0]["id"] == str(
            replay.id
        )
        assert c.post("opportunities/discover").json()["calculated"] == 0
        assert c.post("opportunities/discover?synthetic=true").json()["eligible"] == 1
        (result,) = c.get("opportunities?synthetic=true").json()
        assert result["selling_price"] == "96.90"
        assert result["landed_cost"] == "52.40"
        path = exports / "two.xml"
        path.write_text(path.read_text().replace("100.00 EUR", "70.00 EUR"))
        conflict = collect(MerchantProvider(exports, plan, client), sessions)
        assert (
            not conflict.success and conflict.report["reason"] == "conflicting snapshot"
        )
        import re

        path.write_text(
            re.sub(
                r"<lastBuildDate>.*?</lastBuildDate>",
                f"<lastBuildDate>{format_datetime(datetime.now(UTC))}</lastBuildDate>",
                path.read_text(),
            )
        )
        assert collect(MerchantProvider(exports, plan, client), sessions).success
        assert c.post("opportunities/discover?synthetic=true").json()["eligible"] == 0
        assert len(c.get(f"offers/{result['destination_id']}/history").json()) == 2
        path.write_text(path.read_text().replace("demo-99991", "renumbered"))
        assert not collect(MerchantProvider(exports, plan, client), sessions).success


def test_network_retry_and_redaction(api, exports, monkeypatch):
    _, sessions = api
    monkeypatch.setattr("market.adapters.merchant.time.sleep", lambda _: None)
    config = exports / "feeds.toml"
    config.write_text(
        config.read_text().replace(
            'location = "de.xml"',
            'location = "https://feed.example/?token=PRIVATE"\nbearer="SECRET"',
        )
    )
    plan = read_plan(exports)
    statuses = iter([503, 200, 401])

    def respond(request):
        assert request.headers["authorization"] == "Bearer SECRET"
        return httpx.Response(next(statuses), content=(exports / "de.xml").read_bytes())

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert collect(MerchantProvider(exports, plan, client), sessions).success
        failed = collect(MerchantProvider(exports, plan, client), sessions)
        assert not failed.success and failed.report["status"] == 401
        assert "SECRET" not in str(failed.report) and "PRIVATE" not in str(
            failed.report
        )


@pytest.mark.parametrize(
    "old,new",
    [
        ("<g:mpn>99991", "<g:mpn>99992"),
        ("<g:brand>LEGO", "<g:brand>Other"),
        ("in_stock", "unknown"),
        ("<g:country>DE", "<g:country>FR"),
        ("<g:id>demo-99991", "<g:id>"),
        ("45.00 EUR", "45.00 PLN"),
        ("<g:title>", "<g:is_bundle>yes</g:is_bundle><g:title>"),
        ("<g:title>", "<g:multipack>2</g:multipack><g:title>"),
        ("2999999999991", "2999999999992"),
        ("<rss ", "<!DOCTYPE rss><rss "),
    ],
)
def test_bad_exports(exports, old, new):
    feed = read_plan(exports).feeds[0]
    payload = (exports / "de.xml").read_text().replace(old, new)
    with pytest.raises(ValueError):
        MerchantAdapter(feed, catalog(exports), payload.encode())


def test_sale_and_shipping(exports):
    feed = read_plan(exports).feeds[0]
    payload = (
        (exports / "de.xml")
        .read_text()
        .replace("<g:price>45", "<g:sale_price>33 EUR</g:sale_price><g:price>45")
    )
    (listing,) = MerchantAdapter(feed, catalog(exports), payload.encode()).listings()
    assert listing.price == 33 and listing.shipping == 3
    payload = payload.replace(
        "<g:title>",
        "<g:sale_price_effective_date>2000-01-01T00:00:00Z/2000-02-01T00:00:00Z</g:sale_price_effective_date><g:title>",
    )
    (listing,) = MerchantAdapter(
        feed.model_copy(update={"shipping": 0}), catalog(exports), payload.encode()
    ).listings()
    assert listing.price == 45 and listing.shipping == 0


def test_stale_export_rolls_back(api, exports):
    c, sessions = api
    shutil.copyfile("examples/merchant/two.xml", exports / "two.xml")
    with httpx.Client() as client:
        result = collect(
            MerchantProvider(exports, read_plan(exports), client), sessions
        )
    assert not result.success and result.report["reason"] == "stale export"
    for endpoint in ("products", "marketplaces", "offers"):
        assert not c.get(endpoint).json()


def test_watch(api, exports, monkeypatch):
    _, sessions = api
    monkeypatch.setattr(cli, "SessionFactory", sessions)
    args = ["collect", "--folder", str(exports)]
    monkeypatch.setattr(sys, "argv", args)
    assert cli.main() == 0
    args.append("--watch")

    def stop_after_cycle(seconds):
        assert seconds == 21600
        raise KeyboardInterrupt

    monkeypatch.setattr(cli.time, "sleep", stop_after_cycle)
    with pytest.raises(KeyboardInterrupt):
        cli.main()
    (exports / "feeds.toml").unlink()
    assert cli.main() == 2


def test_disallowed_paths_and_limits(exports, monkeypatch):
    from pydantic import SecretStr

    from market.adapters.merchant import download

    plan = read_plan(exports)
    feed = plan.feeds[0]
    with httpx.Client() as client:
        for location in ("../catalog.csv", "http://insecure.example/feed"):
            with pytest.raises(ValueError):
                download(
                    exports,
                    feed.model_copy(update={"location": SecretStr(location)}),
                    client,
                )
    monkeypatch.setattr("market.adapters.merchant.MAX_BYTES", 1)
    with pytest.raises(ValueError):
        MerchantAdapter(feed, catalog(exports), b"too large")
    config = exports / "feeds.toml"
    config.write_text(config.read_text().replace('country = "DE"', 'country = "BG"'))
    with pytest.raises(ValueError):
        read_plan(exports)


def test_conflicting_gtin_among_valid_rows(exports):
    payload = (exports / "de.xml").read_text()
    item = payload[payload.index("<item>") : payload.index("</item>") + 7]
    modified = payload.replace(
        "</channel>",
        item.replace("2999999999991", "12345670").replace("demo-99991", "second")
        + "</channel>",
    )
    with pytest.raises(ValueError, match="inconsistent GTIN"):
        MerchantAdapter(
            read_plan(exports).feeds[0], catalog(exports), modified.encode()
        )

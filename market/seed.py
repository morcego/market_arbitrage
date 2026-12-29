"""Generate fictional catalog and daily observations, anchored at UTC midnight."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from sqlalchemy import select
from sqlalchemy.orm import Session

from market.adapters.feeds import MockAdapter
from market.application.imports import ingest
from market.domain.catalog import Listing
from market.infrastructure.db import SessionFactory
from market.infrastructure.models import Marketplace, Product

CATALOG = [
    (
        "Toys",
        "LEGO",
        "City fire engine|Technic loader|Friends cafe|Creator train|Space rover",
    ),
    (
        "Power tools",
        "Bosch",
        "Cordless drill|Impact driver|Orbital sander|Jigsaw|Rotary hammer",
    ),
    (
        "Electronics",
        "Sony",
        "Travel headphones|Bluetooth speaker|Wireless earbuds|Portable radio|Camera microphone",
    ),
    (
        "Smart home",
        "Philips",
        "Light starter kit|Outdoor sensor|Light strip|Table lamp|Smart ceiling lamp",
    ),
    ("Appliances", "Braun", "Hand blender|Kettle|Coffee grinder|Toaster|Steam iron"),
    ("Automotive", "Thule", "Roof rack|Bike carrier|Cargo bag|Kayak mount|Ski carrier"),
]
MARKETS = ["DE Outlet", "DE Direct", "BG Bazaar", "BG Retail"]


def seed(db: Session) -> dict[str, int]:
    for i, name in enumerate(MARKETS):
        if not db.scalar(select(Marketplace).filter_by(name=name)):
            db.add(
                Marketplace(
                    name=name,
                    country=name[:2],
                    currency="EUR",
                    synthetic=True,
                    base_url=f"https://m{i}.example/",
                )
            )
    catalog = []
    for i in range(30):
        category, brand, names = CATALOG[i // 5]
        prefix = f"200{i:09}"
        gtin = prefix + str(
            -sum(int(c) * (1 + 2 * (j % 2)) for j, c in enumerate(prefix)) % 10
        )
        catalog.append(gtin)
        if not db.scalar(select(Product).filter_by(gtin=gtin)):
            db.add(
                Product(
                    gtin=gtin,
                    brand=brand,
                    mpn=f"DEMO-{i}",
                    name="Synthetic " + names.split("|")[i % 5],
                    category=category,
                    weight_kg=D(6 + i % 9 * 5) / 10,
                    dimensions_cm={"length": 30 + i, "width": 20, "height": 12},
                    synthetic=True,
                )
            )
    db.flush()
    return ingest(db, MockAdapter(history(catalog)), True)


def history(catalog: list[str]) -> Iterator[Listing]:
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    for i, gtin in enumerate(catalog):
        base = 45 + i * 3
        for j, name in enumerate(MARKETS):
            for day in reversed(range(30)):
                if i % 7 == 1 and j == 0 and day < 6:
                    continue
                price = (
                    base
                    + (0, 9, 65 if i % 3 else 3, 74 if i % 3 else 8)[j]
                    + (day * 7 + i) % 5
                )
                if day in (8, 9) or (day == 0 and i % 4 == 0 and j == 1):
                    price = price * 7 // 10
                yield Listing.model_validate(
                    {
                        "gtin": gtin,
                        "marketplace": name,
                        "external_id": f"sim-{i}",
                        "seller": "Synthetic " + name,
                        "url": f"https://m{j}.example/{i}",
                        "condition": "new",
                        "available": (i + j + day) % 11 != 0,
                        "price": price,
                        "shipping": (i + j) % 5,
                        "currency": "EUR",
                        "observed_at": today - timedelta(days=day),
                    }
                )


if __name__ == "__main__":
    with SessionFactory.begin() as session:
        print(seed(session))

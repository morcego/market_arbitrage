import csv
from collections.abc import Iterable
from dataclasses import dataclass
from io import StringIO

from market.domain.catalog import Listing


@dataclass
class MockAdapter:
    rows: Iterable[Listing]

    def listings(self) -> Iterable[Listing]:
        return self.rows


@dataclass
class CSVAdapter:
    content: str

    def listings(self) -> Iterable[Listing]:
        reader = csv.DictReader(StringIO(self.content.lstrip("\ufeff")), strict=True)
        if sorted(reader.fieldnames or []) != sorted(Listing.model_fields):
            raise ValueError("expected CSV columns " + ",".join(Listing.model_fields))
        for row in reader:
            if reader.line_num > 5001:
                raise ValueError("5000 line limit")
            yield Listing.model_validate(row)

"""Generate dated copies of the synthetic exports in a new folder."""

import shutil
import sys
from email.utils import formatdate
from pathlib import Path

source = Path(__file__).parent
target = Path(sys.argv[1])
target.mkdir()
for name in ("catalog.csv", "feeds.toml"):
    shutil.copyfile(source / name, target / name)
date = formatdate(usegmt=True)
for path in source.glob("*.xml"):
    (target / path.name).write_text(
        path.read_text().replace("Sat, 01 Jan 2000 00:00:00 GMT", date)
    )

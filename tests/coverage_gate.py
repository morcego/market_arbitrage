import json
from pathlib import Path

summary = json.loads(Path("coverage.json").read_text())["files"][
    "market/domain/finance.py"
]["summary"]
ratio = summary["covered_branches"] / summary["num_branches"]
print(f"Financial branch coverage {ratio:.2%}")
if ratio < 0.90:
    raise SystemExit("Financial branch coverage below 90%")

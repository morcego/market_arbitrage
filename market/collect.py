"""One-shot or scheduled LEGO collection from trusted local configuration."""

import argparse
import json
import signal
import sys
import time
from pathlib import Path

import httpx

from market.adapters.merchant import MerchantProvider, read_plan
from market.application.collection import collect
from market.infrastructure.db import SessionFactory


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=Path("feeds"))
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    while True:
        try:
            plan = read_plan(args.folder)
        except (OSError, ValueError):
            print("Check feeds.toml and DE/BG/BG source configuration.", flush=True)
            return 2
        with httpx.Client(timeout=30, trust_env=False) as client:
            result = collect(
                MerchantProvider(args.folder, plan, client), SessionFactory
            )
        print(
            json.dumps(
                {
                    "id": str(result.id),
                    "success": result.success,
                    "synthetic": result.synthetic,
                    "report": result.report,
                }
            ),
            flush=True,
        )
        if not args.watch:
            return 0 if result.success else 1
        time.sleep(plan.interval_minutes * 60)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    raise SystemExit(main())

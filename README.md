# Market Arbitrage

Compare German acquisition costs with Bulgarian retail asking prices. Phase 1 runs on a local machine and makes no purchases. All seed listings, sellers, prices and histories are synthetic. A qualifying comparison is a scenario, not evidence of demand.

## Start

Install Docker with Compose v2 or newer, Make and OpenSSL. Run from this directory.

```sh
make up
make migrate
make seed
curl -fsS http://127.0.0.1:8000/api/v1/ready
```

Make generates a local .env with a random password if missing. For custom ports, copy .env.example before first use and set a random hexadecimal password. Keep this file private and retain it across restarts. PostgreSQL uses the initial password when creating its named volume. The host bindings default to 127.0.0.1 on ports 55432 and 8000. Keep this unauthenticated development stack private. Never publish its ports or proxy it publicly.

Open [Swagger UI](http://127.0.0.1:8000/docs) or [OpenAPI JSON](http://127.0.0.1:8000/openapi.json). Rebuild with `make up` after source changes. Stop with `make down`. The database volume persists.

## Collect LEGO offers

Phase 2A supports one German and two Bulgarian merchant exports. Use `make collect-demo` after migration to verify the integration with synthetic files. Configure authorized files or HTTPS feeds before running `make collect` or `make watch`. See [collection setup and feed requirements](docs/collection.md).

## Discover opportunities

Discovery defaults to real data. Use synthetic=true for the seeded catalog.

```sh
api=http://127.0.0.1:8000/api/v1
curl -fsS -X POST "$api/opportunities/discover?source=DE&destination=BG&synthetic=true"
curl -fsS "$api/discovery-runs/latest?synthetic=true"
curl -fsS "$api/opportunities?synthetic=true&latest=true&sort=profit&descending=true&limit=5"
```

To pin results to a specific run, replace `latest=true` with `run_id=<UUID>` using the UUID from the POST response. An empty latest run returns no opportunities even if an earlier run qualified.

On fresh defaults, 30 products across six categories and four marketplaces yield 120 offers and 3,570 observations over 30 days. Five listings stop reporting six days early. Each source produces at most one result against the cheapest valid delivered competitor of matching condition. Missing competitor FX blocks that comparison. The €1,500 portfolio is context only. Each comparison tests one unit against a €300 landed-cost limit.

The seed uses UTC midnight, daily variation, short promotions and stock changes. Repeating it on the same UTC day adds no observations. Rerun to refresh stale demo prices on later days. Discovery saves a new snapshot each time.

## Development

Install uv and Python 3.12+ for host checks. Dependencies are locked in uv.lock.

```sh
make test
make lint
make typecheck
```

Tests use real PostgreSQL in unique disposable schemas. The coverage gates require 80% overall with branches and 90% branch coverage in finance.py. For host execution, export DATABASE_URL using a postgresql+psycopg URL, run `uv run alembic upgrade head`, then `uv run uvicorn market.api.main:app --host 127.0.0.1` with the Compose API stopped.

## Further reading

[Architecture](docs/architecture.md) · [Data model](docs/domain-model.md) · [Financial model](docs/profitability-engine.md) · [API and CSV](docs/api.md) · [Roadmap](docs/roadmap.md) · [Decisions](docs/decisions/)

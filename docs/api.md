# HTTP API v1

Use http://127.0.0.1:8000/api/v1 as the base URL. Swagger UI at /docs exposes request and response schemas. Collection reads accept limit (1–200, default 50), offset, descending and synthetic. Sorts use a UUID tie-breaker. Monetary responses are decimal strings.

| Method and path | Behavior |
| --- | --- |
| GET /health, GET /ready | Process liveness and database schema availability |
| GET, POST /products | Filter by category or gtin. Sort by name, brand or created_at |
| GET, POST /marketplaces | Filter by country. Ordered by name |
| GET /offers | Filter by product_id, marketplace_id or available. Sort by price or observed_at |
| GET /offers/{offer_id}/history | Immutable observations ordered by observed_at |
| POST /rates | Supply base, quote, rate, source and observed_at. Use synthetic=true for demo FX |
| GET, PUT /strategy | Read or replace the singleton discovery strategy. Missing fields reset to defaults |
| POST /calculate | Stateless simulation using request strategy or engine defaults |
| POST /imports/csv | Atomic UTF-8 CSV upload. Use synthetic=true for demo data |
| POST /opportunities/discover | Save a completed run and return run_id, route, timestamps, dataset flag, counts and rejection reasons |
| GET /discovery-runs/latest | Latest completed summary for the route and dataset, or null before the first run |
| GET /opportunities | Latest results by default. Filter by eligible (default true), run_id or calculated_at. Sort by profit, margin, roi or calculated_at |

### Reference selection

These three endpoints default to real data. Set synthetic=true on each request for demo data. The route defaults to source=DE and destination=BG. Discovery uses only enabled marketplaces, products, offers and FX rates in the selected dataset. It considers available quotes in the configured age window for the same product and condition. It compares unrounded (price + shipping) × FX and breaks ties by marketplace name then external identifier in ascending order.

Rejections count source listings. Unavailable or stale sources are skipped. A valid matching competitor without fresh direct FX blocks the source with incomplete_competitor_coverage, even when other quotes are convertible. No matching quote yields no_valid_competitor. Missing purchase FX is reported by currency pair. Valid sources each have one stored result, including those below threshold (eligible=false).

### History

The latest completed run is selected by completion time and UUID within the route and dataset, before filtering eligibility. Empty runs never fall back to previous signals. Pass run_id for immutable results from one run, or latest=false for historical results across routes in the selected dataset. A calculated_at filter also addresses historical snapshots. Explicit latest=true conflicts with run_id or calculated_at. Pre-migration snapshots retain their original timestamps and null run_id. They can contain the earlier pairwise comparisons and are excluded from latest results.

## Examples

```sh
api=http://127.0.0.1:8000/api/v1
curl -fsS "$api/strategy"
run=$(curl -fsS -X POST "$api/opportunities/discover?synthetic=true")
curl -fsS "$api/opportunities?synthetic=true&run_id=$(echo "$run" | jq -r .run_id)"
curl -fsS "$api/discovery-runs/latest?synthetic=true"
curl -fsS "$api/calculate" -H 'Content-Type: application/json' -d '{
  "purchase":{"price":"200","shipping":"0","currency":"PLN"},
  "competition":{"price":"100","shipping":"0","currency":"EUR"},
  "rates":{"PLN":"0.25"}, "weight_kg":"1",
  "strategy":{"mode":"gross","last_mile_shipping":"3.50"}
}'
curl -fsS "$api/offers?available=true&sort=observed_at&descending=true&limit=3"
for file in examples/*.csv; do
  curl -fsS "$api/imports/csv?synthetic=true" -H 'Content-Type: text/csv' --data-binary "@$file"
done
```

The example files require the seed and intentionally demonstrate historical backfill with stale dates. For independent data, create products and marketplaces via JSON POST before importing without the synthetic flag. Product creation and CSV ingestion validate the GS1 check digit for GTIN-8, GTIN-12, GTIN-13 and GTIN-14. Preserve leading zeros. Use the exact example headers, a unique marketplace name, its matching currency, explicit shipping (zero if free), new/used/refurbished condition, a boolean availability and a timezone-aware timestamp no later than now. Maximum 5,000 data lines per batch. A marketplace and external ID identify one listing with fixed product and condition. The first observation at a given timestamp wins. Older rows extend history without changing current quotes.

Malformed input returns 422, database constraint conflicts 409 and database connection failures 503. Successful catalog creates return 201. No URL is fetched.

## Collection status

GET /api/v1/collections returns the newest completed collection attempts first. It accepts synthetic (default false), limit (1–200) and offset. Each row contains id, synthetic, completed_at, success and a report. A failure records the stage and sanitized error type. See [collection setup](collection.md). Only the operator CLI can configure or start collectors.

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
| POST /opportunities/discover | Save each valid pair for source=DE and destination=BG by default. Returns timestamp and counts |
| GET /opportunities | Historical snapshots. Filter by calculated_at for one run and eligible (default true). Sort by profit, margin, roi or calculated_at |

Each discovery compares all enabled same-product pairs across selected countries. Rejection counts use the first failure in order of availability, age, condition, then calculation errors including missing FX. Below-threshold results are stored with eligible=false. Always use the returned timestamp for current decisions. Old runs may contain expired offers.

## Examples

```sh
api=http://127.0.0.1:8000/api/v1
curl -fsS "$api/strategy"
curl -fsS "$api/calculate" -H 'Content-Type: application/json' -d '{
  "purchase":{"price":"200","shipping":"0","currency":"PLN"},
  "competition":{"price":"100","shipping":"0","currency":"EUR"},
  "rates":{"PLN":"0.25"}, "weight_kg":"1",
  "strategy":{"mode":"gross"}
}'
curl -fsS "$api/offers?available=true&sort=observed_at&descending=true&limit=3"
for file in examples/*.csv; do
  curl -fsS "$api/imports/csv?synthetic=true" -H 'Content-Type: text/csv' --data-binary "@$file"
done
```

The example files require the seed and intentionally demonstrate historical backfill with stale dates. For independent data, create products and marketplaces via JSON POST before importing without the synthetic flag. Preserve leading GTIN zeros. Use the exact example headers, a unique marketplace name, its matching currency, explicit shipping (zero if free), new/used/refurbished condition, a boolean availability and a timezone-aware timestamp no later than now. Maximum 5,000 data lines per batch. A marketplace and external ID identify one listing with fixed product and condition. The first observation at a given timestamp wins. Older rows extend history without changing current quotes.

Malformed input returns 422, database constraint conflicts 409 and database connection failures 503. Successful catalog creates return 201. No URL is fetched.

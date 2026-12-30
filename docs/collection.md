# Phase 2A — LEGO price collection

One German and two Bulgarian merchant exports form one batch. The collector reads local files or authorized HTTPS endpoints in a constrained [Google Merchant RSS 2.0 format](https://support.google.com/merchants/answer/12631822?hl=en-419). It never requests product pages. No retailer accounts, live endpoints or permissions are bundled.

## Verify the workflow

Run from the repository root with Docker Compose, Make, OpenSSL and uv installed.

```sh
make up migrate
make collect-demo
api=http://127.0.0.1:8000/api/v1
curl -fsS "$api/collections?synthetic=true&limit=1"
curl -fsS -X POST "$api/opportunities/discover?synthetic=true"
curl -fsS "$api/opportunities?synthetic=true&latest=true"
```

The demo generates dated copies of the three synthetic exports in examples/merchant. It adds one synthetic set to the existing demo dataset. Its cheaper Bulgarian listing costs €100 plus €2 shipping. Under the default discount, the estimated selling price is €96.90. The €45 purchase plus €3 domestic delivery and two started kilograms costs €52.40 landed.

## Connect approved feeds

Create a private directory on the host. The collector container mounts this directory read-only under the invoking user's UID and GID.

```sh
mkdir -m 700 feeds
cp examples/merchant/feeds.toml feeds/
head -1 examples/merchant/catalog.csv > feeds/catalog.csv
chmod 600 feeds/feeds.toml
```

1. Populate feeds/catalog.csv with approved products. Keep leading zeros. Each row needs a valid GTIN, the exact numeric LEGO set number in mpn, product name, packaged weight in kilograms and length, width and height in centimeters. Use measured or supplier-provided values. Existing product identity and weight must agree.
2. Edit feeds/feeds.toml. Replace all example names and base URLs with public merchant metadata. Set each location to a relative XML filename inside feeds/ or an authorized HTTPS URL. Optional bearer credentials belong only in this ignored file. Never put credentials into marketplace names, base URLs or listing links. Use one DE and two BG entries with distinct names and locations. Set each currency to the feed currency and supply current exchange rates through POST /api/v1/rates when needed.
3. Set synthetic = false for actual data. Keep synthetic = true for tests. Never relabel demo exports as real.
4. Run `make collect` for one cycle. Inspect the JSON report and `GET /api/v1/collections?limit=1`. Run `make watch` to collect immediately and then every interval_minutes after completion (default 360, range 15–1440). Run `make stop-watch` to stop. Watch mode is opt-in. After changing configuration or restarting the stack, start it again. Collection does not trigger discovery or execute transactions.
5. Check the latest successful feed dates before running `POST /api/v1/opportunities/discover`. A failed collection preserves prior quotes, which remain available until the strategy freshness limit. Review source coverage and verify the resulting comparisons manually.

## Export requirements

- UTF-8 RSS XML, up to 16 MiB per export. Supply channel/lastBuildDate with timezone in RFC 2822 format. The collector uses that timestamp for observations. Copying an old file cannot refresh it.
- Supply g:id, g:link, g:brand, g:gtin, g:mpn, g:condition, g:availability, g:price and one domestic g:shipping block with g:country and g:price. Use explicit currency codes, e.g. 3.90 EUR. An optional per-feed shipping amount overrides the shipping block when a verified fixed charge applies. The collector reads g:sale_price and its optional g:sale_price_effective_date at the export timestamp.
- Only in_stock is available. out_of_stock, preorder and backorder are unavailable. Condition must be new, used or refurbished. Identify bundles and multipacks explicitly. They are rejected for approved products.
- Supply complete snapshots including unavailable tracked listings. Missing previous IDs, duplicate IDs, stale or older exports, identity conflicts and inconsistent updates at an existing timestamp reject the batch. The collector reserves the lego: external ID prefix. Unrelated GTINs are counted as ignored. A recognized LEGO set number with inconsistent GTIN fails validation.
- Reports show received, inserted, ignored and observed_at per feed. matched_all counts distinct approved GTINs present in all three exports, regardless of condition or availability. It does not measure verified match accuracy or sales. Discovery separately verifies condition, currency and availability.
- Each HTTPS request has a 30-second network inactivity timeout. Transport errors and selected transient statuses get up to three attempts. Redirects and XML DTDs are rejected. Validation errors and unavailable credentials require operator correction. Check the failure stage and HTTP status in the report. Invalid configuration stops the worker before a database run is recorded.

### Promotion windows

The shared pricing rules use positive decimal prices in one currency. A sale cannot exceed the regular price. A sale without dates applies to the observation. A dated promotion requires a sale price and two timezone-aware timestamps in increasing order. The start is inclusive and the end exclusive. Outside the window, the observed price is the regular price. Discovery uses the stored observation until it is refreshed or becomes stale. No live retailer credentials are needed to run the synthetic or mocked transport tests.

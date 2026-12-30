# Domain model

```mermaid
erDiagram
  DISCOVERY_RUN o|--o{ OPPORTUNITY : records
  PRODUCT ||--o{ OFFER : identifies
  MARKETPLACE ||--o{ OFFER : lists
  OFFER ||--|{ PRICE_OBSERVATION : records
  OFFER ||--o{ OPPORTUNITY : acquisition
  OFFER ||--o{ OPPORTUNITY : reference
```

- Products use UUIDs and unique GTIN strings with length and modulo-10 check digit validation on input. Brand and manufacturer part number describe variants. Weight is in kilograms and dimensions in centimeters.
- Marketplace names are unique. Country and currency are uppercase two- and three-letter codes. Disabled markets do not participate in discovery.
- Offers retain the latest original price, shipping, availability, currency, seller, condition, URL and observation time. Observations have a unique offer and timestamp pair. A trigger rejects updates and deletes.
- Rates hold a positive direct multiplier, source and observation time. One value per currency pair, time and synthetic flag is allowed.
- Strategy row 1 stores validated JSON settings. An absent row means built-in defaults. Each opportunity saves both offer IDs, UTC calculation time, eligibility, results, original quotes, observation times, strategy, weight and FX values with rate IDs. Historical results remain independent of future price and policy changes.
- PostgreSQL uses timezone-aware timestamps, UTC sessions, numeric monetary columns and JSON decimal strings for snapshots. All seeded entities carry synthetic=true. The import service resolves records within the selected dataset.

A discovery run records a UUID, countries, synthetic flag, start and completion times, counts and rejection reasons. A unique constraint on run_id and source_id enforces one comparison per source. Legacy snapshots have no run ID because earlier executions could contain duplicate sources and mix datasets.

CollectionRun records a UUID, completion time, synthetic flag, success flag and JSON report for each collection attempt. Its lifecycle is separate from discovery. Repeated exports can yield new run reports without duplicating observations.

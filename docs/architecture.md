# Architecture

One synchronous FastAPI process and PostgreSQL 16 serve local operators. The seed command calls the same import service as HTTP requests. Each database request runs in a transaction committed on success, rolled back on error.

```mermaid
flowchart LR
  HTTP[FastAPI] --> Services[Import and discovery services]
  Seed --> Services
  CSV --> Adapter[Listing protocol]
  Mock --> Adapter
  Services --> Adapter
  Services --> Finance[Decimal engine]
  HTTP --> Finance
  Services --> ORM[SQLAlchemy models]
  ORM --> DB[(PostgreSQL)]
  Alembic --> DB
```

The domain package depends on Pydantic and the standard library. The adapter protocol accepts validated listings from iterable sources. Services coordinate persistence using explicit SQLAlchemy sessions. API handlers own routing, serialization and simple catalog operations. The infrastructure package owns connections and mappings.

Imports validate each bounded batch, fetch only referenced GTINs and marketplace names, then insert missing listings with PostgreSQL ON CONFLICT DO NOTHING. They lock only the requested marketplace and listing keys in stable order, recheck identity, and advance current quotes only for newer timestamps. Observation uniqueness handles concurrent replays. A failed batch rolls back all writes.

Discovery groups the selected catalog by product and condition, retains the cheapest delivered quote and flags groups with incomplete currency coverage. Each run and its results commit together. See [ADR 1](decisions/001-monolith.md) and [ADR 2](decisions/002-history.md).

## Merchant collection

An optional synchronous Python worker runs the same collection service as the one-shot CLI. It reads a private TOML plan and reviewed catalog. Network reads and XML parsing happen before opening a database transaction. A PostgreSQL advisory lock serializes publication per dataset. All three feeds use the existing import service in one transaction. If a batch fails, a separate transaction persists a sanitized failure report. No API accepts remote feed URLs.

### Provider boundary

The CLI supplies a Provider to the collection service. Its fetch method returns a Batch of approved products and normalized marketplace snapshots. Each snapshot owns one marketplace, an observation time and a stable listing ID namespace. The Phase 2A route requires one German and two Bulgarian marketplaces. Coverage checks operate on normalized IDs within each namespace. A provider can report a sanitized CollectionError without exposing private input or transport exceptions.

The merchant adapter handles TOML, XML, authentication, retries and field mapping. The shared Pricing model evaluates promotions at an explicit observation time. The application stores the resulting quote. Discovery applies the same condition, availability, freshness, FX and delivered-price rules to every quote. The financial engine accepts a Simulation without provider metadata.

Only merchant XML is wired into the collection CLI. Tests also supply an in-memory synthetic provider to exercise collection, discovery and profitability without marketplace access. Live provider integration belongs to Phase 2B.

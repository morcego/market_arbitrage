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

Imports serialize writes with a transaction-scoped PostgreSQL table lock. Ordinary reads continue. Discovery loads the selected catalogs in memory, groups by product, and persists valid comparisons in one transaction. This favors a small local dataset. Profile memory and transaction duration before larger feeds. See [ADR 1](decisions/001-monolith.md) and [ADR 2](decisions/002-history.md).

# ADR 1 — Modular monolith

Accepted. A small local catalog and one operator need consistent transactions and reproducible calculations. Use a single Python application, typed adapter boundary and PostgreSQL. Pass a session into services, keeping financial rules independent of storage and HTTP. This reduces operational dependencies. Long imports occupy a worker and require bounded batches.

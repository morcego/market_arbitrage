# Working in Market Arbitrage

Use Python 3.12+ and uv. Keep uv.lock current. Run make lint, make typecheck and make test. Integration tests need Docker and use isolated PostgreSQL schemas. Use make up, make migrate and make seed for HTTP verification.

Keep the domain independent of SQLAlchemy and FastAPI. Use Decimal, aware UTC timestamps and explicit original currencies. Test fee and threshold changes at equality and one cent beyond. Add Alembic revisions for schema changes and verify upgrade and downgrade. Preserve append-only history, synthetic flags and replay safety.

Keep secrets in ignored local configuration. Bind development ports to loopback. Do not fetch listing URLs or execute purchases. Update the API and financial documentation when assumptions change.

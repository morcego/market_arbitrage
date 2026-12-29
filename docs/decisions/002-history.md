# ADR 2 — Append-only observations and calculation snapshots

Accepted. Imported feeds can repeat or arrive out of sequence. Keep the latest quote on each offer for quick comparisons and enforce unique observation times in PostgreSQL. First receipt wins at equal timestamps. Corrections require a new timestamp. Persist calculation inputs and results together so strategy changes do not rewrite history. This increases storage and requires explicit run filtering.

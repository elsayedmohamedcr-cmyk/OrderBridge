# OrderBridge
### Resilient REST API integration & data quality

OrderBridge is a runnable portfolio reference project for an order synchronization workflow. It models a common integration problem: an upstream service can return incomplete, duplicate, stale or conflicting records, and a successful HTTP response alone does not establish data quality.

The demo uses synthetic order data, a local HTTP server, Python and SQLite. It is not connected to a real employer, ERP platform or production system.

## Architecture

```mermaid
flowchart LR
    A["Source order API"] --> B["HTTP client: pagination + retry"]
    B --> C["Validation + duplicate checks"]
    C -->|Invalid / conflicts| Q["Quarantine"]
    C -->|Valid unique orders| D["Transactional upsert"]
    D --> E[("SQLite target")]
    E --> F["Reconciliation checks"]
    F --> G["JSON run report + structured logs"]
    Q --> G
    B -->|Unrecoverable error| H["Failed run; no order writes"]
```

## Run locally

Requires Python 3.11+; no third-party dependencies. From the repository root:

Terminal 1:
```sh
python -m orderbridge.mock_api --scenario mixed
```

Terminal 2:
```sh
python -m orderbridge.pipeline --db orders.db --report artifacts/run.json
python -m orderbridge.pipeline --db orders.db --report artifacts/rerun.json
python -m unittest discover -s tests -v
```

The first mixed run reports six source records: three accepted unique orders, one exact duplicate and two rejected rows. On a clean target, three orders are written. A second run against the same source reports three unchanged orders and zero applied writes; audit/quarantine history is recorded per run.

To try another scenario, stop the first server (Ctrl+C) and restart it with one of these values:

| Scenario | Expected behavior |
| --- | --- |
| clean | Three orders in two API pages |
| mixed | Invalid records quarantined; exact duplicate deduplicated |
| transient | First two calls return HTTP 503; retry succeeds |
| unavailable | Retries exhausted; no target order changes |
| cycle | Repeated pagination cursor detected, run fails safely |
| conflict | Contradictory records for an ID quarantined together |

The CLI exits nonzero for integration failures. Reports and logs contain run identifiers for investigation. The JSON file is a convenient export; the database is the authoritative audit record.

## Data quality contract

- IDs must be nonempty strings, no more than 80 characters.
- Amounts are nonnegative integer minor units with an upper bound. Floating point and boolean values are rejected.
- Currency and status must be from supported sets.
- Timestamps must be ISO-compatible and timezone-aware; normalized to UTC.
- Exact normalized duplicates collapse into one row; conflicting duplicate IDs are quarantined rather than arbitrarily selecting a winner.
- Older source records cannot overwrite newer target records. An equal timestamp with different source and target fields fails the transaction.
- Reconciliation reports source IDs missing from the target and field mismatches, excluding deliberately preserved newer target values. Target-only IDs are informational: the integration implements upserts, not deletion or full replacement.

The report checks the accounting invariant:

`source_rows = accepted_unique + exact_duplicates + rejected_rows`

This is a scoped reconciliation check, not a financial audit.

## Tests and tools

- Python standard library: HTTP, validation, logging and command-line execution.
- SQLite: primary keys, transactions, order records, run audit, quarantine.
- GitHub Actions workflow: run the unittest suite on Python 3.11 and 3.12 after pushing.
- Postman: import [the included collection](examples/OrderBridge.postman_collection.json) with the mock server running.
- SQL inspection: see [sample queries](examples/inspect.sql).
- [Design decisions and limitations](docs/design.md)
- [Learning and interview walkthrough](docs/walkthrough.md)
- [Example report](examples/mixed-report.json) (captured from a real local synthetic-data run).

## Scope

This is a local reference implementation, not a production-ready distributed service. A production integration would need authentication, TLS configuration, secure secrets, stronger schema/version contracts, rate-limit policy (including Retry-After), deployment monitoring, a durable staging strategy for large datasets, privacy controls, and operational review. The in-memory batch is bounded by the maximum page count and response size but is not designed for very large volumes. SQLite is used intentionally to keep the project easy to reproduce.

-- Use with sqlite3 orders.db, after running the pipeline.
SELECT id, amount_cents, currency, status, updated_at FROM orders ORDER BY id;
SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status;
SELECT run_id, started_at, status FROM runs ORDER BY started_at DESC;
SELECT reason, COUNT(*) AS rejected FROM quarantine GROUP BY reason;
SELECT id, COUNT(*) AS occurrences FROM orders GROUP BY id HAVING COUNT(*) > 1;

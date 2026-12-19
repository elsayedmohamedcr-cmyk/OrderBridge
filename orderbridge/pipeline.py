"""Fetch pages, validate records, quarantine invalid rows, reconcile and persist."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import urlopen
import uuid

LOG = logging.getLogger("orderbridge")
RETRYABLE = {429, 500, 502, 503, 504}
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
 id TEXT PRIMARY KEY, amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0),
 currency TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
 run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, status TEXT NOT NULL,
 report_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quarantine (
 run_id TEXT NOT NULL REFERENCES runs(run_id), row_number INTEGER NOT NULL,
 reason TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(run_id, row_number)
);
"""

class IntegrationError(Exception):
    pass

def event(name, **fields):
    LOG.info(json.dumps({"event": name, **fields}, sort_keys=True))

def fetch_page(base_url, page, attempts=3, timeout=3.0, sleep=time.sleep):
    parts = urlsplit(base_url)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise IntegrationError("Expected HTTP(S) source URL")
    url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode({"page": page}), ""))
    for attempt in range(1, attempts + 1):
        try:
            with urlopen(url, timeout=timeout) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise IntegrationError("Page exceeds size limit")
                return json.loads(raw)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if code not in RETRYABLE:
                raise IntegrationError(f"HTTP {code} at page {page}") from exc
            reason = f"HTTP {code}"
        except (URLError, TimeoutError) as exc:
            reason = type(exc).__name__
        except (ValueError, UnicodeError) as exc:
            raise IntegrationError(f"Invalid JSON at page {page}") from exc
        if attempt == attempts:
            raise IntegrationError(f"Retry budget exhausted: {reason}, page {page}")
        event("retry", page=page, attempt=attempt, reason=reason)
        sleep(0.1 * 2 ** (attempt - 1))

def fetch_all(base_url, max_pages=100, **kwargs):
    rows, seen = [], set()
    page = 1
    while page is not None:
        if type(page) is not int or page < 1 or page in seen or len(seen) >= max_pages:
            raise IntegrationError("Invalid, repeated or excessive pagination")
        seen.add(page)
        payload = fetch_page(base_url, page, **kwargs)
        if not isinstance(payload, dict) or not isinstance(payload.get("orders"), list) or "next_page" not in payload:
            raise IntegrationError("Invalid response envelope")
        rows.extend(payload["orders"])
        event("page_fetched", page=page, rows=len(payload["orders"]))
        page = payload["next_page"]
    return rows, len(seen)

def normalize(row):
    if not isinstance(row, dict):
        raise ValueError("record must be an object")
    oid = row.get("id")
    if not isinstance(oid, str) or not oid.strip() or len(oid) > 80:
        raise ValueError("invalid id")
    amount = row.get("amount_cents")
    if type(amount) is not int or not 0 <= amount <= 10**12:
        raise ValueError("invalid amount_cents")
    currency = row.get("currency")
    if currency not in ("CZK", "EUR", "USD"):
        raise ValueError("invalid currency")
    status = row.get("status")
    if status not in ("pending", "paid", "cancelled"):
        raise ValueError("invalid status")
    try:
        dt = datetime.fromisoformat(row["updated_at"].replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError()
        stamp = dt.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, AttributeError, KeyError, TypeError, OverflowError):
        raise ValueError("invalid updated_at") from None
    return (oid.strip(), amount, currency, status, stamp)

def classify(rows):
    groups, rejected = defaultdict(list), []
    for index, row in enumerate(rows, 1):
        try:
            normalized = normalize(row)
        except ValueError as exc:
            rejected.append((index, str(exc), row))
            continue
        groups[normalized[0]].append((index, normalized, row))
    valid, duplicates = {}, 0
    for oid, group in groups.items():
        distinct = {entry[1] for entry in group}
        if len(distinct) != 1:
            rejected.extend((i, "conflicting records for same ID", r) for i, _, r in group)
        else:
            valid[oid] = group[0][1]
            duplicates += len(group) - 1
    return valid, rejected, duplicates

def save_report(report, report_path):
    if report_path:
        path = Path(report_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

def run(base_url, db_path, report_path=None, **fetch_options):
    run_id = str(uuid.uuid4())
    started = datetime.now(timezone.utc).isoformat()
    report = {"run_id": run_id, "started_at": started}
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(SCHEMA)
        try:
            rows, pages = fetch_all(base_url, **fetch_options)
            valid, rejected, duplicates = classify(rows)
            applied, unchanged, stale = 0, 0, 0
            with conn:
                # A writer lock keeps the snapshot and upserts consistent.
                conn.execute("BEGIN IMMEDIATE")
                for oid, record in sorted(valid.items()):
                    existing = conn.execute("SELECT id, amount_cents, currency, status, updated_at FROM orders WHERE id=?", (oid,)).fetchone()
                    if existing == record:
                        unchanged += 1
                    elif existing and existing[-1] > record[-1]:
                        stale += 1
                    elif existing and existing[-1] == record[-1]:
                        raise IntegrationError(f"Destination conflict at identical timestamp for {oid}")
                    else:
                        conn.execute("INSERT INTO orders VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET amount_cents=excluded.amount_cents,currency=excluded.currency,status=excluded.status,updated_at=excluded.updated_at", record)
                        applied += 1
                observed = {row[0]: tuple(row) for row in conn.execute("SELECT id, amount_cents, currency, status, updated_at FROM orders")}
                missing = sorted(set(valid) - set(observed))
                mismatched = sorted(oid for oid in valid.keys() & observed.keys()
                                    if valid[oid] != observed[oid] and observed[oid][-1] <= valid[oid][-1])
                target_only = sorted(set(observed) - set(valid))
                if missing or mismatched:
                    raise IntegrationError("Post-write reconciliation failed")
                report.update(status="completed_with_rejections" if rejected else "completed",
                    pages=pages, source_rows=len(rows), accepted_unique=len(valid), exact_duplicates=duplicates,
                    rejected_rows=len(rejected), applied=applied, unchanged=unchanged, stale=stale,
                    reconciliation={"missing_ids": missing, "mismatched_ids": mismatched,
                                    "target_only_ids": target_only},
                    rejection_reasons=dict(Counter(reason for _, reason, _ in rejected)))
                assert len(rows) == len(valid) + duplicates + len(rejected)
                conn.execute("INSERT INTO runs VALUES (?,?,?,?)", (run_id, started, report["status"], json.dumps(report)))
                conn.executemany("INSERT INTO quarantine VALUES (?,?,?,?)", [(run_id, idx, reason, json.dumps(row)) for idx, reason, row in rejected])
        except IntegrationError as exc:
            report.update(status="failed", error=str(exc))
            with conn:
                conn.execute("INSERT INTO runs VALUES (?,?,?,?)", (run_id, started, "failed", json.dumps(report)))
        save_report(report, report_path)
        event("run_finished", run_id=run_id, status=report["status"])
        return report
    finally:
        conn.close()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000/orders")
    parser.add_argument("--db", default="orders.db")
    parser.add_argument("--report", default="artifacts/run.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    report = run(args.url, args.db, args.report)
    print(json.dumps(report, indent=2))
    raise SystemExit(1 if report["status"] == "failed" else 0)

if __name__ == "__main__":
    main()

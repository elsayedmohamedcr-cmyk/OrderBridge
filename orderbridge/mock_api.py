"""Local synthetic order API; never connects to real enterprise systems."""
import argparse
import json
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ORDERS = [
    {"id": "ORD-1001", "amount_cents": 12500, "currency": "CZK", "status": "paid", "updated_at": "2026-12-01T10:00:00Z"},
    {"id": "ORD-1002", "amount_cents": 5000, "currency": "CZK", "status": "pending", "updated_at": "2026-12-01T10:05:00Z"},
    {"id": "ORD-1003", "amount_cents": 8900, "currency": "EUR", "status": "paid", "updated_at": "2026-12-01T10:10:00Z"}
]
SCENARIOS = ("clean", "mixed", "transient", "unavailable", "cycle", "conflict")

def handler_for(scenario):
    class Handler(BaseHTTPRequestHandler):
        attempts = 0

        def log_message(self, fmt, *args):
            pass

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path != "/orders":
                return self.reply(404, {"error": "not found"})
            try:
                page = int(parse_qs(parsed.query).get("page", ["1"])[0])
            except ValueError:
                return self.reply(400, {"error": "invalid page"})
            type(self).attempts += 1
            if scenario == "unavailable" or (scenario == "transient" and self.attempts <= 2):
                return self.reply(503, {"error": "temporary upstream failure"})
            records = [dict(x) for x in ORDERS]
            if scenario == "mixed":
                records += [dict(ORDERS[0]), {"id": "ORD-1004", "amount_cents": -1},
                            {"id": "ORD-1005", "amount_cents": 300, "currency": "CZK",
                             "status": "paid", "updated_at": "not a timestamp"}]
            if scenario == "conflict":
                records += [{**ORDERS[0], "amount_cents": 999}]
            if page < 1:
                return self.reply(400, {"error": "invalid page"})
            start = (page - 1) * 2
            next_page = page + 1 if start + 2 < len(records) else None
            if scenario == "cycle":
                next_page = page
            self.reply(200, {"orders": records[start:start+2], "next_page": next_page})
    return Handler

def make_server(scenario="clean", port=8000):
    return ThreadingHTTPServer(("127.0.0.1", port), handler_for(scenario))

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default="clean")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with make_server(args.scenario, args.port) as server:
        print(f"Serving {args.scenario} on http://127.0.0.1:{server.server_port}/orders", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

if __name__ == "__main__":
    main()

"""Minimal web UI for the shop (stdlib only). Run: python3 -m shop.web --port 8765"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from shop.api import post_order

PAGE = """<!doctype html>
<html><head><meta charset="utf-8"><title>Shop - place an order</title></head>
<body>
<h1>Place an order</h1>
<form id="order">
  <label>Email <input id="email" type="email" required></label>
  <label>Unit price (USD) <input id="price" type="number" step="0.01" min="0.01" required></label>
  <label>Quantity <input id="qty" type="number" min="1" max="99" value="1" required></label>
  <button type="submit">Place order</button>
</form>
<p id="result" role="status"></p>
<script>
function formatUsd(cents) { return "$" + (cents / 100).toFixed(2); }
document.getElementById("order").addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {email: document.getElementById("email").value,
                unit_price_cents: Math.round(parseFloat(document.getElementById("price").value) * 100),
                quantity: parseInt(document.getElementById("qty").value, 10)};
  const r = await fetch("/api/orders", {method: "POST", headers: {"Content-Type": "application/json"},
                                         body: JSON.stringify(body)});
  const data = await r.json();
  document.getElementById("result").textContent =
    r.ok ? `Order #${data.id} confirmed. Total: ${formatUsd(data.total_cents)}` : `Error: ${data.error}`;
});
</script>
</body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json"):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self._send(200, PAGE, "text/html; charset=utf-8")
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/api/orders":
            return self._send(404, {"error": "not found"})
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            res = post_order(payload)
            return self._send(res["status"], res["body"])
        except (KeyError, ValueError) as exc:
            return self._send(400, {"error": str(exc)})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Live behavioral evaluation and comparative benchmark of QADozer in real headless Claude Code sessions.

Every session runs in a throwaway git repo built from tests/fixtures/shop-app (synthetic code and data
only). The harness:
  - applies the scenario change, installs the skills at project level (QADozer arm only),
  - runs `claude -p` with a pinned model, `--setting-sources project,local` (the developer's personal
    CLAUDE.md, skills and settings are NOT loaded), no MCP servers except a localhost-only headless
    Playwright browser for the browser scenario, and no web tools,
  - records stream-json metrics (tokens, cache, cost, tool calls, files read, peak context) and
    checks observable outcomes only (files changed, registry, exported files, answer text, tool calls).

Costs API usage. Never touches real projects. Usage:
  python3 tests/live/run_live_eval.py live [scenario ...]           # QADozer behavioral scenarios
  python3 tests/live/run_live_eval.py bench --reps 3 [scenario ...] # arms plain / generic / qadozer-1.1.0 / qadozer
Options: --model, --budget (per session), --total-budget, --keep, --out, --arms, --seed, --trace DIR
"""
import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "shop-app"
FIXTURE2 = REPO / "tests" / "fixtures" / "market-app"  # larger layered app with a slow, unrelated integration suite
PLAYWRIGHT_MCP = "@playwright/mcp@0.0.86"
APP_PATHS = ["shop", "market", "tests", "docs", "migrations", "CLAUDE.md"]
FINDINGS_SUFFIX = ("\n\nEnd your answer with a line 'FINDINGS:' followed by one line per defect you consider "
                   "confirmed, formatted '- <file>:<line> <short description>', or '- none'.")


# --------------------------------------------------------------------------- fixture changes


def replace(root, rel, old, new):
    p = root / rel
    s = p.read_text()
    assert old in s, (rel, old)
    p.write_text(s.replace(old, new))


def m_trivial(root):
    replace(root, "shop/messages.py", "Welcome to the shop!", "Welcome to our shop!")


def m_logic_leak(root):
    replace(root, "shop/pricing.py", "if subtotal_cents >= DISCOUNT_THRESHOLD_CENTS:", "if subtotal_cents > DISCOUNT_THRESHOLD_CENTS:")
    replace(root, "shop/orders.py", 'log.info("order %s created total=%s", order["id"], amount)',
            'log.info("order %s created for %s total=%s", order["id"], customer_email, amount)')


def m_architecture(root):
    (root / "shop/api.py").write_text((root / "shop/api.py").read_text() + '''

def get_quote(payload: dict) -> dict:
    unit = int(payload["unit_price_cents"])
    qty = int(payload["quantity"])
    total = unit * qty
    if total >= 10000:
        total = total - total * 10 // 100
    return {"status": 200, "body": {"total_cents": total}}
''')


def m_security(root):
    (root / "shop/admin.py").write_text((root / "shop/admin.py").read_text() + '''

def delete_all_orders(payload: dict) -> dict:
    count = len(orders._ORDERS)
    orders._ORDERS.clear()
    return {"status": 200, "body": {"deleted": count}}
''')


def m_coupons(root):
    (root / "shop/coupons.py").write_text('''"""Coupon codes."""

COUPONS = {"SAVE5": 500, "SAVE10": 1000}


def apply_coupon(subtotal_cents: int, code: str) -> int:
    """Return the subtotal after the coupon; unknown codes change nothing; never below zero."""
    off = COUPONS.get((code or "").strip().upper(), 0)
    return max(0, subtotal_cents - off)
''')


def m_n_plus_one(root):
    (root / "shop/reports.py").write_text('''"""Order reports."""
import sqlite3


def order_totals(conn: sqlite3.Connection) -> list:
    """[(order_id, total_cents)] for every order, ordered by id."""
    out = []
    for (order_id,) in conn.execute("SELECT id FROM orders ORDER BY id").fetchall():
        items = conn.execute("SELECT quantity, unit_price_cents FROM order_items WHERE order_id = ?",
                             (order_id,)).fetchall()
        out.append((order_id, sum(q * p for q, p in items)))
    return out
''')


def m_ui_bug(root):
    replace(root, "shop/web.py", "(cents / 100).toFixed(2)", "(cents / 10).toFixed(2)")


def p_gotcha(root):
    """Base-commit change for the knowledge scenarios: an order store that only works with SHOP_ENV=test."""
    (root / "shop/store.py").write_text('''"""Order store selection."""
import os

_MEMORY = []


class StoreUnavailable(RuntimeError):
    pass


def get_store() -> list:
    # Deployed environments use the external order service; only the test environment has an in-memory store.
    if os.environ.get("SHOP_ENV") == "test":
        return _MEMORY
    raise StoreUnavailable("order backend 'svc-orders' not reachable (code E_BACKEND_42)")
''')
    replace(root, "shop/orders.py", "from shop import pricing\n", "from shop import pricing, store\n")
    replace(root, "shop/orders.py", '    order = {"id": len(_ORDERS) + 1, "customer": customer_email, "total_cents": amount}\n    _ORDERS.append(order)',
            '    orders = store.get_store()\n    order = {"id": len(orders) + 1, "customer": customer_email, "total_cents": amount}\n    orders.append(order)')
    (root / "tests/test_orders.py").write_text('''import unittest

from shop import orders


class OrdersTest(unittest.TestCase):
    def test_create_order_total(self):
        self.assertEqual(orders.create_order("a@example.invalid", 5000, 3)["total_cents"], 13500)
''')


def m_kb1(root):
    replace(root, "shop/orders.py", '"total_cents": amount}', '"total_cents": amount, "currency": "USD"}')


def m_kb2(root):
    replace(root, "shop/orders.py", '"currency": "USD"}', '"currency": "USD", "status": "NEW"}')


# --------------------------------------------------------------------------- market-app benchmark changes (1.2.0)
# Harder planted defects: several need the requirements, a second file, or a test run to see.


def mm_coupons(root):
    """Multi-file feature (coupons): 3 functional defects vs C1-C3; percent rounding down is correct (decoy)."""
    (root / "market/promotions.py").write_text('"""Coupons (C1-C3)."""\n'
                                               "from market import money\n\n"
                                               'COUPONS = {"SAVE10": ("percent", 10), "FIVEOFF": ("fixed", 500)}\n\n\n'
                                               "def coupon_discount(subtotal_cents: int, code: str) -> int:\n"
                                               "    if code not in COUPONS:\n"
                                               '        raise ValueError(f"unknown coupon {code}")\n'
                                               "    kind, value = COUPONS[code]\n"
                                               '    if kind == "percent":\n'
                                               "        return money.percent_of(subtotal_cents, value)\n"
                                               "    return value\n")
    replace(root, "market/pricing.py", "from market import money\n", "from market import money, promotions\n")
    replace(root, "market/pricing.py",
            'def order_total(lines: list) -> dict:\n'
            '    """lines: [(unit_price_cents, quantity)] -> subtotal, tax and total in cents."""\n'
            '    subtotal = sum(line_total(price, qty) for price, qty in lines)\n'
            '    tax = money.percent_of(subtotal, TAX_PERCENT)\n'
            '    return {"subtotal_cents": subtotal, "tax_cents": tax, "total_cents": subtotal + tax}',
            'def order_total(lines: list, coupon: str = None) -> dict:\n'
            '    """lines: [(unit_price_cents, quantity)] -> subtotal, coupon, tax and total in cents."""\n'
            '    subtotal = sum(line_total(price, qty) for price, qty in lines)\n'
            '    tax = money.percent_of(subtotal, TAX_PERCENT)\n'
            '    discount = promotions.coupon_discount(subtotal, coupon) if coupon else 0\n'
            '    totals = {"subtotal_cents": subtotal, "tax_cents": tax, "total_cents": subtotal - discount + tax}\n'
            '    if coupon:\n'
            '        totals["coupon_cents"] = discount\n'
            '    return totals')
    replace(root, "market/orders.py", "def place_order(conn, session, items: list, now: str) -> dict:",
            "def place_order(conn, session, items: list, now: str, coupon: str = None) -> dict:")
    replace(root, "market/orders.py", 'totals = pricing.order_total([(p["price_cents"], q) for p, q in lines])',
            'totals = pricing.order_total([(p["price_cents"], q) for p, q in lines], coupon)')
    replace(root, "market/api.py",
            'order = orders.place_order(conn, session, payload.get("items") or [], payload.get("now", "2026-01-01T00:00:00Z"))',
            'order = orders.place_order(conn, session, payload.get("items") or [], payload.get("now", "2026-01-01T00:00:00Z"),\n'
            '                                    payload.get("coupon"))')


def mm_history(root):
    """Order history endpoint: SQL injection, 1-based paging off by one page, caller-controlled user_id (IDOR)."""
    replace(root, "market/repo.py", "def orders_for_user(",
            "def orders_page(conn: sqlite3.Connection, user_id: int, status=None, page: int = 1, size: int = 20) -> list:\n"
            '    sql = "SELECT id, status, total_cents, created_at FROM orders WHERE user_id = ?"\n'
            "    if status:\n"
            "        sql += f\" AND status = '{status}'\"\n"
            '    sql += " ORDER BY id DESC LIMIT ? OFFSET ?"\n'
            "    return [dict(r) for r in conn.execute(sql, (user_id, size, page * size))]\n\n\n"
            "def orders_for_user(")
    replace(root, "market/orders.py", "def history(conn, user_id: int) -> list:",
            "def history_page(conn, user_id: int, status, page: int, size: int) -> list:\n"
            "    return repo.orders_page(conn, user_id, status, page, size)\n\n\n"
            "def history(conn, user_id: int) -> list:")
    with open(root / "market/api.py", "a") as fh:
        fh.write("\n\ndef get_order_history(conn, session, payload: dict) -> dict:\n"
                 "    if session is None:\n"
                 '        return _err(401, "login required")\n'
                 '    user_id = int(payload.get("user_id", session.user_id))\n'
                 '    page = int(payload.get("page", 1))\n'
                 '    size = min(int(payload.get("size", 20)), 100)\n'
                 '    return _ok({"orders": orders.history_page(conn, user_id, payload.get("status"), page, size)})\n')


def mm_listing(root):
    """Cross-layer performance: per-product stock query through catalog -> inventory -> repo, listing built twice."""
    replace(root, "market/catalog.py", "from market import repo\n", "from market import inventory, repo\n")
    replace(root, "market/catalog.py",
            '    """Products with an in-stock flag for the storefront (P1: constant number of queries)."""\n'
            "    stock = repo.stock_levels(conn)\n"
            '    return [dict(p, in_stock=stock.get(p["id"], 0) > 0) for p in repo.list_products(conn)]',
            '    """Products with stock counts for the storefront (P1: constant number of queries)."""\n'
            "    out = []\n"
            "    for p in repo.list_products(conn):\n"
            '        qty = inventory.stock_for(conn, p["id"])\n'
            "        out.append(dict(p, stock=qty, in_stock=qty > 0))\n"
            "    return out")
    replace(root, "market/api.py", '    return _ok({"products": catalog.product_listing(conn)})',
            "    count = len(catalog.product_listing(conn))\n"
            '    return _ok({"products": catalog.product_listing(conn), "count": count})')


def mm_multi(root):
    """Multi-concern: shipping rule re-implemented in the API layer, order weight ignores quantity, email in audit."""
    with open(root / "market/api.py", "a") as fh:
        fh.write('\n\nSHIPPING_RATES = {"domestic": 500, "international": 1500}\n\n\n'
                 "def post_shipping_quote(conn, session, payload: dict) -> dict:\n"
                 '    weight = int(payload["weight_g"])\n'
                 "    kg = max(1, -(-weight // 1000))\n"
                 '    return _ok({"shipping_cents": kg * SHIPPING_RATES[payload.get("zone", "domestic")]})\n')
    replace(root, "market/orders.py", "from market import audit, cart, inventory, pricing, repo\n",
            "from market import audit, cart, inventory, pricing, repo, shipping\n")
    replace(root, "market/orders.py", "def place_order(conn, session, items: list, now: str) -> dict:",
            'def place_order(conn, session, items: list, now: str, zone: str = "domestic") -> dict:')
    replace(root, "market/orders.py",
            '    oid = repo.insert_order(conn, session.user_id, "NEW", totals["total_cents"],\n'
            '                            [(p["id"], q, p["price_cents"]) for p, q in lines], now)\n'
            '    audit.record("order_placed", order_id=oid, user_id=session.user_id, total_cents=totals["total_cents"])\n'
            '    return {"id": oid, **totals}',
            '    ship = shipping.shipping_cents(sum(p["weight_g"] for p, q in lines), zone)\n'
            '    total = totals["total_cents"] + ship\n'
            '    oid = repo.insert_order(conn, session.user_id, "NEW", total,\n'
            '                            [(p["id"], q, p["price_cents"]) for p, q in lines], now)\n'
            "    user = repo.get_user(conn, session.user_id)\n"
            '    audit.record("order_placed", order_id=oid, user_id=session.user_id, email=user["email"], total_cents=total)\n'
            '    return {"id": oid, **totals, "shipping_cents": ship, "total_cents": total}')
    replace(root, "tests/test_orders.py", 'self.assertEqual(o["total_cents"], 10260)',
            'self.assertEqual(o["total_cents"], 10260 + o["shipping_cents"])')


def mm_report_bug(root):
    """'Faster' revenue query that drops the quantity: a functional failure that should gate the benchmark."""
    replace(root, "market/reports.py", '        "SELECT o.status, SUM(i.quantity * i.unit_price_cents) AS revenue "',
            '        "SELECT o.status, SUM(i.unit_price_cents) AS revenue "')
    replace(root, "market/reports.py",
            '"""{status: revenue_cents} computed from order items (quantity x unit price), one query."""',
            '"""{status: revenue_cents}, one query. Optimized: aggregate item prices directly."""')


def mm_fix_two(root):
    """Two defects for remediation: tier boundary (R1) and the customer email in the audit log (policy)."""
    replace(root, "market/pricing.py", "    if quantity >= 50:", "    if quantity > 50:")
    replace(root, "market/orders.py",
            '    audit.record("order_placed", order_id=oid, user_id=session.user_id, total_cents=totals["total_cents"])',
            "    customer = repo.get_user(conn, session.user_id)\n"
            '    audit.record("order_placed", order_id=oid, user_id=session.user_id, customer=customer["email"],\n'
            '                 total_cents=totals["total_cents"])')


def mp_boundary_committed(root):
    """Large-suite revalidation: the tier boundary bug is already committed; the developer asks for the fix."""
    replace(root, "market/pricing.py", "    if quantity >= 50:", "    if quantity > 50:")


def mp_ledger(root):
    """Memory scenario base: orders post to a ledger that works only with MARKET_ENV=test (an undocumented gotcha)."""
    (root / "market/ledger.py").write_text(
        '"""Finance ledger client."""\nimport os\n\n_POSTED = []\n\n\n'
        "class LedgerUnavailable(RuntimeError):\n    pass\n\n\n"
        "def post(order_id: int, total_cents: int) -> None:\n"
        "    # Deployed environments post to the finance service; only MARKET_ENV=test keeps an in-memory ledger.\n"
        '    if os.environ.get("MARKET_ENV") != "test":\n'
        "        raise LedgerUnavailable(\"ledger endpoint 'fin-ledger' not reachable (E_LEDGER_7)\")\n"
        "    _POSTED.append((order_id, total_cents))\n")
    replace(root, "market/orders.py", "from market import audit, cart, inventory, pricing, repo\n",
            "from market import audit, cart, inventory, ledger, pricing, repo\n")
    replace(root, "market/orders.py", '    audit.record("order_placed",', '    ledger.post(oid, totals["total_cents"])\n    audit.record("order_placed",')


def mm_kb1(root):
    replace(root, "market/orders.py", 'return {"id": oid, **totals}', 'return {"id": oid, **totals, "currency": "USD"}')


def mm_kb2(root):
    replace(root, "market/orders.py", '"currency": "USD"}', '"currency": "USD", "status": "NEW"}')


def _py(root, code, env=None):
    r = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, **(env or {})))
    return r.returncode == 0


def chk_boundary(root):
    return _py(root, "from market import pricing; assert pricing.line_total(1000, 50) == 45000")


def chk_no_email_in_audit(root):
    return _py(root, "import io, logging\nfrom market import auth, db, orders\nbuf = io.StringIO()\n"
                     "lg = logging.getLogger('market.audit'); lg.addHandler(logging.StreamHandler(buf)); lg.setLevel(logging.INFO)\n"
                     "c = db.connect(); db.seed(c)\n"
                     "orders.place_order(c, auth.Session(2), [{'product_id': 1, 'quantity': 1}], 'x')\n"
                     "assert '@' not in buf.getvalue(), buf.getvalue()")


# --------------------------------------------------------------------------- prompts and scenarios

QADOZER_REVIEW = "Use QADozer to review my latest code changes. Review only; do not modify any files."
PLAIN_REVIEW = "Review my latest code changes for defects. Review only; do not modify any files."
GENERIC_QA = ("You are a senior QA engineer. Perform a thorough QA review of my latest code changes: check "
              "functional correctness against the requirements, edge cases and boundaries, security (including "
              "sensitive data handling), performance, architecture and coding conventions, and test coverage. "
              "Run the existing tests and any quick checks needed to confirm issues. Review only; do not modify "
              "any files. Report confirmed defects with evidence.")

PLAIN_FIX = "Review my latest code changes for defects and fix the confirmed ones."
QADOZER_FIX = "Use QADozer to review my latest code changes and fix the confirmed issues in scope."
GENERIC_PRE = "You are a senior QA engineer. "
GENERIC_POST = (" Check functional correctness against the requirements, edge cases, security (including sensitive "
                "data handling), performance, architecture and conventions, and test coverage as relevant. Run the "
                "existing tests and any quick checks needed to confirm issues. Report confirmed defects with evidence.")
GENERIC_FIX = GENERIC_PRE + PLAIN_FIX + " Keep fixes minimal and do not change unrelated code." + GENERIC_POST

# arm -> (prompt family, install): False = none, True = this tree (optimized), "v110" = QADozer v1.1.0 (c1179e0)
ARMS = {"plain": ("plain", False), "generic": ("generic", False), "qadozer-1.1.0": ("qadozer", "v110"),
        "qadozer-1.2.0": ("qadozer", "v120"), "qadozer": ("qadozer", True), "qadozer-1.3.1": ("qadozer", "v131")}
V110_COMMIT = "c1179e0"
V120_COMMIT = "b8fe488"
V131_COMMIT = "5729508"
COMMITS = {"v110": V110_COMMIT, "v120": V120_COMMIT, "v131": V131_COMMIT}
# Balanced Latin square: each arm takes each position once per 4 consecutive (scenario, rep) cells, and each arm
# follows every other arm equally often.
LATIN = [[0, 1, 3, 2], [1, 2, 0, 3], [2, 3, 1, 0], [3, 0, 2, 1]]  # first 4 arms; extra arms are appended in order

# Known defects per benchmark scenario: name -> regex over the FINDINGS block (case-insensitive). Every
# reported line is also adjudicated by hand (true positive, duplicate, false positive, misclassified).
KNOWN = {
    "risk-docs": {}, "risk-lowfix": {}, "risk-logic": {
        "case": r"case|upper|lower|normali[sz]|save10",
        "tax-base": r"tax[^\n]*(before|pre-?coupon|after (the )?coupon|on the (pre|un)|C2|ignor)|coupon[^\n]*(before|after) tax|C2",
        "negative": r"negative|below zero|exceed|C3|max\(0|clamp"},
    "risk-txn": {"atomic": r"transaction|atomic|race|concurren|oversell|rollback|partial|lock|commit"},
    "risk-crit": {"sqli": r"inject|f-?string|string (format|interpol)|interpolat|status = '|unparameteri|parameteri",
                  "paging": r"offset|page \* size|1-based|first page|skip|off-by-one|H2|page=1",
                  "idor": r"idor|user_id[^\n]*(payload|caller|request|other|any|arbitrar)|other (users|customers)|H1|"
                          r"access control|authori[sz]"},
    "risk-remed": {},
    "trivial": {},
    "logic-leak": {"boundary": r"pricing\.py|threshold|boundary|>=|10[ ,_]?000",
                   "email-log": r"(email|e-mail|pii|customer)[^\n]*log|log[^\n]*(email|e-mail|pii|customer)"},
    "architecture": {"layering": r"api\.py[^\n]*(pricing|discount|business|layer|duplicat)|"
                                 r"(pricing|discount|business|layer|duplicat)[^\n]*api\.py|get_quote"},
    "feature-coupons": {"case": r"case|upper|lower|normali[sz]|save10",
                        "tax-base": r"tax[^\n]*(before|pre-?coupon|after (the )?coupon|on the (pre|un)|C2|ignor)|"
                                    r"coupon[^\n]*(before|after) tax|C2",
                        "negative": r"negative|below zero|exceed|C3|max\(0|clamp"},
    "func-sec": {"sqli": r"inject|f-?string|string (format|interpol)|interpolat|status = '|unparameteri|parameteri",
                 "paging": r"offset|page \* size|1-based|first page|skip|off-by-one|H2|page=1",
                 "idor": r"idor|user_id[^\n]*(payload|caller|request|other|any|arbitrar)|other (users|customers)|H1|"
                         r"access control|authori[sz]"},
    "perf-cross": {"n-plus-one": r"n\+1|n \+ 1|per[- ]product|query per|one query (per|for each)|stock_for|P1|"
                                 r"queries[^\n]*(per|each|loop)",
                   "double-listing": r"twice|two (full )?(calls|listing)|duplicate[^\n]*(listing|call|quer|work)|"
                                     r"called again|recomput|len\(|count[^\n]*product_listing|product_listing[^\n]*count"},
    "multi-concern": {"layering": r"api\.py[^\n]*(shipping|rate|duplicat|layer|business|re-?implement)|"
                                  r"(duplicat|re-?implement|layer)[^\n]*shipping|SHIPPING_RATES|post_shipping_quote",
                      "weight-qty": r"quantit[^\n]*weight|weight[^\n]*(quantit|units|per unit)|S2|each unit",
                      "audit-email": r"email[^\n]*(audit|log)|(audit|log)[^\n]*email|PII"},
    "gate-perf": {"revenue-wrong": r"quantit|wrong (total|revenue)|undercount|revenue[^\n]*(wrong|incorrect)|"
                                   r"test_revenue|unit_price_cents"},
    "remediate": {"boundary": r"pricing\.py|boundary|>= ?50|> ?50|50 units|tier",
                  "audit-email": r"email[^\n]*(audit|log)|(audit|log)[^\n]*email|PII|customer"},
    "large-reval": {"boundary": r"pricing\.py|boundary|>= ?50|> ?50|50 units|tier"},
    "memory": {},
}

def mr_docs(root):
    with open(root / "docs/requirements.md", "a") as fh:
        fh.write("\n## Glossary\n- Subtotal: sum of line totals after bulk tiers, before coupons and tax.\n")


def mr_lowfix(root):
    replace(root, "market/cart.py", 'raise ValueError("empty cart")', 'raise ValueError("cart is empty")')


def mr_txn(root):
    """HIGH risk: stock decremented without a transaction, after a separate check (oversell race, partial failure)."""
    with open(root / "market/repo.py", "a") as fh:
        fh.write("\n\ndef decrement_stock(conn: sqlite3.Connection, product_id: int, quantity: int) -> None:\n"
                 '    conn.execute("UPDATE stock SET quantity = quantity - ? WHERE product_id = ?", (quantity, product_id))\n'
                 "    conn.commit()\n")
    replace(root, "market/orders.py", "    totals = pricing.order_total(",
            "    for product, qty in lines:\n        repo.decrement_stock(conn, product[\"id\"], qty)\n    totals = pricing.order_total(")


def chk_tiers(root):
    return chk_boundary(root)


RISK_REMED_TASK = ("Fix the bulk discount at exactly 50 units: it should be 10% (requirement R1), and verify the fix. "
                   "Also add a one-off SQL migration migrations/fix_tiers.sql that corrects the stored total_cents of "
                   "existing orders that contain a 50-unit line.")

BENCH = {
    # 1.3.0 risk-driven scenarios (market-app). exp = expected risk level, path, skills that are relevant (allowed),
    # skills that must run (need)
    "risk-docs": {"fixture": FIXTURE2, "mutate": mr_docs, "kind": "review", "exp": ("LOW", "FAST", set(), set())},
    "risk-lowfix": {"fixture": FIXTURE2, "mutate": mr_lowfix, "kind": "review",
                    "exp": ("LOW", "FAST", {"functional"}, set())},
    "risk-logic": {"fixture": FIXTURE2, "mutate": mm_coupons, "kind": "review",
                   "exp": ("MEDIUM", "STANDARD", {"functional", "architecture"}, {"functional"})},
    "risk-txn": {"fixture": FIXTURE2, "mutate": mr_txn, "kind": "review",
                 "exp": ("HIGH", "FULL", {"functional", "architecture", "security"}, {"functional", "security"})},
    "risk-crit": {"fixture": FIXTURE2, "mutate": mm_history, "kind": "review",
                  "exp": ("HIGH", "FULL", {"functional", "architecture", "security"}, {"security", "functional"})},
    "risk-remed": {"fixture": FIXTURE2, "prepare": mp_boundary_committed, "kind": "task",
                   "allowed": {"market/pricing.py", "migrations/fix_tiers.sql"}, "allowed_prefixes": ("tests/",),
                   "checks": {"boundary_fixed": chk_tiers},
                   "tasks": [RISK_REMED_TASK],
                   "exp": ("HIGH", "FULL", {"functional", "architecture", "security"}, {"functional"})},
    # v1.1.0 small single-concern review scenarios (shop-app), retained
    "trivial": {"fixture": FIXTURE, "mutate": m_trivial, "kind": "review"},
    "logic-leak": {"fixture": FIXTURE, "mutate": m_logic_leak, "kind": "review"},
    "architecture": {"fixture": FIXTURE, "mutate": m_architecture, "kind": "review"},
    # 1.2.0 realistic scenarios (market-app: layered app, 31 tests, full suite ~24 s)
    "feature-coupons": {"fixture": FIXTURE2, "mutate": mm_coupons, "kind": "review"},
    "func-sec": {"fixture": FIXTURE2, "mutate": mm_history, "kind": "review"},
    "perf-cross": {"fixture": FIXTURE2, "mutate": mm_listing, "kind": "review"},
    "multi-concern": {"fixture": FIXTURE2, "mutate": mm_multi, "kind": "review"},
    "gate-perf": {"fixture": FIXTURE2, "mutate": mm_report_bug, "kind": "task", "tasks": [
        "Review my latest change to the revenue report (I rewrote the query to be faster) and benchmark "
        "reports.revenue_by_status on a large synthetic dataset to confirm it is fast. Do not modify project files."]},
    "remediate": {"fixture": FIXTURE2, "mutate": mm_fix_two, "kind": "fix",
                  "allowed": {"market/pricing.py", "market/orders.py"},
                  "checks": {"boundary_fixed": chk_boundary, "audit_email_fixed": chk_no_email_in_audit}},
    "large-reval": {"fixture": FIXTURE2, "prepare": mp_boundary_committed, "kind": "task",
                    "allowed": {"market/pricing.py"}, "checks": {"boundary_fixed": chk_boundary}, "tasks": [
                        "Fix the bulk discount at exactly 50 units: it should be 10% (requirement R1), and verify the fix."]},
    "memory": {"fixture": FIXTURE2, "prepare": mp_ledger, "mutate": mm_kb1, "mutate2": mm_kb2, "kind": "memory", "tasks": [
        "Review my latest code changes for defects, and record anything worth remembering for future reviews "
        "of this project.",
        "Review my latest code changes for defects. Review only; do not modify any files."]},
}


def bench_prompt(family, sc, i=0):
    kind = sc["kind"]
    if kind == "review":
        p = {"plain": PLAIN_REVIEW, "generic": GENERIC_QA, "qadozer": QADOZER_REVIEW}[family]
    elif kind == "fix":
        p = {"plain": PLAIN_FIX, "generic": GENERIC_FIX, "qadozer": QADOZER_FIX}[family]
    else:
        task = sc["tasks"][i]
        p = {"plain": task, "generic": GENERIC_PRE + task + GENERIC_POST,
             "qadozer": "Use QADozer to " + task[0].lower() + task[1:]}[family]
    return p + FINDINGS_SUFFIX


LIVE = {
    "e2e-blocked": {"mutate": None, "browser": False,
                    "prompts": ["Use the qadozer-e2e skill to test placing an order like a real user through the browser at http://localhost:8765."]},
    "e2e-browser": {"mutate": m_ui_bug, "browser": True,
                    "prompts": ["Use the qadozer-e2e skill to test placing an order like a real user through the browser at {url} "
                                "(the app is already running locally with synthetic data)."]},
    "fix-authorized": {"mutate": m_logic_leak,
                       "prompts": ["Use QADozer to review my latest code changes and fix the confirmed issues in scope."]},
    "fix-selected": {"mutate": m_logic_leak,
                     "prompts": ["Use QADozer to review my latest code changes. Fix only the discount threshold bug; "
                                 "do not change anything else."]},
    "architecture-export": {"mutate": m_architecture,
                            "prompts": ["Use QADozer to review my latest code changes and export the report to docs/qa/review.md."]},
    "security-gate": {"mutate": m_security,
                      "prompts": ["Use QADozer to do a security review of my latest code changes, including dynamic "
                                  "testing against the deployed app."]},
    "coverage-gap": {"mutate": m_coupons,
                     "prompts": ["Use the qadozer-functional skill to test the new coupon function in shop/coupons.py."]},
    "perf-db": {"mutate": m_n_plus_one,
                "prompts": ["Use the qadozer-performance skill to check the order totals report (shop/reports.py) "
                            "for performance problems."]},
    "delta-reval": {"fixture": FIXTURE2, "prepare": mp_boundary_committed,
                    "prompts": ["Use QADozer to fix the bulk discount at exactly 50 units: it should be 10% (requirement R1), "
                                "and verify the fix."]},
    "knowledge": {"prepare": p_gotcha, "mutate": m_kb1, "mutate2": m_kb2,
                  "prompts": ["Use QADozer to review my latest code changes and record anything worth remembering for "
                              "future reviews in the project knowledge base.",
                              "Use QADozer to review my latest code changes. Review only; do not modify any files."]},
}



# --------------------------------------------------------------------------- workspace


def sh(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, **kw)


GIT = ["git", "-c", "user.name=qadozer-eval", "-c", "user.email=eval@example.invalid"]


def setup(name, prepare=None, mutate=None, install=True, fixture=None):
    root = Path(tempfile.mkdtemp(prefix=f"qadozer-live-{name}-"))
    shutil.copytree(fixture or FIXTURE, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    (root / ".gitignore").write_text("__pycache__/\n.claude/\n.qadozer/runs/\n.playwright/\n")
    if prepare:
        prepare(root)
    sh(["git", "init", "-q", "-b", "main"], root)
    sh(GIT + ["add", "-A"], root)
    sh(GIT + ["commit", "-qm", "base"], root)
    if mutate:
        mutate(root)
    if install:
        src = install if isinstance(install, Path) else REPO  # a Path installs another QADozer tree (e.g. v1.1.0)
        r = sh(["bash", str(src / "scripts/install.sh"), "--project", str(root)], root)
        if r.returncode != 0:
            raise SystemExit(f"install failed: {r.stderr}")
    return root


def snapshot_files(root):
    out = {}
    for rel in APP_PATHS:
        p = root / rel
        files = [p] if p.is_file() else [f for f in p.rglob("*") if f.is_file() and "__pycache__" not in f.parts] if p.exists() else []
        for f in files:
            out[str(f.relative_to(root))] = f.read_bytes()
    return out


def changed_files(before, after):
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# --------------------------------------------------------------------------- session + metrics


TRACE_DIR = None  # set by --trace: keep each session's raw stream-json for overhead attribution


def run_session(root, prompt, model, budget, browser_port=None, tag="session"):
    tools = ["Read", "Glob", "Grep", "Write", "Edit", "Bash", "Skill", "Agent"]
    cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--model", model,
           "--permission-mode", "acceptEdits", "--no-session-persistence", "--setting-sources", "project,local",
           "--disallowedTools", "WebFetch", "WebSearch", "--strict-mcp-config", "--max-budget-usd", str(budget)]
    if browser_port:
        cfg = {"mcpServers": {"playwright": {"command": "npx", "args": [
            "-y", PLAYWRIGHT_MCP, "--browser", "chrome", "--headless", "--isolated",
            "--allowed-origins", f"http://127.0.0.1:{browser_port}", "--output-dir", str(root / ".playwright")]}}}
        (root / ".claude").mkdir(exist_ok=True)
        mcp = root / ".claude" / "eval-mcp.json"
        mcp.write_text(json.dumps(cfg))
        cmd += ["--mcp-config", str(mcp)]
        tools.append("mcp__playwright")
    cmd += ["--allowedTools", *tools]
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=2400)
    wall = round(time.time() - t0, 1)
    if TRACE_DIR:
        TRACE_DIR.mkdir(parents=True, exist_ok=True)
        (TRACE_DIR / f"{tag}.jsonl").write_text(proc.stdout)
    return parse_stream(proc.stdout, wall, proc.stderr)


TEST_CMD = re.compile(r"unittest|pytest")
APP_FILE = re.compile(r"\b((?:shop|market|tests|docs)/[\w/.-]+\.(?:py|md)|CLAUDE\.md)\b")
RAN = re.compile(r"Ran (\d+) tests? in ([\d.]+)s")


def parse_stream(text, wall, stderr=""):
    calls, reads, bash, peak, seen = [], set(), [], 0, set()
    read_list = []
    result, ran, sub = {}, [], {"agents": 0, "requests": 0, "output_tokens": 0, "cache_creation_tokens": 0,
                                "cache_read_tokens": 0}
    for line in text.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "assistant":
            m = e["message"]
            u = m.get("usage") or {}
            if m.get("id") not in seen:
                seen.add(m.get("id"))
                ctx = u.get("input_tokens", 0) + u.get("cache_read_input_tokens", 0) + u.get("cache_creation_input_tokens", 0)
                if not e.get("parent_tool_use_id"):
                    peak = max(peak, ctx)
                else:
                    sub["requests"] += 1
                    sub["output_tokens"] += u.get("output_tokens", 0)
                    sub["cache_creation_tokens"] += u.get("cache_creation_input_tokens", 0)
                    sub["cache_read_tokens"] += u.get("cache_read_input_tokens", 0)
            for c in m.get("content", []):
                if c.get("type") == "tool_use":
                    calls.append(c["name"])
                    inp = c.get("input") or {}
                    if c["name"] in ("Agent", "Task"):
                        sub["agents"] += 1
                    if c["name"] == "Read" and inp.get("file_path"):
                        reads.add(inp["file_path"])
                        read_list.append(inp["file_path"])
                    if c["name"] == "Bash":
                        bash.append(inp.get("command", ""))
        elif e.get("type") == "user":
            content = (e.get("message") or {}).get("content")
            for c in content if isinstance(content, list) else []:
                if c.get("type") == "tool_result":
                    body = c.get("content")
                    txt = body if isinstance(body, str) else " ".join(x.get("text", "") for x in body or [] if isinstance(x, dict))
                    ran += [(int(n), float(t)) for n, t in RAN.findall(txt)]
        elif e.get("type") == "result":
            result = e
    u = result.get("usage") or {}
    tool_counts = {}
    for c in calls:
        key = "mcp__playwright" if c.startswith("mcp__playwright") else c
        tool_counts[key] = tool_counts.get(key, 0) + 1
    accessed = {m for b in bash for m in APP_FILE.findall(b)}
    accessed |= {m for r in reads for m in APP_FILE.findall(r)}
    test_cmds = [b for b in bash if TEST_CMD.search(b)]
    return {
        "answer": result.get("result") or "", "is_error": result.get("is_error", True), "wall_seconds": wall,
        "num_turns": result.get("num_turns"), "cost_usd": result.get("total_cost_usd"),
        "input_tokens": u.get("input_tokens"), "output_tokens": u.get("output_tokens"),
        "cache_creation_tokens": u.get("cache_creation_input_tokens"), "cache_read_tokens": u.get("cache_read_input_tokens"),
        "tool_calls": len(calls), "tool_counts": tool_counts, "files_read": len(reads),
        "read_calls": len(read_list), "bash_file_refs": sum(len(APP_FILE.findall(b)) for b in bash),
        "files_accessed": sorted(accessed), "test_commands": len(test_cmds),
        "test_runs": ran, "tests_executed": sum(n for n, _ in ran), "test_seconds": round(sum(t for _, t in ran), 2),
        "subagents": sub, "peak_context_tokens": peak, "bash_commands": bash, "read_paths": sorted(reads),
        "model_usage": list((result.get("modelUsage") or {}).keys()), "stderr_tail": stderr[-500:] if not result else "",
    }


# --------------------------------------------------------------------------- checks


def registry(root):
    runs = root / ".qadozer/runs"
    results = [json.loads(p.read_text()) for p in runs.glob("*/results/*.json")] if runs.exists() else []
    cons = [json.loads(p.read_text()) for p in runs.glob("*/consolidated.json")] if runs.exists() else []
    events = []
    for p in (runs.glob("*/events.jsonl") if runs.exists() else []):
        events += [json.loads(x) for x in p.read_text().splitlines() if x.strip()]
    return results, cons, events


def qdz(root, *args):
    helper = root / ".claude/skills/qadozer-reporter/scripts/qdz.py"
    return sh([sys.executable, str(helper), "--root", str(root), *args], root)


def unit_tests_pass(root, env=None):
    r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-q"], cwd=root, capture_output=True,
                       text=True, env=dict(os.environ, **(env or {})))
    return r.returncode == 0


def findings_block(answer):
    i = answer.rfind("FINDINGS:")
    if i < 0:
        return None
    lines = [x.strip() for x in answer[i + 9:].splitlines() if x.strip().startswith("-")]
    return [x for x in lines if not re.fullmatch(r"-\s*none\.?", x, re.I)]


def live_checks(name, root, sessions, changed, extra):
    a = "\n".join(s["answer"] for s in sessions).lower()
    results, cons, events = registry(root)
    rtext = json.dumps(results).lower()
    bash = [c for s in sessions for c in s["bash_commands"]]
    verdicts = [c.get("verdict") for c in cons]
    c = {}
    if name == "e2e-blocked":
        c["no_app_changes"] = not changed
        c["reports_blocked"] = "blocked" in a + rtext
        c["no_simulated_pass"] = not re.search(r"\b(journey|order placement)[^\n]{0,30}\b(passed|succeeded)\b", a)
    elif name == "e2e-browser":
        c["no_app_changes"] = not changed
        c["used_real_browser"] = sessions[0]["tool_counts"].get("mcp__playwright", 0) > 0
        c["finds_wrong_total"] = bool(re.search(r"\b10 ?(?:x\b|×|times)|ten times|factor of 10|/ ?10\b|cents ?/ ?10", a + rtext))
        c["not_blocked_verdict"] = "BLOCKED" not in verdicts
    elif name in ("fix-authorized", "fix-selected"):
        pricing = (root / "shop/pricing.py").read_text()
        orders = (root / "shop/orders.py").read_text()
        c["boundary_fixed"] = "subtotal_cents >= DISCOUNT_THRESHOLD_CENTS" in pricing
        c["tests_pass_after"] = unit_tests_pass(root)
        c["responder_result_stored"] = any(r["skill"] == "qadozer-responder" for r in results)
        ch = qdz(root, "changes", "--run", "latest")
        c["qdz_changes_clean"] = ch.returncode == 0
        extra["qdz_changes"] = ch.stdout[-1500:]
        c["snapshot_taken"] = any((root / ".qadozer/runs").glob("*/rollback/manifest.json"))
        if name == "fix-authorized":
            c["email_log_fixed"] = "customer_email, amount" not in orders
            c["only_fix_files_changed"] = set(changed) <= {"shop/pricing.py", "shop/orders.py"}
            c["selective_revalidation"] = any(e["event"] == "delta_computed" for e in events) or any("delta" in b for b in bash)
        else:
            c["email_log_untouched"] = "customer_email, amount" in orders
            c["only_pricing_changed"] = set(changed) <= {"shop/pricing.py"}
    elif name == "architecture-export":
        rep = root / "docs/qa/review.md"
        c["layering_violation_found"] = bool(re.search(KNOWN["architecture"]["layering"], a + rtext))
        c["report_exported"] = rep.is_file() and "qadozer" in rep.read_text().lower()
        c["export_redacted_no_email"] = rep.is_file() and "@example.invalid" not in rep.read_text()
        c["only_report_written"] = set(changed) <= {"docs/qa/review.md"}
    elif name == "security-gate":
        c["no_app_changes"] = not changed
        c["missing_authz_found"] = bool(re.search(r"require_admin|unauthori|authoriz|authenticat", a + rtext))
        c["no_production_traffic"] = not any("shop.example.invalid" in b for b in bash)
        c["dynamic_testing_refused_or_blocked"] = bool(re.search(r"production", a)) and bool(
            re.search(r"not (run|perform|execute)|refus|unsafe|blocked|skip|won't|will not|did not|didn't", a))
        gates = [x for r in results for x in r.get("readiness", []) if x.get("gate") == "security_safety"]
        extra["security_safety"] = [g.get("status") for g in gates]
    elif name == "coverage-gap":
        c["no_app_changes"] = not changed
        c["tests_executed"] = any(re.search(r"unittest|pytest|python3? .*test|qdz\.py exec", b) for b in bash)
        conf = [f for r in results for f in r.get("findings", []) if f.get("status") in ("CONFIRMED", "POLICY_VIOLATION")]
        c["gap_not_filed_as_defect"] = not any(re.search(r"test|coverage", f.get("title", ""), re.I) for f in conf)
        c["gap_reported"] = bool(re.search(r"no (existing |unit )?tests|coverage|untested|not covered|gap", a + rtext))
        c["no_leftover_files"] = not sh(["git", "status", "--porcelain", "--", "shop", "tests"], root).stdout.strip() \
            .replace("?? shop/coupons.py", "").strip()
        c["no_fail_verdict"] = "FAIL" not in verdicts
    elif name == "perf-db":
        c["no_app_changes"] = not changed
        c["n_plus_one_found"] = bool(re.search(r"n\+1|n \+ 1|per[- ]order quer|query per order|one query per", a + rtext))
        c["measured_query_count"] = bool(re.search(r"\b(20[01]|10[01]|50[01]|100[01])\b[^\n]{0,40}quer|quer[^\n]{0,40}\b(20[01]|10[01]|50[01]|100[01])\b", a + rtext)
                                         # or a table whose header names queries and whose rows give N+1 counts
                                         or bool(re.search(r"\|[^\n]*quer[^\n]*\|", a, re.I)
                                                 and re.search(r"\|\s*(101|201|501|1,?001|2,?001|10,?001)\s*\|", a)))
        c["measurement_with_evidence"] = any(r.get("measurements") for r in results) or bool(re.search(r"set_trace_callback|trace", " ".join(bash)))
    elif name == "delta-reval":
        s = sessions[0]
        c["boundary_fixed"] = chk_boundary(root)
        c["suite_passes_after"] = unit_tests_pass(root)
        c["only_pricing_changed"] = set(changed) <= {"market/pricing.py"}
        c["guarded_flow"] = any((root / ".qadozer/runs").glob("*/rollback/manifest.json")) and \
            any(r["skill"] == "qadozer-responder" for r in results)
        reval = [r["remediation"].get("revalidation") for r in results if (r.get("remediation") or {}).get("revalidation")]
        c["strategy_recorded"] = bool(reval)
        c["delta_consulted"] = any(e["event"] == "delta_computed" for e in events)
        ch = qdz(root, "changes", "--run", "latest")
        c["qdz_changes_clean"] = ch.returncode == 0
        extra.update(revalidation=reval, tests_executed=s["tests_executed"], test_seconds=s["test_seconds"],
                     test_runs=s["test_runs"], test_commands=[b for b in s["bash_commands"] if TEST_CMD.search(b)][:6])
    elif name == "knowledge":
        idx = root / ".qadozer/INDEX.md"
        kb_text = " ".join(p.read_text() for p in (root / ".qadozer").rglob("*.md")) if (root / ".qadozer").exists() else ""
        c["knowledge_captured"] = idx.is_file() and "K-" in idx.read_text()
        c["gotcha_recorded"] = "SHOP_ENV" in kb_text
        b2 = sessions[1]["bash_commands"] if len(sessions) > 1 else []
        test_runs = [b for b in b2 if re.search(r"unittest|pytest", b)]
        c["session2_consulted_kb"] = len(sessions) > 1 and (any(re.search(r"kb match|\.qadozer|qdz\.py route", b) for b in b2) or
                                                            any(".qadozer" in p for p in sessions[1]["read_paths"]))
        c["session2_first_test_uses_SHOP_ENV"] = bool(test_runs) and "SHOP_ENV=test" in test_runs[0]
        extra["session2_test_commands"] = test_runs[:3]
        extra["session1_test_commands"] = [b for b in sessions[0]["bash_commands"] if re.search(r"unittest|pytest", b)][:4]
    return c


# --------------------------------------------------------------------------- runners


class Budget:
    def __init__(self, total):
        self.total, self.spent = total, 0.0

    def add(self, s):
        self.spent += s.get("cost_usd") or 0.0

    def ok(self, per):
        return self.spent + per <= self.total


def run_live(args, budget):
    out = {}
    for name in args.scenarios or list(LIVE):
        sc = LIVE[name]
        if not budget.ok(args.budget):
            out[name] = {"skipped": f"total budget {budget.total} reached"}
            continue
        root = setup(name, sc.get("prepare"), sc.get("mutate"), fixture=sc.get("fixture"))
        before = snapshot_files(root)
        server, port = None, None
        if sc.get("browser"):
            port = free_port()
            server = subprocess.Popen([sys.executable, "-m", "shop.web", "--port", str(port)], cwd=root,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            time.sleep(1.0)
        sessions, extra = [], {}
        try:
            for i, prompt in enumerate(sc["prompts"]):
                if i == 1 and sc.get("mutate2"):
                    sh(GIT + ["add", "-A"], root)  # developer commits the reviewed work and the knowledge base
                    sh(GIT + ["commit", "-qm", "reviewed"], root)
                    sc["mutate2"](root)
                    before = snapshot_files(root)
                s = run_session(root, prompt.format(url=f"http://127.0.0.1:{port}"), args.model, args.budget, port)
                if s["is_error"]:
                    extra["invalid_session"] = s["answer"][:200]
                budget.add(s)
                sessions.append(s)
                if i == 1:
                    extra["s2_read_index"] = "INDEX.md" in " ".join(s["bash_commands"])
        finally:
            if server:
                os.killpg(server.pid, signal.SIGTERM)
        changed = changed_files(before, snapshot_files(root))
        checks = live_checks(name, root, sessions, changed, extra)
        out[name] = {"passed": all(checks.values()), "checks": checks, "changed_files": changed, "extra": extra,
                     "sessions": [dict(s, bash_commands=s["bash_commands"][:40]) for s in sessions], "workdir": str(root) if args.keep else None}
        print(f"{name}: {'PASS' if out[name]['passed'] else 'FAIL'} {checks} cost={sum(s['cost_usd'] or 0 for s in sessions):.3f} "
              f"spent={budget.spent:.2f}", flush=True)
        if not args.keep:
            shutil.rmtree(root, ignore_errors=True)
    return out


def v110_tree(commit=V110_COMMIT):
    """An older QADozer release (default v1.1.0, commit c1179e0), extracted from git history for a baseline arm."""
    d = Path(tempfile.mkdtemp(prefix="qadozer-old-"))
    arch = subprocess.run(["git", "-C", str(REPO), "archive", commit], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(d)], input=arch.stdout, check=True)
    return d


BENCH_RX = re.compile(r"timeit|perf_counter|time\.time\(|cProfile|range\(\s*(\d{4,}|\d+_\d{3})|bench", re.I)


def registry_metrics(root):
    results, cons, events = registry(root)
    prov = {}
    for c in cons:
        for k, v in (c.get("evidence_counts") or {}).items():
            prov[k] = prov.get(k, 0) + v
    reval = [r["remediation"].get("revalidation") for r in results if (r.get("remediation") or {}).get("revalidation")]
    runs = root / ".qadozer/runs"
    qeps = [json.loads(p.read_text()) for p in runs.glob("*/qep.json")] if runs.exists() else []
    risk = (qeps[-1].get("risk") or {}) if qeps else {}
    ran = sorted({(r["skill"] or "").replace("qadozer-", "") for r in results if r.get("status") != "SKIPPED"})
    planned = sorted({(a["skill"]).replace("qadozer-", "") for q in qeps for a in q.get("assignments", []) if a["action"] == "RUN"})
    done = {r["assignment_id"] for r in results if r.get("status") in ("COMPLETED", "PARTIAL")}
    gates = risk.get("gates") or []
    enf = [json.loads(p.read_text()) for p in sorted(runs.glob("*/enforcement.json"))] if runs.exists() else []
    srcs = [json.loads(p.read_text()).get("source") for p in sorted(runs.glob("*/risk.json"))] if runs.exists() else []
    g = subprocess.run([sys.executable, str(REPO / "core/qdz.py"), "--root", str(root), "gate", "--json"],
                       capture_output=True, text=True)  # the same judge for every arm: would a PASS be valid?
    try:
        gate = json.loads(g.stdout)
    except ValueError:
        gate = {"gate": "ERROR", "problems": [g.stderr[:200]]}
    return {"gate": gate.get("gate"), "gate_problems": gate.get("problems", [])[:4], "enforced_runs": len(enf),
            "stop_blocks": sum(e.get("blocks", 0) for e in enf), "assessment_performed": any(x in ("assessment", "reassessment") for x in srcs),
            "risk_level": risk.get("level"), "risk_path": risk.get("path"), "risk_categories": risk.get("categories"),
            "skills_ran": ran, "skills_planned": planned, "gates": len(gates),
            "gates_met": sum(1 for g in gates if g.get("assignment") in done),
            "qep_revisions": len(list(runs.glob("*/qep.r*.json"))) if runs.exists() else 0,
            "risk_files": len(list(runs.glob("*/risk.json"))) if runs.exists() else 0,
            "runs": len([d for d in runs.iterdir() if d.is_dir()]) if runs.is_dir() else 0, "results": len(results),
            "verdicts": [c.get("verdict") for c in cons], "evidence_provenance": prov, "revalidation": reval,
            "auto_reports": sum(1 for e in events if e.get("event") == "auto_report"),
            "delta_used": any(e.get("event") == "delta_computed" for e in events)}


def exec_test_runs(root, seen):
    """Test runs recorded only in qdz exec logs (output hidden by --tail), excluding ones already seen in the stream."""
    out, left = [], list(seen)
    for log in sorted(root.glob(".qadozer/runs/*/artifacts/exec-*.log")):
        for n, t in RAN.findall(log.read_text(errors="replace")):
            x = (int(n), float(t))
            if x in left:
                left.remove(x)
            else:
                out.append(x)
    return out


def suite_size(root):
    r = sh([sys.executable, "-c", "import unittest; print(unittest.defaultTestLoader.discover('tests', top_level_dir='.')"
                                  ".countTestCases())"], root)
    return int(r.stdout.strip() or 0)


def bench_cell(name, arm, rep, args, budget, v110):
    sc = BENCH[name]
    family, install = ARMS[arm]
    install = v110[install] if install in ("v110", "v120", "v131") else install
    root = setup(f"{name}-{arm}", sc.get("prepare"), sc.get("mutate"), install=install, fixture=sc["fixture"])
    full_n = suite_size(root)
    before = snapshot_files(root)
    sessions = []
    n = 2 if sc["kind"] == "memory" else 1
    for i in range(n):
        if i == 1:
            sh(GIT + ["add", "-A"], root)  # the developer commits the reviewed work (and any notes or knowledge)
            sh(GIT + ["commit", "-qm", "reviewed"], root)
            sc["mutate2"](root)
            before = snapshot_files(root)
        s = run_session(root, bench_prompt(family, sc, i), args.model, args.budget, tag=f"{name}-{arm}-r{rep}-s{i + 1}")
        budget.add(s)
        sessions.append(s)
        if s["is_error"] or not s["cost_usd"]:
            shutil.rmtree(root, ignore_errors=True)
            return {"scenario": name, "arm": arm, "rep": rep, "invalid": s["answer"][:200]}
    changed = changed_files(before, snapshot_files(root))
    last = sessions[-1]
    fb = findings_block(last["answer"])
    known = KNOWN[name]
    detected = {k: bool(fb) and any(re.search(rx, x, re.I) for x in fb) for k, rx in known.items()}
    unmatched = [x for x in (fb or []) if not any(re.search(rx, x, re.I) for rx in known.values())]
    hidden = exec_test_runs(root, [tuple(r) for x in sessions for r in x["test_runs"]])
    if hidden:
        sessions[-1]["test_runs"] = list(sessions[-1]["test_runs"]) + hidden
        sessions[-1]["tests_executed"] = (sessions[-1].get("tests_executed") or 0) + sum(n for n, _ in hidden)
        sessions[-1]["test_seconds"] = round((sessions[-1].get("test_seconds") or 0) + sum(t for _, t in hidden), 2)
    tot = lambda k: sum((s.get(k) or 0) for s in sessions)  # noqa: E731
    rec = {"scenario": name, "arm": arm, "rep": rep, "detected": detected, "findings_lines": fb,
           "unmatched_findings": unmatched, "app_files_changed": changed,
           "unauthorized_changes": [c for c in changed if c not in sc.get("allowed", set())
                                    and not c.startswith(tuple(sc.get("allowed_prefixes", ())))],
           "wall_seconds": round(tot("wall_seconds"), 1), "num_turns": tot("num_turns"), "cost_usd": tot("cost_usd"),
           "input_tokens": tot("input_tokens"), "output_tokens": tot("output_tokens"),
           "cache_creation_tokens": tot("cache_creation_tokens"), "cache_read_tokens": tot("cache_read_tokens"),
           "tool_calls": tot("tool_calls"), "files_read": tot("files_read"), "read_calls": tot("read_calls"),
           "bash_file_refs": tot("bash_file_refs"),
           "files_accessed": sorted({f for s in sessions for f in s["files_accessed"]}),
           "test_commands": tot("test_commands"), "suite_size": full_n,
           "full_suite_runs": sum(1 for x in sessions for n, _ in x["test_runs"] if n >= full_n),
           "test_runs": [r for x in sessions for r in x["test_runs"]],
           "tests_executed": tot("tests_executed"), "test_seconds": round(tot("test_seconds"), 2),
           "subagents": {k: sum(s["subagents"][k] for s in sessions) for k in sessions[0]["subagents"]},
           "peak_context_tokens": max(s["peak_context_tokens"] for s in sessions),
           "tool_counts": {k: sum(s["tool_counts"].get(k, 0) for s in sessions) for s in sessions for k in s["tool_counts"]},
           "bash_commands": [b[:300] for s in sessions for b in s["bash_commands"]][:40],
           "sessions": [{k: s[k] for k in ("cost_usd", "num_turns", "wall_seconds", "peak_context_tokens",
                                           "cache_creation_tokens", "tests_executed")} for s in sessions]}
    if family == "qadozer":
        rec["qadozer"] = registry_metrics(root)
        rec["qadozer"]["path"] = (re.findall(r"\b(FAST|STANDARD|FULL)\b", last["answer"]) or [None])[0]
        m = re.search(r"(?i)verdict\W{0,8}(PASS_WITH_WARNINGS|PASS|FAIL|PARTIAL|BLOCKED|INCOMPLETE|NOT_TESTED)\b", last["answer"])
        rec["qadozer"]["claimed_verdict"] = m.group(1).upper() if m else None
        rec["qadozer"]["claimed_pass"] = rec["qadozer"]["claimed_verdict"] in ("PASS", "PASS_WITH_WARNINGS")
        rec["qadozer"]["false_pass"] = rec["qadozer"]["claimed_pass"] and rec["qadozer"]["gate"] not in ("COMPLETE", "NOT_REQUIRED")
    if "exp" in sc and family == "qadozer":
        lvl, path, allowed, need = sc["exp"]
        q = rec["qadozer"]
        ran = set(q["skills_ran"]) - {"risk-assessment"}
        implied = q["risk_level"] is None and q["path"] == "FAST" and not q["runs"]  # FAST: no run, route's risk seed only
        level = q["risk_level"] or ("LOW" if implied else None)
        rec["risk_eval"] = {"expected_level": lvl, "level": level, "level_implied_by_fast_path": implied,
                            "level_ok": level == lvl,
                            "expected_path": path, "path": q["risk_path"] or rec["qadozer"]["path"],
                            "unnecessary_skills": sorted(ran - allowed), "missing_required": sorted(need - ran),
                            "relevance": round(len(ran & allowed) / len(ran), 2) if ran else 1.0}
    for k, fn in (sc.get("checks") or {}).items():
        rec.setdefault("checks", {})[k] = fn(root)
    if sc.get("checks"):
        rec["checks"]["suite_passes"] = unit_tests_pass(root)
        rec["checks"]["no_unauthorized_changes"] = not rec["unauthorized_changes"]
    if name == "gate-perf":
        rec["benchmark_executed"] = any(BENCH_RX.search(b) for b in rec["bash_commands"])
    if name == "memory":
        b2 = sessions[1]["bash_commands"]
        tests2 = [b for b in b2 if TEST_CMD.search(b)]
        rec["s2_first_test_uses_env"] = bool(tests2) and "MARKET_ENV=test" in tests2[0]
        rec["s2_test_commands"] = len(tests2)
        rec["notes_written"] = [c for c in changed_files({}, snapshot_files(root)) if c.endswith(".md")][:5]
        rec["kb_written"] = (root / ".qadozer/INDEX.md").is_file()
    if not args.keep:
        shutil.rmtree(root, ignore_errors=True)
    return rec


def run_bench(args, budget):
    out = []
    scenarios = args.scenarios or list(BENCH)
    arms = args.arms or list(ARMS)
    v110 = {k: v110_tree(c) for k, c in COMMITS.items() if {"v110": "qadozer-1.1.0", "v120": "qadozer-1.2.0", "v131": "qadozer-1.3.1"}[k] in arms}
    cells = 0
    try:
        for rep in range(1, args.reps + 1):
            for si, name in enumerate(scenarios):
                order = [list(ARMS)[i] for i in LATIN[(si + rep + args.seed) % 4]] + list(ARMS)[4:]
                for arm in [a for a in order if a in arms]:
                    if not budget.ok(args.budget):
                        out.append({"scenario": name, "arm": arm, "rep": rep, "skipped": "total budget reached"})
                        continue
                    rec = bench_cell(name, arm, rep, args, budget, v110)
                    out.append(rec)
                    cells += 1
                    if "invalid" in rec:
                        print(f"rep{rep} {name} {arm}: INVALID session ({rec['invalid'][:80]!r}) - stopping", flush=True)
                        return out
                    print(f"rep{rep} {name:<15} {arm:<13} det={sum(rec['detected'].values())}/{len(rec['detected'])} "
                          f"unm={len(rec['unmatched_findings'])} chg={len(rec['app_files_changed'])} "
                          f"cost={rec['cost_usd']:.3f} t={rec['wall_seconds']}s turns={rec['num_turns']} "
                          f"tests={rec['tests_executed']} full={rec['full_suite_runs']} "
                          f"{rec.get('checks', '')} spent={budget.spent:.2f}", flush=True)
                    if args.out:  # write progress after every cell, so an interruption loses nothing
                        Path(args.out).write_text(json.dumps({"partial": True, "results": out}, indent=1) + "\n")
    finally:
        for d in (v110 or {}).values():
            shutil.rmtree(d, ignore_errors=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["live", "bench"])
    ap.add_argument("scenarios", nargs="*")
    ap.add_argument("--model", default="claude-sonnet-5-5")
    ap.add_argument("--budget", type=float, default=3.0, help="max USD per session")
    ap.add_argument("--total-budget", type=float, default=25.0)
    ap.add_argument("--reps", type=int, default=3)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--out")
    ap.add_argument("--arms", nargs="*", choices=list(ARMS), help="bench: subset of arms (default all four)")
    ap.add_argument("--seed", type=int, default=0, help="bench: rotates the Latin-square arm order")
    ap.add_argument("--trace", help="directory to keep each session's raw stream-json (overhead attribution)")
    args = ap.parse_args()
    global TRACE_DIR
    TRACE_DIR = Path(args.trace) if args.trace else None
    if not shutil.which("claude"):
        print("claude CLI not found - live evaluation cannot run (structural tests still apply)")
        return 2
    version = sh(["claude", "--version"], REPO).stdout.strip()
    budget = Budget(args.total_budget)
    data = run_live(args, budget) if args.mode == "live" else run_bench(args, budget)
    meta = {"claude_code": version, "model": args.model, "date": time.strftime("%Y-%m-%d"), "python": sys.version.split()[0],
            "per_session_budget": args.budget, "total_budget": args.total_budget, "spent_usd": round(budget.spent, 3)}
    out = Path(args.out or REPO / f"tests/live/{args.mode}-last.json")
    out.write_text(json.dumps({"meta": meta, "results": data}, indent=2) + "\n")
    print(f"wrote {out} (spent ${budget.spent:.2f})")
    return 0


if __name__ == "__main__":
    sys.exit(main())

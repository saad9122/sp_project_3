"""Simulated shop: sample orders, finished actions and the thread list, in Neon.

No real money or email is involved.
"""

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any

from app.db import get_pool

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS desk_orders (
      order_id TEXT PRIMARY KEY, customer TEXT, email TEXT, item TEXT, total DOUBLE PRECISION,
      refunded DOUBLE PRECISION DEFAULT 0, status TEXT, ordered_on TEXT, delivered_on TEXT)""",
    """CREATE TABLE IF NOT EXISTS desk_actions (
      action_id TEXT PRIMARY KEY, tool TEXT, args TEXT, result TEXT, done_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS desk_threads (
      thread_id TEXT PRIMARY KEY, title TEXT, created_at TEXT)""",
]

# order_id, customer, email, item, total, status, ordered days ago, delivered days ago
SAMPLE = [
    ("ORD-1001", "Ayesha Khan", "ayesha@example.com", "Wireless headphones", 89.99, "delivered", 14, 9),
    ("ORD-1002", "Bilal Ahmed", "bilal@example.com", "Mechanical keyboard", 129.00, "processing", 1, None),
    ("ORD-1003", "Sara Malik", "sara@example.com", "Running shoes", 74.50, "delivered", 75, 70),
    ("ORD-1004", "Ayesha Khan", "ayesha@example.com", "USB-C charger", 24.99, "shipped", 4, None),
    ("ORD-1005", "Omar Raza", "omar@example.com", "Desk lamp", 45.00, "delivered", 20, 16),
]


class ActionError(Exception):
    """The shop's rules do not allow this action."""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")


def _add_samples(conn) -> None:
    today = date.today()
    rows = [
        (
            oid, name, email, item, total, status,
            str(today - timedelta(days=ordered)),
            str(today - timedelta(days=delivered)) if delivered is not None else None,
        )
        for oid, name, email, item, total, status, ordered, delivered in SAMPLE
    ]
    sql = "INSERT INTO desk_orders VALUES (%s,%s,%s,%s,%s,0,%s,%s,%s) ON CONFLICT DO NOTHING"
    conn.cursor().executemany(sql, rows)


def init_store() -> None:
    with get_pool().connection() as conn, conn.transaction():
        for statement in SCHEMA:
            conn.execute(statement)
        _add_samples(conn)


def reset_orders() -> None:
    """Restore the sample orders, with fresh dates. Threads and finished actions stay."""
    with get_pool().connection() as conn, conn.transaction():
        conn.execute("DELETE FROM desk_orders")
        _add_samples(conn)


def get_order(order_id: str) -> dict[str, Any] | None:
    with get_pool().connection() as conn:
        return conn.execute("SELECT * FROM desk_orders WHERE order_id = %s", (order_id.upper(),)).fetchone()


def find_orders(customer: str = "") -> list[dict[str, Any]]:
    like = f"%{customer.strip().lower()}%"
    sql = "SELECT * FROM desk_orders WHERE LOWER(customer) LIKE %s OR LOWER(email) LIKE %s ORDER BY order_id"
    with get_pool().connection() as conn:
        return conn.execute(sql, (like, like)).fetchall()


def check_action(tool: str, args: dict[str, Any], order: dict[str, Any] | None) -> None:
    """Raise ActionError when the shop's hard rules forbid the action."""
    if order is None:
        raise ActionError(f"Order {args['order_id']} does not exist.")
    if tool == "issue_refund":
        if order["status"] != "delivered":
            raise ActionError(f"Only delivered orders can be refunded; this one is {order['status']}.")
        left = round(order["total"] - order["refunded"], 2)
        if args["amount"] > left:
            raise ActionError(f"${args['amount']:.2f} is more than the ${left:.2f} left to refund.")
    if tool == "cancel_order" and order["status"] != "processing":
        raise ActionError(f"Only processing orders can be cancelled; this one is {order['status']}.")


def run_action(action_id: str, tool: str, args: dict[str, Any]) -> tuple[str, bool]:
    """Run an approved action exactly once. Returns (result, was_repeat).

    The action and its ID are saved in one transaction, so running the same
    action_id again returns the first result and changes nothing.
    """
    oid = args["order_id"]
    with get_pool().connection() as conn, conn.transaction():
        # lock the order first, so two runs of the same action can't both pass the check below
        order = conn.execute("SELECT * FROM desk_orders WHERE order_id = %s FOR UPDATE", (oid,)).fetchone()
        done = conn.execute("SELECT result FROM desk_actions WHERE action_id = %s", (action_id,)).fetchone()
        if done:
            return done["result"], True
        check_action(tool, args, order)
        if tool == "issue_refund":
            refunded = round(order["refunded"] + args["amount"], 2)
            conn.execute("UPDATE desk_orders SET refunded = %s WHERE order_id = %s", (refunded, oid))
            result = f"Refunded ${args['amount']:.2f} on {oid}."
        elif tool == "cancel_order":
            conn.execute("UPDATE desk_orders SET status = 'cancelled', refunded = total WHERE order_id = %s", (oid,))
            result = f"Cancelled {oid} and released the payment of ${order['total']:.2f}."
        elif tool == "send_email":
            result = f"Email '{args['subject']}' sent to {order['email']} (simulated)."
        else:
            raise ActionError(f"Unknown tool {tool}.")
        conn.execute(
            "INSERT INTO desk_actions (action_id, tool, args, result, done_at) VALUES (%s,%s,%s,%s,%s)",
            (action_id, tool, json.dumps(args), result, _now()),
        )
        return result, False


# --- thread list shown in the sidebar -------------------------------------------


def add_thread(thread_id: str, title: str) -> None:
    sql = "INSERT INTO desk_threads (thread_id, title, created_at) VALUES (%s,%s,%s)"
    with get_pool().connection() as conn:
        conn.execute(sql, (thread_id, title, _now()))


def list_threads() -> list[dict[str, Any]]:
    with get_pool().connection() as conn:
        return conn.execute("SELECT * FROM desk_threads ORDER BY created_at DESC").fetchall()

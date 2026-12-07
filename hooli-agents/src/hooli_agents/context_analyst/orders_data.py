"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

import os
import random
import tempfile
from pathlib import Path

import duckdb

DEFAULT_DB = Path(tempfile.gettempdir()) / "hooli_context_analyst" / "orders.duckdb"


def db_path() -> str:
    return os.environ.get("WAREHOUSE_DB") or str(DEFAULT_DB)


def build_orders_db(path: str | None = None) -> int:
    """Write the synthetic orders table deterministically and return the row count."""
    target = Path(path or db_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)
    rows = [(i, f"C{rng.randint(1, 40):03d}", round(rng.uniform(8, 480), 2)) for i in range(1, 201)]
    rows += [(201, "C017", 9800.0), (202, "C031", 15250.5), (203, "C004", -42.0)]
    conn = duckdb.connect(str(target))
    try:
        conn.execute("create or replace table main.orders (order_id integer, customer_id varchar, total double)")
        conn.executemany("insert into main.orders values (?, ?, ?)", rows)
    finally:
        conn.close()
    return len(rows)


def ensure_orders_db() -> str:
    """The tool servers run in their own process and pod, so each builds the same data if it is missing."""
    path = db_path()
    if not Path(path).exists():
        build_orders_db(path)
    return path

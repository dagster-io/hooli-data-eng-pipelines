"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

import os

import duckdb
import sqlglot
from mcp.server.mcpserver import MCPServer
from sqlglot import exp

from hooli_agents.context_analyst.orders_data import ensure_orders_db

ALLOWED = {t.strip().lower() for t in os.environ.get("WAREHOUSE_ALLOWED_TABLES", "").split(",") if t.strip()}
MAX_ROWS = int(os.environ.get("WAREHOUSE_MAX_ROWS", "200"))

mcp = MCPServer("warehouse_tools")


def _connect():
    return duckdb.connect(ensure_orders_db(), read_only=True, config={"enable_external_access": False})


def _qualified(table: exp.Table) -> str:
    schema = table.args.get("db")
    name = table.name
    return f"{schema.name if schema else 'main'}.{name}".lower()


def _check(sql: str) -> str | None:
    """The reason the query is refused, or None when it is allowed."""
    try:
        statements = sqlglot.parse(sql, dialect="duckdb")
    except sqlglot.errors.ParseError as error:
        return f"Could not parse the query: {str(error)[:200]}"
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return "Send exactly one statement."
    statement = statements[0]
    if not isinstance(statement, (exp.Select, exp.Union, exp.With)) and not statement.find(exp.Select):
        return "Only SELECT queries are allowed."
    if isinstance(statement, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Command)):
        return "Only SELECT queries are allowed."
    ctes = {cte.alias.lower() for cte in statement.find_all(exp.CTE)}
    for table in statement.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            return "Table functions are not allowed."
        if table.name.lower() in ctes and not table.args.get("db"):
            continue
        name = _qualified(table)
        if name not in ALLOWED:
            return f"Table {name} is not on the allowlist. Allowed: {', '.join(sorted(ALLOWED))}."
    return None


@mcp.tool()
def list_tables() -> dict:
    """The tables you may query, with their columns."""
    out = {}
    with _connect() as conn:
        for table in sorted(ALLOWED):
            schema, name = table.split(".", 1)
            cols = conn.execute(
                "select column_name, data_type from information_schema.columns where table_schema = ? and table_name = ? order by ordinal_position",
                [schema, name],
            ).fetchall()
            out[table] = [{"column": c, "type": t} for c, t in cols]
    return out


@mcp.tool()
def describe_table(table: str) -> dict:
    """Columns, row count and a few sample rows for an allowed table (like main.orders)."""
    name = table.strip().lower()
    if "." not in name:
        name = f"main.{name}"
    if name not in ALLOWED:
        return {"error": f"Table {name} is not on the allowlist. Allowed: {', '.join(sorted(ALLOWED))}."}
    with _connect() as conn:
        count = conn.execute(f"select count(*) from {name}").fetchone()[0]
        cur = conn.execute(f"select * from {name} limit 5")
        cols = [d[0] for d in cur.description]
        return {"table": name, "rows": count, "columns": cols, "sample": [dict(zip(cols, r)) for r in cur.fetchall()]}


@mcp.tool()
def run_query(sql: str) -> dict:
    """Run one read-only SELECT over the allowed tables. Returns up to a few hundred rows."""
    reason = _check(sql)
    if reason:
        return {"error": reason}
    with _connect() as conn:
        try:
            cur = conn.execute(sql)
            rows = cur.fetchmany(MAX_ROWS + 1)
        except duckdb.Error as error:
            return {"error": str(error)[:300]}
        cols = [d[0] for d in cur.description]
    return {"columns": cols, "rows": [list(r) for r in rows[:MAX_ROWS]], "truncated": len(rows) > MAX_ROWS}


if __name__ == "__main__":
    mcp.run()

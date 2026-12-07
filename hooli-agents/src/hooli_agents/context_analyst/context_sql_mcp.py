"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import requests
import sqlglot
import yaml
from mcp.server.mcpserver import MCPServer
from sqlglot import exp

from hooli_agents.context_analyst.orders_data import ensure_orders_db

REPO = os.environ.get("CONTEXT_REPO", "eric-thomas-dagster/context-repo-demo")
REF = os.environ.get("CONTEXT_REF", "main")
PATH = os.environ.get("CONTEXT_PATH", "context").strip("/")
LOCAL = os.environ.get("CONTEXT_LOCAL_DIR", "")
TTL = int(os.environ.get("CONTEXT_TTL_SECONDS", "15"))
MAX_ROWS = int(os.environ.get("WAREHOUSE_MAX_ROWS", "200"))
OPS = {"=", "!=", "<", "<=", ">", ">=", "in"}

mcp = MCPServer("context_sql_tools")


@dataclass
class Context:
    sha: str = ""
    tables: dict[str, dict] = field(default_factory=dict)
    metrics: dict[str, dict] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)
    checked_at: float = 0.0


_cache = Context()


def _qualify(name: str) -> str:
    name = name.strip().lower()
    return name if "." in name else f"main.{name}"


def _parse(files: dict[str, str]) -> Context:
    ctx = Context()
    for path, text in sorted(files.items()):
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as error:
            ctx.problems.append(f"{path}: not valid YAML ({str(error)[:80]})")
            continue
        if not isinstance(data, dict):
            ctx.problems.append(f"{path}: expected a mapping")
            continue
        if "/tables/" in f"/{path}":
            if not data.get("table"):
                ctx.problems.append(f"{path}: a table file needs a `table`")
                continue
            data["_source"] = path
            ctx.tables[_qualify(str(data["table"]))] = data
        elif "/metrics/" in f"/{path}":
            if not data.get("name"):
                ctx.problems.append(f"{path}: a metric file needs a `name`")
                continue
            data["_source"] = path
            ctx.metrics[str(data["name"]).strip().lower()] = data
    return ctx


def _from_local() -> Context:
    root = Path(LOCAL)
    files = {
        str(p.relative_to(root.parent)): p.read_text()
        for sub in ("tables", "metrics")
        for p in sorted((root / sub).glob("*.y*ml"))
    }
    ctx = _parse(files)
    ctx.sha = "local"
    return ctx


def _headers() -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("CONTEXT_GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _from_github(sha: str) -> Context:
    base = f"https://api.github.com/repos/{REPO}"
    tree = requests.get(f"{base}/git/trees/{sha}?recursive=1", headers=_headers(), timeout=20)
    tree.raise_for_status()
    wanted = [
        e["path"]
        for e in tree.json().get("tree", [])
        if e["type"] == "blob"
        and e["path"].startswith(f"{PATH}/")
        and e["path"].rsplit(".", 1)[-1] in ("yaml", "yml")
        and ("/tables/" in e["path"] or "/metrics/" in e["path"])
    ]
    raw = {**_headers(), "Accept": "application/vnd.github.raw+json"}
    files = {}
    for path in wanted:
        response = requests.get(f"{base}/contents/{path}?ref={sha}", headers=raw, timeout=20)
        response.raise_for_status()
        files[path] = response.text
    ctx = _parse(files)
    ctx.sha = sha
    return ctx


def get_context(force: bool = False) -> Context:
    """The current context, re-read when the branch head has moved."""
    global _cache
    now = time.time()
    if not force and _cache.sha and now - _cache.checked_at < TTL:
        return _cache
    if LOCAL:
        _cache = _from_local()
    else:
        head = requests.get(f"https://api.github.com/repos/{REPO}/commits/{REF}", headers=_headers(), timeout=20)
        head.raise_for_status()
        sha = head.json()["sha"]
        _cache = _cache if sha == _cache.sha else _from_github(sha)
    _cache.checked_at = now
    return _cache


def _connect():
    return duckdb.connect(ensure_orders_db(), read_only=True, config={"enable_external_access": False})


def _hidden(table: dict) -> set[str]:
    return {str(c).lower() for c in table.get("hidden_columns") or []}


def _masked(table: dict) -> set[str]:
    return {str(c).lower() for c in table.get("masked_columns") or []}


def prepare(sql: str, ctx: Context) -> tuple[str | None, list[str], str | None]:
    """Check a query against the context. Returns (sql to run, rules applied, reason it is refused)."""
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="duckdb") if s is not None]
    except sqlglot.errors.ParseError as error:
        return None, [], f"Could not parse the query: {str(error)[:200]}"
    if len(statements) != 1:
        return None, [], "Send exactly one statement."
    statement = statements[0]
    if isinstance(statement, (exp.Insert, exp.Update, exp.Delete, exp.Create, exp.Drop, exp.Alter, exp.Command)):
        return None, [], "Only SELECT queries are allowed."
    if not isinstance(statement, (exp.Select, exp.Union, exp.With)) and not statement.find(exp.Select):
        return None, [], "Only SELECT queries are allowed."

    ctes = {cte.alias.lower() for cte in statement.find_all(exp.CTE)}
    described = ", ".join(sorted(ctx.tables)) or "none"
    used: dict[str, dict] = {}
    for table in statement.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            return None, [], "Table functions are not allowed."
        if table.name.lower() in ctes and not table.args.get("db"):
            continue
        schema = table.args.get("db")
        name = f"{schema.name if schema else 'main'}.{table.name}".lower()
        if name not in ctx.tables:
            return None, [], f"Table {name} is not described in the context, so it cannot be queried. Described tables: {described}."
        used[name] = ctx.tables[name]

    hidden = set().union(*[_hidden(t) for t in used.values()]) if used else set()
    masked = set().union(*[_masked(t) for t in used.values()]) if used else set()
    applied: list[str] = []
    selects_star = any(not isinstance(star.parent, exp.Count) for star in statement.find_all(exp.Star))
    if (hidden or masked) and selects_star:
        return None, [], "Select explicit columns: this table has hidden or masked columns."
    for column in statement.find_all(exp.Column):
        if column.name.lower() in hidden:
            return None, [], f"Column {column.name} is hidden by the context and cannot be used."

    for name, table_ctx in used.items():
        required = table_ctx.get("required_filter")
        if not required:
            continue
        for table in list(statement.find_all(exp.Table)):
            schema = table.args.get("db")
            if f"{schema.name if schema else 'main'}.{table.name}".lower() != name:
                continue
            subquery = sqlglot.parse_one(f"(select * from {name} where {required})", dialect="duckdb")
            alias = table.alias or table.name
            table.replace(exp.Subquery(this=subquery.this, alias=exp.TableAlias(this=exp.to_identifier(alias))))
        applied.append(f"required filter on {name}: {required}")
    if hidden:
        applied.append("hidden columns refused: " + ", ".join(sorted(hidden)))
    if masked:
        applied.append("masked columns: " + ", ".join(sorted(masked)))
    return statement.sql(dialect="duckdb"), applied, None


def _execute(sql: str, ctx: Context, params: list | None = None, source: str | None = None) -> dict:
    prepared, applied, reason = prepare(sql, ctx)
    if reason:
        return {"error": reason, "context_sha": ctx.sha[:7]}
    masked = set()
    for line in applied:
        if line.startswith("masked columns: "):
            masked = {c.strip() for c in line.split(": ", 1)[1].split(",")}
    with _connect() as conn:
        try:
            cur = conn.execute(prepared, params or [])
            rows = cur.fetchmany(MAX_ROWS + 1)
        except duckdb.Error as error:
            return {"error": str(error)[:300], "context_sha": ctx.sha[:7]}
        columns = [d[0] for d in cur.description]
    out = [["***" if columns[i].lower() in masked else v for i, v in enumerate(row)] for row in rows[:MAX_ROWS]]
    result = {
        "columns": columns,
        "rows": out,
        "truncated": len(rows) > MAX_ROWS,
        "sql": sql.strip() if source is None else prepared,
        "context_applied": applied,
        "context_sha": ctx.sha[:7],
    }
    if source:
        result["definition_from"] = source
    return result


@mcp.tool()
def context_status() -> dict:
    """Which repo, branch and commit the definitions come from, what they describe, and any problems found."""
    ctx = get_context()
    return {
        "repo": REPO or LOCAL,
        "ref": REF,
        "commit": ctx.sha[:7],
        "tables": sorted(ctx.tables),
        "metrics": sorted(ctx.metrics),
        "problems": ctx.problems,
    }


@mcp.tool()
def list_metrics() -> list[dict]:
    """The metrics defined in the context. Prefer run_metric for these: it always uses the definition in the repo."""
    ctx = get_context()
    return [
        {
            "name": m["name"],
            "description": m.get("description", ""),
            "kind": m.get("kind", "query"),
            "dimensions": m.get("dimensions", []),
            "owner": m.get("owner", ""),
        }
        for m in ctx.metrics.values()
    ]


@mcp.tool()
def list_tables() -> list[dict]:
    """The tables the context describes (the only ones that can be queried)."""
    ctx = get_context()
    return [{"table": name, "description": t.get("description", ""), "grain": t.get("grain", "")} for name, t in sorted(ctx.tables.items())]


@mcp.tool()
def describe_table(table: str) -> dict:
    """Columns with their descriptions from the context, known issues, and a few sample rows."""
    ctx = get_context()
    name = _qualify(table)
    t = ctx.tables.get(name)
    if not t:
        return {"error": f"Table {name} is not described in the context. Described tables: {', '.join(sorted(ctx.tables))}."}
    hidden, masked = _hidden(t), _masked(t)
    described = t.get("columns") or {}
    with _connect() as conn:
        schema, bare = name.split(".", 1)
        types = dict(
            conn.execute(
                "select column_name, data_type from information_schema.columns where table_schema = ? and table_name = ?",
                [schema, bare],
            ).fetchall()
        )
        visible = [c for c in types if c.lower() not in hidden]
        sample = _execute(f"select {', '.join(visible)} from {name} limit 5", ctx) if visible else {}
    return {
        "table": name,
        "description": t.get("description", ""),
        "grain": t.get("grain", ""),
        "columns": [
            {"column": c, "type": types.get(c, "?"), "description": described.get(c, ""), "masked": c.lower() in masked}
            for c in visible
        ],
        "known_issues": t.get("known_issues", []),
        "sample": sample.get("rows", []),
        "defined_in": t.get("_source"),
        "context_commit": ctx.sha[:7],
    }


@mcp.tool()
def run_metric(metric: str, group_by: list[str] | None = None, filters: list[dict] | None = None, limit: int = 50) -> dict:
    """Run a metric exactly as the context defines it. group_by must be one of the metric's dimensions.
    filters are {column, op, value} with op one of =, !=, <, <=, >, >=, in."""
    ctx = get_context()
    m = ctx.metrics.get(metric.strip().lower())
    if not m:
        return {"error": f"No metric named {metric}. Defined: {', '.join(sorted(ctx.metrics))}."}
    source = m.get("_source")
    if m.get("kind", "query") == "query":
        if not m.get("sql"):
            return {"error": f"Metric {metric} has no sql."}
        return _execute(str(m["sql"]), ctx, source=source)
    table = _qualify(str(m.get("table", "")))
    t = ctx.tables.get(table)
    if not t:
        return {"error": f"Metric {metric} reads {table}, which the context does not describe."}
    dims = {str(d).lower() for d in m.get("dimensions") or []}
    for col in group_by or []:
        if col.lower() not in dims:
            return {"error": f"Cannot group {metric} by {col}. Dimensions: {', '.join(sorted(dims)) or 'none'}."}
    known = {str(c).lower() for c in (t.get("columns") or {})}
    clauses, params = [], []
    for f in filters or []:
        column, op, value = str(f.get("column", "")).lower(), str(f.get("op", "=")).lower(), f.get("value")
        if column not in known or column in _hidden(t):
            return {"error": f"Cannot filter on {column}. Columns: {', '.join(sorted(known))}."}
        if op not in OPS:
            return {"error": f"Unsupported operator {op}. Use one of: {', '.join(sorted(OPS))}."}
        if op == "in":
            values = list(value or [])
            clauses.append(f"{column} in ({', '.join('?' for _ in values)})")
            params.extend(values)
        else:
            clauses.append(f"{column} {op} ?")
            params.append(value)
    where = " and ".join([f"({m['filter']})"] if m.get("filter") else [])
    where = " and ".join([w for w in [where, *clauses] if w])
    groups = ", ".join(group_by or [])
    select = f"{groups + ', ' if groups else ''}{m['expression']} as value"
    sql = f"select {select} from {table}" + (f" where {where}" if where else "") + (f" group by {groups} order by value desc" if groups else "") + f" limit {max(1, min(int(limit), MAX_ROWS))}"
    result = _execute(sql, ctx, params, source=source)
    if "error" not in result:
        result["metric"] = m["name"]
        result["definition"] = m.get("description", "")
    return result


@mcp.tool()
def run_query(sql: str) -> dict:
    """Run one read-only SELECT. Only tables described in the context can be used, and the context's rules are
    applied. Use run_metric for defined metrics."""
    return _execute(sql, get_context())


if __name__ == "__main__":
    mcp.run()

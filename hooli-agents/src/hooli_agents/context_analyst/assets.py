"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

import os

import dagster as dg
import requests

from hooli_agents.context_analyst import answer_gate, answer_receipts, orders_data

REPO = os.environ.get("CONTEXT_REPO", "eric-thomas-dagster/context-repo-demo")
REF = os.environ.get("CONTEXT_REF", "main")


@dg.asset(
    key="analyst_orders",
    group_name="context_analyst",
    kinds={"duckdb"},
    description="Synthetic customer orders the context analyst queries (read-only). Built deterministically; the tool server builds the same data if its pod has none.",
)
def analyst_orders() -> dg.MaterializeResult:
    return dg.MaterializeResult(metadata={"num_rows": orders_data.build_orders_db(), "table": "main.orders"})


@dg.sensor(
    name="context_analyst_repo_head_sensor",
    asset_selection=dg.AssetSelection.assets("context_analyst_corpus"),
    minimum_interval_seconds=60,
    default_status=dg.DefaultSensorStatus.STOPPED,
    description="Rebuilds the context corpus when the context repo's branch head moves (the events feed lags).",
)
def context_repo_head_sensor(context: dg.SensorEvaluationContext):
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.environ.get("CONTEXT_GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    response = requests.get(f"https://api.github.com/repos/{REPO}/commits/{REF}", headers=headers, timeout=20)
    response.raise_for_status()
    sha = response.json()["sha"]
    if sha == context.cursor:
        return dg.SkipReason(f"{REF} is still at {sha[:7]}")
    context.update_cursor(sha)
    return dg.RunRequest(run_key=sha, tags={"context/repo": REPO, "context/sha": sha})


@dg.definitions
def defs() -> dg.Definitions:
    return dg.Definitions(
        assets=[analyst_orders, answer_receipts.analyst_answer_receipt, answer_receipts.analyst_accepted_answer],
        asset_checks=[answer_gate.analyst_gate],
        sensors=[context_repo_head_sensor, answer_receipts.analyst_receipt_sensor],
    )

"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path

os.environ.setdefault("CONTEXT_TTL_SECONDS", "0")

from hooli_agents.context_analyst import context_sql_mcp as ctxsql

DEFAULT_LEDGER = "s3://hooli-demo/answer-receipts"


def _fs():
    """Ledger store: a local path or an fsspec URL; RECEIPT_LEDGER_ENDPOINT points s3 at MinIO."""
    import fsspec

    client_kwargs = {}
    if endpoint := os.environ.get("RECEIPT_LEDGER_ENDPOINT"):
        client_kwargs["endpoint_url"] = endpoint
    if region := os.environ.get("AWS_REGION"):
        client_kwargs["region_name"] = region
    opts = {"client_kwargs": client_kwargs} if client_kwargs else {}
    fs, root = fsspec.core.url_to_fs(os.environ.get("RECEIPT_LEDGER", DEFAULT_LEDGER), **opts)
    return fs, root.rstrip("/")


def _entries() -> list[dict]:
    fs, root = _fs()
    if not fs.exists(root):
        return []
    return [json.loads(fs.cat_file(p)) for p in sorted(fs.glob(f"{root}/*.json"))]


def ledger_entries() -> list[dict]:
    return _entries()

REQUIRED_FIELDS = {
    "question": "The question that was asked.",
    "answer": "The answer you will give, including every number you cite.",
    "metric": "Name of the defined metric you used (from list_metrics). Empty only if the context defines none.",
    "definition_from": "The context file that defines the metric, as returned by run_metric (definition_from).",
    "numbers_cited": "The numbers in your answer that come from THIS metric, as plain numbers. One receipt per metric: if the answer uses several metrics, submit one receipt for each, citing only that metric's numbers.",
    "context_commit": "The context_sha returned by run_metric.",
    "group_by / filters": "The same group_by and filters you passed to run_metric, if any.",
    "no_definition_reason": "Only when no metric defines the question: why, and which context you used instead.",
}

CRITERIA = [
    ("uses_a_defined_metric", "The number comes from a metric the context defines, or the receipt says why none applies."),
    ("definition_file_matches", "The definition file cited is the file that defines that metric."),
    ("numbers_reproduce", "Re-running the metric from the repo gives every number cited."),
    ("answer_states_the_numbers", "Every number cited appears in the answer text."),
    ("context_is_current", "The receipt was built on the current commit of the context."),
]


def required_receipt() -> dict:
    return {"required": REQUIRED_FIELDS, "verifiers": [{"name": n, "criterion": c} for n, c in CRITERIA]}


def _numbers(values) -> list[float]:
    out = []
    for v in values or []:
        try:
            out.append(float(v))
        except (TypeError, ValueError):
            continue
    return out


def _result_numbers(rows) -> list[float]:
    return [float(v) for row in rows for v in row if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _appears(number: float, text: str) -> bool:
    flat = text.replace(",", "").replace("$", "")
    forms = {f"{number:.2f}", f"{number:.1f}", f"{number:.0f}", f"{number}"}
    return any(re.search(rf"(?<![\d.]){re.escape(f)}(?![\d])", flat) for f in forms)


def verify(receipt: dict) -> dict:
    ctx = ctxsql.get_context(force=True)
    checks: list[dict] = []

    def add(name: str, passed: bool, detail: str):
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    metric = str(receipt.get("metric") or "").strip().lower()
    defined = ctx.metrics.get(metric)
    if defined:
        add("uses_a_defined_metric", True, f"{metric} is defined in {defined['_source']}.")
    elif not metric and str(receipt.get("no_definition_reason") or "").strip():
        add("uses_a_defined_metric", True, "No metric applies: " + str(receipt["no_definition_reason"])[:160])
    else:
        add("uses_a_defined_metric", False, f"'{metric}' is not a metric in the context. Defined: {', '.join(sorted(ctx.metrics))}.")

    cited = str(receipt.get("definition_from") or "").strip()
    if defined:
        add("definition_file_matches", cited == defined["_source"], f"cited {cited or 'nothing'}; the metric is defined in {defined['_source']}.")
    else:
        add("definition_file_matches", not cited, "No metric, so no definition file should be cited." if not cited else f"cited {cited} but no metric was named.")

    numbers = _numbers(receipt.get("numbers_cited"))
    recomputed: dict = {}
    if defined:
        recomputed = ctxsql.run_metric(metric, receipt.get("group_by") or None, receipt.get("filters") or None, limit=200)
    if defined and "error" in recomputed:
        add("numbers_reproduce", False, f"Re-running {metric} failed: {recomputed['error']}")
    elif defined:
        have = _result_numbers(recomputed["rows"])
        missing = [n for n in numbers if not any(abs(n - h) <= 0.01 for h in have)]
        add(
            "numbers_reproduce",
            bool(numbers) and not missing,
            "No numbers were cited." if not numbers else (f"These do not match {metric}: {missing}. It returns {[round(h, 2) for h in have][:6]}. If a number belongs to another metric, submit a separate receipt for that metric and cite only this metric's numbers here." if missing else f"All {len(numbers)} number(s) match a fresh run of {metric}."),
        )
    else:
        add("numbers_reproduce", not numbers, "No metric to re-run." if not numbers else "Numbers were cited with no metric to reproduce them.")

    answer = str(receipt.get("answer") or "")
    absent = [n for n in numbers if not _appears(n, answer)]
    add("answer_states_the_numbers", bool(answer) and not absent, "The answer is empty." if not answer else (f"The answer does not state: {absent}." if absent else "Every cited number appears in the answer."))

    commit = str(receipt.get("context_commit") or "").strip()[:7]
    add("context_is_current", commit == ctx.sha[:7], f"built on {commit or 'no commit'}; the context is now at {ctx.sha[:7]}.")

    return {
        "accepted": all(c["passed"] for c in checks),
        "checks": checks,
        "context_commit": ctx.sha[:7],
        "recomputed_sql": recomputed.get("sql") if isinstance(recomputed, dict) else None,
    }


def submit(receipt: dict, run_id: str = "") -> dict:
    """Verify a receipt, record it, and return the verdict. Every submission is recorded, accepted or not."""
    fs, root = _fs()
    fs.makedirs(root, exist_ok=True)
    verdict = verify(receipt)
    attempt = 1 + sum(1 for e in _entries() if run_id and e.get("run_id") == run_id)
    receipt_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
    entry = {"receipt_id": receipt_id, "run_id": run_id, "attempt": attempt, "submitted_at": time.time(), "receipt": receipt, "verdict": verdict}
    fs.pipe_file(f"{root}/{receipt_id}.json", json.dumps(entry, indent=2, default=str).encode())
    failed = [c for c in verdict["checks"] if not c["passed"]]
    return {
        "accepted": verdict["accepted"],
        "receipt_id": receipt_id,
        "attempt": attempt,
        "checks": verdict["checks"],
        "feedback": "Accepted. You may reply now." if verdict["accepted"] else "Rejected. Fix these and submit again: " + " | ".join(f"{c['name']}: {c['detail']}" for c in failed),
    }


def load(receipt_id: str) -> dict | None:
    fs, root = _fs()
    path = f"{root}/{receipt_id}.json"
    return json.loads(fs.cat_file(path)) if fs.exists(path) else None


def all_ids() -> list[str]:
    fs, root = _fs()
    return sorted(Path(p).stem for p in fs.glob(f"{root}/*.json")) if fs.exists(root) else []

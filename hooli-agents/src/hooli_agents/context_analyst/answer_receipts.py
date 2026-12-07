"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

import dagster as dg

from hooli_agents.context_analyst import checkpoint_lib as lib

RECEIPTS = dg.DynamicPartitionsDefinition(name="analyst_answer_receipts")
CHECKS = [dg.AssetCheckSpec(name=name, asset="analyst_answer_receipt", blocking=True, description=crit) for name, crit in lib.CRITERIA]


def _markdown(entry: dict, verdict: dict) -> str:
    r = entry["receipt"]
    lines = [
        f"## Answer receipt: {r.get('question', '')}",
        f"**Answer:** {r.get('answer', '')}",
        f"**Metric:** {r.get('metric') or 'none'}  ·  **Definition:** {r.get('definition_from') or 'none'}  ·  **Context commit:** {r.get('context_commit') or '?'}",
        f"**Numbers cited:** {r.get('numbers_cited')}",
        "",
        "### Verifiers",
    ]
    lines += [f"- {'✅' if c['passed'] else '❌'} **{c['name']}**: {c['detail']}" for c in verdict["checks"]]
    return "\n".join(lines)


@dg.asset(
    partitions_def=RECEIPTS,
    deps=["context_analyst_corpus"],
    group_name="context_analyst",
    kinds={"receipt"},
    check_specs=CHECKS,
    description="One receipt per checkpoint submission, with the verifiers' results. Stale when the context has changed since it was built.",
)
def analyst_answer_receipt(context: dg.AssetExecutionContext):
    entry = lib.load(context.partition_key)
    if entry is None:
        raise dg.Failure(f"No submission named {context.partition_key} in the receipt ledger.")
    verdict = lib.verify(entry["receipt"])  # re-derived now, so a later run shows drift against the current context
    r = entry["receipt"]
    yield dg.MaterializeResult(
        metadata={
            "question": r.get("question", ""),
            "receipt": dg.MetadataValue.md(_markdown(entry, verdict)),
            "metric": r.get("metric") or "none",
            "definition_from": r.get("definition_from") or "none",
            "context_commit_at_submission": r.get("context_commit") or "",
            "context_commit_now": verdict["context_commit"],
            "numbers_cited": dg.MetadataValue.json(r.get("numbers_cited") or []),
            "attempt": entry.get("attempt", 1),
            "accepted_at_submission": entry["verdict"]["accepted"],
            "accepted_now": verdict["accepted"],
            "agent_run_id": entry.get("run_id") or "",
        },
        check_results=[
            dg.AssetCheckResult(
                check_name=c["name"],
                passed=c["passed"],
                severity=dg.AssetCheckSeverity.ERROR,
                description=c["detail"],
                metadata={"criterion": dict(lib.CRITERIA).get(c["name"], "")},
            )
            for c in verdict["checks"]
        ],
    )


@dg.asset(
    partitions_def=RECEIPTS,
    deps=["analyst_answer_receipt"],
    group_name="context_analyst",
    kinds={"accepted"},
    description="Answers that passed every verifier. A rejected receipt never reaches this asset.",
)
def analyst_accepted_answer(context: dg.AssetExecutionContext) -> dg.MaterializeResult:
    entry = lib.load(context.partition_key) or {}
    r = entry.get("receipt", {})
    return dg.MaterializeResult(
        metadata={"question": r.get("question", ""), "answer": dg.MetadataValue.md(r.get("answer", "")), "metric": r.get("metric") or "none", "definition_from": r.get("definition_from") or "none"}
    )


@dg.sensor(
    name="analyst_receipt_sensor",
    asset_selection=dg.AssetSelection.assets("analyst_answer_receipt", "analyst_accepted_answer"),
    minimum_interval_seconds=30,
    default_status=dg.DefaultSensorStatus.STOPPED,
)
def analyst_receipt_sensor(context: dg.SensorEvaluationContext):
    known = set(context.instance.get_dynamic_partitions("analyst_answer_receipts"))
    new = [i for i in lib.all_ids() if i not in known]
    if not new:
        return dg.SkipReason("No new submissions.")
    return dg.SensorResult(
        dynamic_partitions_requests=[RECEIPTS.build_add_request(new)],
        run_requests=[dg.RunRequest(run_key=i, partition_key=i, tags={"receipt/id": i}) for i in new],
    )

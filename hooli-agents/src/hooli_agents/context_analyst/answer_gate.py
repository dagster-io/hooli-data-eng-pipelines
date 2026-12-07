"""Temporary stand-in for the components requested in components-prompt-context-repo.md sections 3, 7 and 8."""

import json

import dagster as dg

from hooli_agents.context_analyst import checkpoint_lib as lib

DATA_TOOLS = ("run_metric", "run_query")


def _tool_names(context: dg.AssetCheckExecutionContext, asset_key: dg.AssetKey) -> list[str]:
    event = context.instance.get_latest_materialization_event(asset_key)
    entries = event.asset_materialization.metadata if event and event.asset_materialization else {}
    raw = entries.get("tool_calls")
    calls = json.loads(raw.value if hasattr(raw, "value") and isinstance(raw.value, str) else json.dumps(getattr(raw, "data", []))) if raw else []
    return [str(c.get("tool", "")) for c in calls]


def _gate(context: dg.AssetCheckExecutionContext, asset_name: str) -> dg.AssetCheckResult:
    names = _tool_names(context, dg.AssetKey(asset_name))
    used_data = [n for n in names if n.endswith(DATA_TOOLS)]
    if not used_data:
        return dg.AssetCheckResult(passed=True, description="No business data was used, so no receipt is required.")
    entries = lib.ledger_entries()
    mine = [e for e in entries if e.get("run_id") == context.run.run_id]
    accepted = [e for e in mine if e["verdict"]["accepted"]]
    return dg.AssetCheckResult(
        passed=bool(accepted),
        severity=dg.AssetCheckSeverity.ERROR,
        description=(f"{len(accepted)} accepted receipt(s) of {len(mine)} submitted." if accepted else f"The answer used {', '.join(sorted(set(used_data)))} but no receipt was accepted ({len(mine)} submitted)."),
        metadata={"receipts_submitted": len(mine), "receipts_accepted": len(accepted)},
    )


@dg.asset_check(asset="context_analyst", name="answer_has_accepted_receipt", blocking=True, description="An answer that used business data needs an accepted receipt.")
def analyst_gate(context: dg.AssetCheckExecutionContext) -> dg.AssetCheckResult:
    return _gate(context, "context_analyst")

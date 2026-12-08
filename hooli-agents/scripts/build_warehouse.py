"""Build the analyst's synthetic DuckDB warehouse into the image so every pod has the same file."""
import os

# Definitions load with real secrets at runtime; the build only needs the seed assets.
for name in ("ENG_GITHUB_TOKEN", "ENG_REVIEWER_GITHUB_TOKEN", "SLACK_BOT_TOKEN", "ENG_DAGSTER_API_TOKEN"):
    os.environ.setdefault(name, "build-placeholder")

import dagster as dg  # noqa: E402
from hooli_agents.definitions import defs  # noqa: E402

loaded = defs() if callable(defs) else defs
SEED_KEYS = {
    "analyst_customers", "analyst_products", "analyst_marketing_spend", "analyst_orders",
    "analyst_order_items", "analyst_refunds", "analyst_subscriptions", "analyst_support_tickets",
}
seed_assets = [a for a in loaded.assets if any(k.to_user_string() in SEED_KEYS for k in a.keys)]
result = dg.materialize(seed_assets)
assert result.success, "warehouse seed failed"

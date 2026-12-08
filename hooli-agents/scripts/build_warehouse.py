"""Build the analyst's synthetic DuckDB warehouse into the image.

The agents treat this file as an external database. Pods do not share /tmp, and the data is
deterministic, so it is built once at image build from the specs in warehouse/.
"""
from pathlib import Path

import dagster as dg
import yaml
from dagster_community_components import SeedDataAssetComponent

# One table per spec, written one at a time to the same file.
ORDER = [
    "customers", "products", "marketing_spend", "orders",
    "order_items", "refunds", "subscriptions", "support_tickets",
]
SPEC_DIR = Path(__file__).resolve().parent.parent / "warehouse"

for name in ORDER:
    attributes = yaml.safe_load((SPEC_DIR / f"{name}.yaml").read_text())["attributes"]
    component = SeedDataAssetComponent(**attributes)
    defs = component.build_defs(dg.ComponentTree.for_test().load_context)
    result = dg.materialize(list(defs.assets))
    assert result.success, f"seed failed for {name}"
    print("built", name)

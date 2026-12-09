import dagster as dg
import pytest

from hooli_agents.definitions import defs


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in (
        "ENG_GITHUB_TOKEN",
        "ENG_REVIEWER_GITHUB_TOKEN",
        "SLACK_BOT_TOKEN",
        "ENG_DAGSTER_API_TOKEN",
        "CONTEXT_GITHUB_TOKEN",
        "CONTEXT_GITHUB_USER",
        "OPENAI_API_KEY",
    ):
        monkeypatch.setenv(name, "x")


def _loaded() -> dg.Definitions:
    return defs() if callable(defs) else defs


def test_slack_assistant_assets_sensor_and_gate():
    loaded = _loaded()
    keys = {k.to_user_string() for a in loaded.assets for k in a.keys}
    assert {"slack_assistant", "slack_assistant_reply", "analyst_artifact", "analyst_accepted"} <= keys

    sensor = next(s for s in loaded.sensors if s.name == "ask_hooli")
    assert sensor.default_status == dg.DefaultSensorStatus.STOPPED

    checks = {(c.asset_key.to_user_string(), c.name) for a in loaded.asset_checks or [] for c in getattr(a, "check_keys", [])}
    assert ("slack_assistant", "analyst_checkpoint_gate") in checks


def test_slack_assistant_is_read_only_on_the_platform():
    from pathlib import Path

    import yaml

    path = Path(__file__).parent.parent / "src/hooli_agents/defs/slack/slack_assistant/defs.yaml"
    allowed = yaml.safe_load(path.read_text())["attributes"]["allowed_tools"]
    platform = [t for t in allowed if t.startswith("dagster_plus__")]
    assert platform
    assert all(t.startswith(("dagster_plus__list_", "dagster_plus__get_")) for t in platform)


def test_slack_assistant_searches_the_docs_knowledge_base():
    from pathlib import Path

    import yaml

    loaded = _loaded()
    graph = loaded.resolve_asset_graph()
    assistant_parents = {k.to_user_string() for k in graph.get(dg.AssetKey("slack_assistant")).parent_keys}
    assert {"context_analyst_corpus", "dagster_docs_kb"} <= assistant_parents
    assert dg.AssetKey("dagster_docs_pages") in graph.get(dg.AssetKey("dagster_docs_kb")).parent_keys

    path = Path(__file__).parent.parent / "src/hooli_agents/defs/slack/slack_assistant/defs.yaml"
    attrs = yaml.safe_load(path.read_text())["attributes"]
    assert "dagster_docs_search_mcp__search" in attrs["allowed_tools"]
    assert {"server_resource_key": "dagster_docs_search_mcp"} in attrs["mcp_servers"]


def test_docs_ratings_loop_is_wired_to_one_receipt_store():
    d = _loaded()
    assert "context_receipts" in d.resources
    kb = next(a for a in d.assets if dg.AssetKey("dagster_docs_kb") in a.keys)
    assert kb is not None

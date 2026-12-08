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


def test_slack_router_assets_sensor_and_gate():
    loaded = _loaded()
    keys = {k.to_user_string() for a in loaded.assets for k in a.keys}
    assert {"slack_router", "slack_router_reply", "slack_analyst_artifact", "slack_analyst_accepted"} <= keys

    sensor = next(s for s in loaded.sensors if s.name == "ask_hooli")
    assert sensor.default_status == dg.DefaultSensorStatus.STOPPED

    checks = {(c.asset_key.to_user_string(), c.name) for a in loaded.asset_checks or [] for c in getattr(a, "check_keys", [])}
    assert ("slack_router", "slack_analyst_checkpoint_gate") in checks


def test_slack_router_agent_is_read_only_on_the_platform():
    from pathlib import Path

    import yaml

    path = Path(__file__).parent.parent / "src/hooli_agents/defs/slack/slack_router/defs.yaml"
    allowed = yaml.safe_load(path.read_text())["attributes"]["allowed_tools"]
    platform = [t for t in allowed if t.startswith("dagster_plus__")]
    assert platform
    assert all(t.startswith(("dagster_plus__list_", "dagster_plus__get_")) for t in platform)

import importlib
import sys

import dagster as dg


def test_definitions_load_with_static_dag_specs_when_airflow_metadata_unavailable(monkeypatch):
    class FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        def client(self, *args, **kwargs):
            return object()

    def unavailable_airflow_metadata(*args, **kwargs):
        raise RuntimeError("Airflow metadata is unavailable")

    import boto3
    import dagster_airlift.core as airlift_core

    monkeypatch.setattr(boto3, "Session", FakeSession)
    monkeypatch.setattr(airlift_core, "load_airflow_dag_asset_specs", unavailable_airflow_metadata)
    monkeypatch.setattr(airlift_core, "build_defs_from_airflow_instance", lambda *args, **kwargs: dg.Definitions())
    monkeypatch.setattr(airlift_core, "build_airflow_polling_sensor", lambda *args, **kwargs: None)

    sys.modules.pop("hooli_airlift.definitions", None)
    definitions = importlib.import_module("hooli_airlift.definitions")

    assert definitions.ml_finance_dag_asset.key == dg.AssetKey(
        ["mwaa_hooli_airflow_02", "dag", "ml_finance"]
    )
    assert definitions.reporting_dag_asset.key == dg.AssetKey(
        ["mwaa_hooli_airflow_02", "dag", "wbr_reporting"]
    )

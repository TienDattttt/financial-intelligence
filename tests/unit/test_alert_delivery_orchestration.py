from __future__ import annotations

import pytest


def test_alert_sensor_enqueues_snapshot_pair_only_after_operator_opt_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dagster = pytest.importorskip("dagster")
    from finintel.orchestration.alert_delivery import snapshot_alert_delivery_sensor

    with dagster.DagsterInstance.ephemeral() as instance:
        for previous, current in (("snap_0", "snap_1"), ("snap_1", "snap_2")):
            instance.report_runless_asset_event(
                dagster.AssetMaterialization(
                    asset_key="published_financial_marts",
                    metadata={"snapshot_id": current, "previous_snapshot_id": previous},
                )
            )

        monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "false")
        with dagster.build_sensor_context(instance=instance, cursor="0") as context:
            assert isinstance(
                snapshot_alert_delivery_sensor(context), dagster.SkipReason
            )
            assert context.cursor == "0"

        monkeypatch.setenv("FININTEL_ALERT_DELIVERY_ENABLED", "true")
        monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://localhost/finintel_app")
        with dagster.build_sensor_context(instance=instance, cursor="0") as context:
            first = snapshot_alert_delivery_sensor(context)
            assert isinstance(first, dagster.RunRequest)
            assert first.run_key == "snapshot-alerts:snap_1"
            assert first.run_config["ops"]["dispatch_snapshot_alerts"]["config"] == {
                "previous_snapshot_id": "snap_0",
                "snapshot_id": "snap_1",
            }
            first_cursor = context.cursor

        with dagster.build_sensor_context(
            instance=instance, cursor=first_cursor
        ) as context:
            second = snapshot_alert_delivery_sensor(context)
            assert isinstance(second, dagster.RunRequest)
            assert second.run_key == "snapshot-alerts:snap_2"

"""Unit tests for Group A remediation Task 2: A12, A13, and A14."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any, cast

import dagster as dg
import polars as pl
import pytest

from finintel.normalization.archive import NORMALIZATION_METADATA
from finintel.orchestration.assets import (
    PublishMartsConfig,
    _allocate_pipeline_run_id,
    _find_latest_full_normalize_batch,
    _resolve_facts_path_for_publish,
)
from finintel.orchestration.definitions import defs
from finintel.orchestration.resources import (
    DisclosureFetcherResource,
    FinIntelPathsResource,
    StateStoreResource,
)
from finintel.pipeline.analytics import AnalyticsHandler
from finintel.pipeline.cli import load_settings
from finintel.pipeline.state_store import StateStore
from finintel.transform.incremental import ML_MANIFEST_FILENAME


class _InMemoryStateStore:
    """Lightweight offline StateStore double for retry & schedule unit tests."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = data_root.resolve()
        self.metadata_dir = (self.data_root / "metadata").resolve()
        self._runs: dict[str, dict[str, Any]] = {}
        self._steps: list[dict[str, Any]] = []
        self._active_snapshot: dict[str, Any] | None = None

    @staticmethod
    def is_db_error(exc: BaseException) -> bool:
        _ = exc
        return False

    def table_exists(self, table_name: str) -> bool:
        return table_name == "active_snapshot"

    def active_snapshot(self) -> dict[str, Any] | None:
        return self._active_snapshot

    def publish_snapshot(self, *, run_id: str, snapshot_id: str) -> None:
        self._active_snapshot = {"run_id": run_id, "snapshot_id": snapshot_id}

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        return self._runs.get(run_id)

    def start_run(
        self,
        run_id: str,
        trigger_mode: str,
        parameters: dict[str, Any],
        git_sha: str | None,
    ) -> None:
        if run_id in self._runs:
            raise RuntimeError(f"Duplicate run_id {run_id!r}")
        self._runs[run_id] = {
            "run_id": run_id,
            "trigger_mode": trigger_mode,
            "parameters": dict(parameters),
            "git_sha": git_sha,
            "status": "RUNNING",
        }

    def finish_run(self, run_id: str, status: str) -> None:
        self._runs[run_id]["status"] = status

    def start_step(self, run_id: str, stage: str) -> int:
        step_id = len(self._steps) + 1
        self._steps.append(
            {"id": step_id, "run_id": run_id, "stage": stage, "status": "RUNNING"}
        )
        return step_id

    def finish_step(self, step_id: int, status: str) -> None:
        self._steps[step_id - 1]["status"] = status

    def completed_normalizations(self, source: str) -> list[tuple[str, bool]]:
        out: list[tuple[str, bool]] = []
        for step in reversed(self._steps):
            if step["stage"] != "NORMALIZE" or step["status"] != "SUCCEEDED":
                continue
            run = self._runs.get(step["run_id"], {})
            if run.get("status") != "SUCCEEDED":
                continue
            params = run.get("parameters", {})
            if params.get("source", source) == source:
                out.append((str(step["run_id"]), params.get("period") is None))
        return out


def test_settings_yaml_orchestration_keys_and_custom_ml_artifact_dir_honored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    custom_data = tmp_path / "custom_env_data"
    custom_models = tmp_path / "custom_models"
    custom_models.mkdir(parents=True)
    (custom_models / ML_MANIFEST_FILENAME).write_text("{}", encoding="utf-8")
    (cfg_dir / "custom_universe.yaml").write_text(
        "accounting_regime: CORPORATE\ntickers: [FPT]\n", encoding="utf-8"
    )
    (cfg_dir / "settings.yaml").write_text(
        json.dumps(
            {
                "orchestration": {
                    "data_root_env": "CUSTOM_DATA_ROOT_VAR",
                    "disclosure_fetch_online_env": "CUSTOM_ONLINE_VAR",
                    "universe_tickers_path": "custom_universe.yaml",
                    "ml_artifact_dir": str(custom_models),
                    "ml_retrain_cron": "0 4 2 1,4,7,10 *",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("CUSTOM_DATA_ROOT_VAR", str(custom_data))
    monkeypatch.setenv("CUSTOM_ONLINE_VAR", "false")
    monkeypatch.delenv("FININTEL_ML_ARTIFACT_DIR", raising=False)
    monkeypatch.delenv("FININTEL_DATA_ROOT", raising=False)

    paths = FinIntelPathsResource(
        project_root=str(tmp_path), config_dir=str(cfg_dir), data_root="data"
    )
    assert paths.resolved_data_root() == custom_data.resolve()

    fetcher = DisclosureFetcherResource()
    assert fetcher.effective_fetch_online(settings=paths.load_settings_dict()) is False

    from finintel.orchestration._config_resolvers import (
        resolve_configured_ml_retrain_cron,
        resolve_configured_universe_tickers_path,
        resolve_effective_ml_artifact_dir,
    )

    assert (
        resolve_configured_universe_tickers_path(paths)
        == (cfg_dir / "custom_universe.yaml").resolve()
    )
    assert resolve_effective_ml_artifact_dir(paths) == custom_models.resolve()
    assert (
        resolve_configured_ml_retrain_cron(paths.load_settings_dict())
        == "0 4 2 1,4,7,10 *"
    )

    # FININTEL_ML_ARTIFACT_DIR overrides settings.yaml and suppresses initial_ml_retrain_schedule loop
    env_models = tmp_path / "env_models"
    env_models.mkdir()
    (env_models / ML_MANIFEST_FILENAME).write_text("{}", encoding="utf-8")
    monkeypatch.setenv("FININTEL_ML_ARTIFACT_DIR", str(env_models))

    stub_store = _InMemoryStateStore(custom_data)
    stub_store.start_run("run_001", "SCHEDULED_CRON", {}, None)
    stub_store.publish_snapshot(run_id="run_001", snapshot_id="snap_001")
    monkeypatch.setattr(
        StateStoreResource,
        "get_store",
        lambda self: stub_store,
    )
    state_res = StateStoreResource(data_root=str(custom_data))

    with dg.DagsterInstance.ephemeral() as instance:
        sched = defs.get_schedule_def("initial_ml_retrain_schedule")
        ctx = dg.build_schedule_context(
            instance=instance,
            scheduled_execution_time=datetime(
                2026, 4, 2, 2, 15, tzinfo=timezone(timedelta(hours=7))
            ),
            resources={"paths": paths, "state": state_res},
            repository_def=defs.get_repository_def(),
        )
        res = sched.evaluate_tick(ctx)
        assert res.run_requests == []
        assert res.skip_message is not None and "already available" in res.skip_message


def test_normalized_financial_facts_retry_aligns_batch_dir_with_norm_run_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    paths = FinIntelPathsResource(
        project_root=str(tmp_path), data_root=str(tmp_path / "data")
    )
    (tmp_path / "config" / "taxonomy").mkdir(parents=True)
    state = _InMemoryStateStore(tmp_path / "data")

    dagster_run_id = "00000000-0000-0000-0000-000000000123"
    # Simulate first failed attempt recorded under raw dagster_run_id, leaving partial dir
    state.start_run(dagster_run_id, "SCHEDULED_CRON", {"source": "fhsc"}, None)
    state.finish_run(dagster_run_id, "FAILED")
    batches_parent = paths.resolved_curated_root() / "financial_facts"
    stale_dir = batches_parent / dagster_run_id
    stale_dir.mkdir(parents=True)
    (stale_dir / "partial.tmp").write_text("failed_attempt", encoding="utf-8")

    assert (
        _allocate_pipeline_run_id(cast(StateStore, state), dagster_run_id)
        == f"{dagster_run_id}_r1"
    )

    monkeypatch.setattr(StateStoreResource, "initialize", lambda self: state)

    def _fake_normalize(
        _state: Any,
        _raw_root: Path,
        _tax_dir: Path,
        destination: Path,
        **_kwargs: Any,
    ) -> Any:
        destination.mkdir(parents=True, exist_ok=True)
        pl.DataFrame({"issuer_id": ["FPT"]}).write_parquet(
            destination / "financial_facts.parquet"
        )
        pl.DataFrame({"issuer_id": ["FPT"]}).write_parquet(
            destination / "unmapped_metrics.parquet"
        )
        (destination / NORMALIZATION_METADATA).write_text(
            '{"source": "fhsc", "full_history": true, "taxonomy_sha256": "abc", "issuer_filings": {}}',
            encoding="utf-8",
        )

        class _Res:
            facts_path = destination / "financial_facts.parquet"
            unmapped_path = destination / "unmapped_metrics.parquet"
            facts_rows = 1
            unmapped_rows = 0
            recomputed_issuers = 1
            full_rebuild = True
            taxonomy_sha256 = "abc"

        return _Res()

    monkeypatch.setattr(
        "finintel.orchestration.assets.normalize_archive_incremental",
        _fake_normalize,
    )
    from finintel.orchestration.resources import StorageResource

    with dg.DagsterInstance.ephemeral() as instance:
        job_def = defs.get_job_def("downstream_publish_job")
        mat_res = job_def.execute_in_process(
            instance=instance,
            run_id=dagster_run_id,
            op_selection=["normalized_financial_facts"],
            resources={
                "paths": paths,
                "state": StateStoreResource(data_root=str(tmp_path / "data")),
                "storage": StorageResource(backend="parquet"),
                "disclosure_fetcher": DisclosureFetcherResource(fetch_online=False),
            },
        )
        assert mat_res.success

    expected_retry_id = f"{dagster_run_id}_r1"
    retry_dir = (batches_parent / expected_retry_id).resolve()
    assert retry_dir.is_dir()
    retry_run = state.get_run(expected_retry_id)
    assert retry_run is not None
    assert retry_run["parameters"]["batch_dir"] == str(retry_dir)

    found = _find_latest_full_normalize_batch(
        cast(StateStore, state),
        batches_parent,
        source="fhsc",
    )
    assert found == retry_dir
    resolved = _resolve_facts_path_for_publish(
        paths=paths,
        state_store=cast(StateStore, state),
        config=PublishMartsConfig(source="fhsc"),
        dagster_run_id=dagster_run_id,
    )
    assert resolved == (retry_dir / "financial_facts.parquet").resolve()


def test_cli_analytics_handler_wires_storage_settings_and_model_artifact_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FININTEL_APP_PG_DSN", "postgresql://u:p@127.0.0.1:5432/app")
    monkeypatch.delenv("FININTEL_ML_ARTIFACT_DIR", raising=False)
    monkeypatch.delenv("FININTEL_STORAGE_BACKEND", raising=False)

    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir()
    custom_models = tmp_path / "cli_models"
    settings_file = cfg_dir / "settings.yaml"
    settings_file.write_text(
        json.dumps(
            {
                "data_root": str(tmp_path / "data"),
                "storage": {
                    "backend": "parquet",
                    "catalog_alias": "custom_lake_alias",
                },
                "orchestration": {
                    "data_root_env": "CUSTOM_CLI_DATA_ROOT",
                    "ml_artifact_dir": str(custom_models),
                },
                "analytics": {
                    "ml": {
                        "enabled": True,
                        "approved_target": True,
                        "test_start": "2025-01-01",
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    parsed_cli_settings = load_settings(settings_file)
    state = StateStore(data_root=tmp_path / "data")
    handler = AnalyticsHandler(
        state=state,
        config_dir=cfg_dir,
        settings=parsed_cli_settings.analytics,
        storage_settings=parsed_cli_settings.storage,
        orchestration_settings=parsed_cli_settings.orchestration,
    )
    ml_cfg = handler._build_ml_config()
    assert ml_cfg.model_artifact_dir == custom_models.resolve()
    repo = handler._build_storage_repository(tmp_path / "data")
    assert repo._backend == "parquet"
    assert repo._catalog_alias == "custom_lake_alias"

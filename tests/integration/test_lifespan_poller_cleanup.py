"""Real PostgreSQL/DuckLake lifecycle ownership and poller cleanup regression."""

import asyncio
import os
from pathlib import Path

from finintel.pipeline.state_store import StateStore
from finintel.serving.api import create_app
from finintel.storage.ducklake_store import DuckLakeStore
from tests.real_financial import archived_financials


def test_overlapping_lifespans_release_their_own_snapshot_pollers(
    tmp_path: Path,
) -> None:
    facts, issuers = archived_financials(("FPT",))
    state = StateStore(data_root=tmp_path)
    state.initialize()
    state.start_run("poller-cleanup", "CLI_MANUAL", {}, None)
    DuckLakeStore(
        data_path=tmp_path / "lakehouse/data", state_store=state
    ).publish_snapshot(
        "snap_poller_cleanup",
        {"financial_facts.parquet": facts, "issuers.parquet": issuers},
        run_id="poller-cleanup",
    )
    app = create_app(data_root=tmp_path, valkey_url=os.environ["FININTEL_VALKEY_URL"])

    async def exercise() -> None:
        async with app.router.lifespan_context(app):
            first = app.state.snapshot_sync
            assert first.is_poller_running
            async with app.router.lifespan_context(app):
                second = app.state.snapshot_sync
                assert second is not first and second.is_poller_running
            assert not second.is_poller_running
            assert first.is_poller_running
        assert not first.is_poller_running

    asyncio.run(exercise())

"""Unit tests for Group B alerts & cross-cutting mobile/URL contracts (B1, B5, B6, B7, A5/B12, D6, D8)."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from finintel.alerts._expo_push import (
    EXPO_ANDROID_ALERT_CHANNEL_ID,
    build_expo_push_message,
)
from finintel.alerts._store import InMemoryAlertStore, PushDeviceRecord
from finintel.alerts.detector import AlertEvent, AlertEventType
from finintel.alerts.dispatcher import AlertDispatcher
from finintel.auth._store import InMemoryAppStore
from finintel.auth.email import (
    DEFAULT_APP_PUBLIC_URL,
    ResendEmailAdapter,
    resolve_app_public_url,
)


def test_d6_expo_push_includes_android_channel_id_and_maps_red_flag_to_quality() -> (
    None
):
    """D6: Expo push payload includes channelId='finintel-risk-alerts' and maps NEW_RED_FLAG_TRIGGERED -> 'quality'."""
    now = datetime(2026, 12, 9, 9, 0, tzinfo=UTC)
    device = PushDeviceRecord(
        device_id=uuid4(),
        user_id=uuid4(),
        session_id=uuid4(),
        expo_push_token="ExponentPushToken[test-d6-token]",
        platform="android",
        device_label="Pixel 9",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    ev = AlertEvent(
        dedup_key="a" * 64,
        snapshot_id="snap_d6",
        ticker="HPG",
        event_type=AlertEventType.NEW_RED_FLAG_TRIGGERED,
        severity="CRITICAL",
        title_vi="HPG: Cảnh báo chất lượng báo cáo mới",
        evidence={"flag_code": "RF_02"},
        detected_at=now,
    )
    msg = build_expo_push_message(
        device=device,
        event=ev,
        notification_id=uuid4(),
    )
    assert msg["channelId"] == EXPO_ANDROID_ALERT_CHANNEL_ID == "finintel-risk-alerts"
    data = msg["data"]
    assert isinstance(data, dict)
    assert data["tab"] == "quality"
    assert data["route"] == "/companies/HPG"


def test_d8_canonical_app_public_url_defaults_and_env_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D8: Both ResendEmailAdapter and AlertDispatcher resolve FININTEL_APP_PUBLIC_URL with app.finintel.vn default."""
    monkeypatch.delenv("FININTEL_APP_PUBLIC_URL", raising=False)
    assert DEFAULT_APP_PUBLIC_URL == "https://app.finintel.vn"
    assert resolve_app_public_url() == "https://app.finintel.vn"

    adapter = ResendEmailAdapter(api_key="re_test_key")
    dispatcher = AlertDispatcher(
        alert_store=InMemoryAlertStore(app_store=InMemoryAppStore())
    )
    assert adapter._public_url == "https://app.finintel.vn"
    assert adapter._reset_base_url == "https://app.finintel.vn"
    assert dispatcher._app_public_url == "https://app.finintel.vn"

    monkeypatch.setenv("FININTEL_APP_PUBLIC_URL", "https://staging.finintel.vn/")
    assert resolve_app_public_url() == "https://staging.finintel.vn"


def test_a5_b12_remote_object_store_attach_in_vps_loader_and_serving_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """A5/B12: Both _vps_snapshot_loader.attach_ducklake_ro and serving._cache attach remote R2/S3 when is_remote=True."""
    import duckdb

    from finintel.alerts import _vps_snapshot_loader as loader_mod
    from finintel.serving.queries import _cache as cache_mod
    from finintel.storage import object_store as os_mod

    monkeypatch.setenv("FININTEL_OBJECT_STORE_BACKEND", "r2")
    monkeypatch.setenv("FININTEL_OBJECT_STORE_BUCKET", "finintel-prod")
    monkeypatch.setenv(
        "FININTEL_R2_ENDPOINT_URL", "https://acct.r2.cloudflarestorage.com"
    )
    monkeypatch.setenv("FININTEL_S3_ACCESS_KEY_ID", "ak_test")
    monkeypatch.setenv("FININTEL_S3_SECRET_ACCESS_KEY", "sk_test")
    monkeypatch.setenv(
        "FININTEL_DUCKLAKE_PG_DSN", "postgresql://ro:pw@localhost:5432/ducklake"
    )

    calls: list[dict[str, object]] = []

    def _fake_remote_attach(self_cfg: object, con: object, **kwargs: object) -> None:
        _ = (self_cfg, con)
        calls.append(dict(kwargs))

    monkeypatch.setattr(
        os_mod.ObjectStoreConfig, "attach_remote_ducklake", _fake_remote_attach
    )
    if hasattr(os_mod, "attach_ducklake_with_object_store"):
        monkeypatch.delattr(os_mod, "attach_ducklake_with_object_store", raising=False)

    with duckdb.connect(":memory:") as con:
        loader_mod.attach_ducklake_ro(
            con,
            data_root=tmp_path,
            catalog_alias="finintel_lake",
            ducklake_pg_dsn="postgresql://ro:pw@localhost:5432/ducklake",
        )
        cache_mod._attach_ducklake_for_serving(
            con,
            data_path=tmp_path / "lakehouse" / "data",
            catalog_alias="finintel_lake",
            catalog_driver="postgres",
            postgres_dsn_env="FININTEL_DUCKLAKE_PG_DSN",
        )
    assert len(calls) == 2
    assert all(c["catalog_alias"] == "finintel_lake" for c in calls)
    assert all(c["read_only"] is True for c in calls)


def test_b6_derives_merton_dtd_without_merton_parquet_and_delivers_custom_thresholds_up_to_10(
    tmp_path: Path,
) -> None:
    """B6: Derives Merton DTD from market_prices + BS facts when merton_dtd.parquet is absent,
    and scan_all_thresholds=True alerts a 4.5 subscriber on 5.2->3.8 and a 1.5 subscriber on 3.8->1.2 without spamming."""
    from datetime import date, timedelta
    from pathlib import Path

    import polars as pl

    from finintel.alerts._merton_snapshot import derive_snapshot_merton_dtd_frame
    from finintel.alerts._store import AlertSubscriptionUpsert
    from finintel.alerts.detector import detect_snapshot_alerts
    from finintel.auth.rate_limit import AuthRateLimiter
    from finintel.auth.service import AuthService
    from finintel.domain.compliance import CURRENT_CONSENT_POLICY_VERSION
    from finintel.storage.schemas import (
        ANALYTICS_SCHEMAS,
        FILINGS_MANIFEST_SCHEMA,
        FILINGS_MANIFEST_TABLE,
        MARKET_PRICES_SCHEMA,
        ML_SCORES_SCHEMA,
        ML_SCORES_TABLE,
        RED_FLAGS_TABLE,
    )
    from finintel.workspace.service import WorkspaceService

    _ = Path
    issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_HPG"],
            "ticker": ["HPG"],
            "exchange": ["HOSE"],
            "company_name_vn": ["Hòa Phát"],
            "accounting_regime": ["CORPORATE"],
        }
    )
    start_d = date(2026, 1, 5)
    price_rows: list[dict[str, object]] = []
    session_idx = 0
    cursor_d = start_d
    while session_idx < 210:
        if cursor_d.weekday() < 5:
            close = (
                28000.0 * (0.996 ** (session_idx - 120))
                if session_idx > 120
                else 26000.0 + (session_idx * 15.0)
            )
            price_rows.append(
                {
                    "issuer_id": "ISS_HPG",
                    "ticker": "HPG",
                    "trade_date": cursor_d,
                    "close_raw": close,
                    "close_adj": close,
                    "volume": 1_500_000.0,
                    "shares_outstanding_market": 1_000_000_000.0,
                    "source_provider": "test",
                }
            )
            session_idx += 1
        cursor_d += timedelta(days=1)

    mp_dir = tmp_path / "market_prices"
    mp_dir.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(price_rows, schema=MARKET_PRICES_SCHEMA).write_parquet(
        mp_dir / "market_prices.parquet"
    )

    facts_df = pl.DataFrame(
        [
            {
                "issuer_id": "ISS_HPG",
                "statement_scope": "CONSOLIDATED",
                "period_type": "QUARTER",
                "fiscal_year_start_date": date(2026, 1, 1),
                "period_end_date": date(2026, 6, 30),
                "metric_id": mid,
                "taxonomy_version": "VAS_TT200_2014",
                "revision_no": 1,
                "filing_id": "FIL_1",
                "fiscal_year": 2026,
                "fiscal_quarter": 2,
                "period_start_date": date(2026, 4, 1),
                "published_at": date(2026, 7, 20),
                "published_at_basis": "EXACT_FILING",
                "effective_available_at": date(2026, 7, 20),
                "revision_reason": "ORIGINAL",
                "value": val,
                "unit": "VND",
                "sign_convention_applied": True,
                "source_line_label_vn": mid,
            }
            for mid, val in (
                ("BS_TOTAL_ASSETS", 40_000_000_000_000.0),
                ("BS_TOTAL_LIABILITIES", 18_000_000_000_000.0),
                ("BS_SHORT_TERM_BORROWINGS", 8_000_000_000_000.0),
                ("BS_LONG_TERM_BORROWINGS", 6_000_000_000_000.0),
                ("BS_CONVERTIBLE_BONDS", 0.0),
                ("BS_ORDINARY_SHARES_CAPITAL", 10_000_000_000_000.0),
                ("BS_TREASURY_SHARES", 0.0),
            )
        ]
    )
    derived = derive_snapshot_merton_dtd_frame(
        data_root=tmp_path,
        issuers_df=issuers,
        facts_df=facts_df,
    )
    assert not derived.is_empty()
    assert set(derived.columns) >= {"issuer_id", "trade_date", "merton_dtd", "dtd_flag"}
    assert derived["dtd_flag"][0] == "VALID"
    assert derived["merton_dtd"][0] is not None

    # Multi-subscriber crossing check (User Low = 1.5, User High = 4.5):
    app_store = InMemoryAppStore()
    auth_svc = AuthService(app_store, rate_limiter=AuthRateLimiter(valkey_url=""))
    ws_svc = WorkspaceService(app_store)
    store = InMemoryAlertStore(app_store=app_store)

    user_ids = {}
    for key, thresh, mail in (
        ("low", 1.5, "low@finintel.vn"),
        ("high", 4.5, "high@finintel.vn"),
    ):
        prof = auth_svc.register(
            email=mail,
            password="StrongPassword!2026",
            display_name=key,
            accepted_consent_version=CURRENT_CONSENT_POLICY_VERSION.version,
            accept_account_core=True,
            accept_alert_notifications=True,
        )
        logged = auth_svc.login(email=mail, password="StrongPassword!2026")
        auth_u = auth_svc.authenticate_session_token(logged.session_token)
        assert auth_u is not None
        wl = ws_svc.create_watchlist(user=auth_u, name=f"WL_{key}")
        ws_svc.add_ticker(user=auth_u, watchlist_id=wl.watchlist_id, ticker="HPG")
        store.upsert_subscription(
            AlertSubscriptionUpsert(
                user_id=prof.user_id,
                in_app_enabled=True,
                email_digest_enabled=False,
                merton_dtd_threshold=thresh,
            )
        )
        user_ids[key] = prof.user_id

    empty_manifest = pl.DataFrame(schema=FILINGS_MANIFEST_SCHEMA)
    empty_ml = pl.DataFrame(schema=ML_SCORES_SCHEMA)
    empty_rf = pl.DataFrame(schema=ANALYTICS_SCHEMAS[RED_FLAGS_TABLE])

    def _snap(dtd_val: float, td: date) -> dict[str, pl.DataFrame]:
        return {
            "issuers.parquet": issuers,
            FILINGS_MANIFEST_TABLE: empty_manifest,
            ML_SCORES_TABLE: empty_ml,
            RED_FLAGS_TABLE: empty_rf,
            "merton_dtd.parquet": pl.DataFrame(
                {
                    "issuer_id": ["ISS_HPG"],
                    "trade_date": [td],
                    "merton_dtd": [dtd_val],
                    "dtd_flag": ["VALID"],
                }
            ),
        }

    # Step A: 5.2 -> 3.8 crosses 4.5 (User High alerted, User Low NOT alerted)
    evs_step_a = detect_snapshot_alerts(
        _snap(5.2, date(2026, 12, 8)),
        _snap(3.8, date(2026, 12, 9)),
        snapshot_id="snap_a",
        scan_all_thresholds=True,
    )
    assert len(evs_step_a) == 1
    AlertDispatcher(alert_store=store).dispatch_events(evs_step_a)
    _, total_high_a, _ = store.list_notifications(user_ids["high"])
    _, total_low_a, _ = store.list_notifications(user_ids["low"])
    assert total_high_a == 1
    assert total_low_a == 0

    # Step B: 3.8 -> 1.2 crosses 1.5 (User Low alerted now! User High NOT spammed a second time!)
    evs_step_b = detect_snapshot_alerts(
        _snap(3.8, date(2026, 12, 9)),
        _snap(1.2, date(2026, 12, 10)),
        snapshot_id="snap_b",
        scan_all_thresholds=True,
    )
    assert len(evs_step_b) == 1
    AlertDispatcher(alert_store=store).dispatch_events(evs_step_b)
    _, total_high_b, _ = store.list_notifications(user_ids["high"])
    _, total_low_b, _ = store.list_notifications(user_ids["low"])
    assert total_high_b == 1
    assert total_low_b == 1


def test_b5_dagster_snapshot_delivery_helper_wires_b2b_expo_and_closes_store(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """B5: run_dagster_snapshot_alert_delivery loads 6-table snapshots, wires B2B+Expo, and closes stores."""
    from unittest.mock import MagicMock

    import polars as pl

    from finintel.alerts import _snapshot_delivery as sd_mod
    from finintel.alerts import run_dagster_snapshot_alert_delivery
    from finintel.alerts._vps_snapshot_loader import LoadedDetectorInputs
    from finintel.storage.schemas import (
        ANALYTICS_SCHEMAS,
        FILINGS_MANIFEST_SCHEMA,
        FILINGS_MANIFEST_TABLE,
        ML_SCORES_SCHEMA,
        ML_SCORES_TABLE,
        RED_FLAGS_TABLE,
    )

    closed: list[str] = []
    fake_gw = MagicMock()
    fake_gw.list_active_webhooks_for_event.return_value = []
    fake_gw.close.side_effect = lambda: closed.append("gw_closed")

    fake_alert_store = InMemoryAlertStore(app_store=InMemoryAppStore())
    monkeypatch.setattr(sd_mod, "_create_alert_store", lambda _dsn: fake_alert_store)
    monkeypatch.setattr(sd_mod, "_create_gateway_store", lambda _dsn: fake_gw)

    base_tables = {
        "issuers.parquet": pl.DataFrame({"issuer_id": ["I1"], "ticker": ["HPG"]}),
        FILINGS_MANIFEST_TABLE: pl.DataFrame(schema=FILINGS_MANIFEST_SCHEMA),
        ML_SCORES_TABLE: pl.DataFrame(schema=ML_SCORES_SCHEMA),
        RED_FLAGS_TABLE: pl.DataFrame(schema=ANALYTICS_SCHEMAS[RED_FLAGS_TABLE]),
    }
    monkeypatch.setattr(
        sd_mod,
        "_load_committed_pair_inputs",
        lambda **_kw: LoadedDetectorInputs(
            prev_tables=base_tables,
            curr_tables=base_tables,
            prev_reg=None,
            curr_reg=None,
            prev_dtd=None,
            curr_dtd=None,
            next_ext_baseline_json="{}",
        ),
    )

    summary = run_dagster_snapshot_alert_delivery(
        "snap_prev",
        "snap_curr",
        dsn="postgresql://u:p@localhost:5432/finintel_app",
        data_root=tmp_path,
        storage_backend="parquet",
    )
    assert summary.events_processed == 0
    assert closed == ["gw_closed"]


def test_b7_vps_periodic_maintenance_purges_expired_dossiers_and_reconciles_ops_queues(
    tmp_path: Path,
) -> None:
    """B7: run_vps_periodic_maintenance purges expired private-credit dossiers and reconciles ops queues against snapshot."""
    from datetime import date
    from unittest.mock import MagicMock

    import polars as pl

    from finintel.alerts._vps_maintenance import run_vps_periodic_maintenance
    from finintel.ops.lifecycle import IssuerLifecycleEventRecord
    from finintel.ops.qa_service import OpsRevisionRecord, OpsTicketRecord

    fake_pc = MagicMock()
    fake_pc.purge_expired_dossiers.return_value = 3

    ev_id = uuid4()
    fake_ops = MagicMock()
    fake_ops.list_queued_lifecycle_events.return_value = [
        IssuerLifecycleEventRecord(
            event_id=ev_id,
            issuer_id="ISS_DEL",
            ticker="DEL",
            exchange="DELISTED",
            event_type="DELISTING",
            effective_date=date(2026, 10, 1),
            fy_end_month=12,
            previous_exchange="HOSE",
            source_url="",
            notes="",
            status="QUEUED_FOR_SYNC",
            recorded_by_user_id=None,
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
        )
    ]
    sub_id = uuid4()
    ticket_id = uuid4()
    fake_ops.pending_approved_reingests.return_value = [
        OpsTicketRecord(
            ticket_id=ticket_id,
            issuer_id="ISS_HPG",
            ticker="HPG",
            filing_id="FIL_HPG_V1",
            statement_scope="CONSOLIDATED",
            period_type="QUARTER",
            period_end_date=date(2026, 9, 30),
            taxonomy_version="VAS_TT200_2014",
            rule_code="QG1_BS_IMBALANCE",
            severity="CRITICAL",
            details_json="{}",
            status="RESOLVED",
            decision="APPROVE_REINGEST",
            assigned_to_user_id=None,
            root_cause_note="",
            latest_revision_no=2,
            created_at=datetime(2026, 10, 1, tzinfo=UTC),
            updated_at=datetime(2026, 10, 2, tzinfo=UTC),
            resolved_at=datetime(2026, 10, 2, tzinfo=UTC),
            resolved_by_user_id=None,
            revisions=[
                OpsRevisionRecord(
                    submission_id=sub_id,
                    ticket_id=ticket_id,
                    issuer_id="ISS_HPG",
                    filing_id="FIL_HPG_V1",
                    revision_no=2,
                    source_url=None,
                    raw_file_sha256=None,
                    reason="Corrected restatement",
                    payload_summary_json="{}",
                    reingest_status="PENDING_REINGEST",
                    dagster_run_id=None,
                    submitted_by_user_id=None,
                    submitted_at=datetime(2026, 10, 2, tzinfo=UTC),
                )
            ],
        )
    ]

    active_issuers = pl.DataFrame(
        {
            "issuer_id": ["ISS_DEL", "ISS_HPG"],
            "ticker": ["DEL", "HPG"],
            "exchange": ["DELISTED", "HOSE"],
            "delisted_date": [date(2026, 10, 1), None],
        }
    )
    active_filings = pl.DataFrame(
        {
            "issuer_id": ["ISS_HPG"],
            "statement_scope": ["CONSOLIDATED"],
            "period_type": ["QUARTER"],
            "period_end_date": [date(2026, 9, 30)],
            "filing_id": ["FIL_HPG_V2"],
            "revision_no": [2],
        }
    )

    summary = run_vps_periodic_maintenance(
        app_pg_dsn="postgresql://u:p@localhost:5432/finintel_app",
        data_root=tmp_path,
        active_issuers_df=active_issuers,
        active_filings_df=active_filings,
        private_credit_store=fake_pc,
        ops_store=fake_ops,
    )
    assert summary.purged_dossiers == 3
    assert summary.reconciled_lifecycle_events == 1
    assert summary.reconciled_reingest_tickets == 1
    fake_ops.update_lifecycle_event_status.assert_called_once()
    fake_ops.track_reingest_run.assert_called_once_with(
        sub_id,
        status="COMPLETED",
        dagster_run_id=None,
    )

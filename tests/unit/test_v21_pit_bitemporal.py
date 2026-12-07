"""Unit tests for Task 1 / Fix #6: Clean Bitemporal PIT Decoupling (``merton_effective_trade_date``)."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
from finintel.ml.supervised.target import build_distress_targets
from finintel.ml.supervised.temporal_split import (
    attach_pit_sector_z_features,
    purged_two_way_split,
    purged_walk_forward_split,
)


def _weekday_prices(
    issuer_ids: list[str],
    start: date,
    end: date,
    *,
    base_close: float = 20_000.0,
) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    cur = start
    step = 0
    while cur <= end:
        if cur.weekday() < 5:
            for idx, iss in enumerate(issuer_ids):
                px = base_close * (1.0 + 0.001 * step + 0.01 * ((step + idx) % 5))
                rows.append(
                    {
                        "issuer_id": iss,
                        "ticker": iss,
                        "trade_date": cur,
                        "close_raw": px,
                        "close_adj": px,
                        "volume": 100_000.0,
                        "shares_outstanding_market": 100_000_000.0,
                        "source_provider": "vietcap_iq",
                    }
                )
            step += 1
        cur += timedelta(days=1)
    return pl.DataFrame(
        rows,
        schema={
            "issuer_id": pl.String,
            "ticker": pl.String,
            "trade_date": pl.Date,
            "close_raw": pl.Float64,
            "close_adj": pl.Float64,
            "volume": pl.Float64,
            "shares_outstanding_market": pl.Float64,
            "source_provider": pl.String,
        },
    )


def _merton_period_row(
    issuer_id: str,
    *,
    avail: date,
    period_end: date = date(2024, 3, 31),
    fiscal_year: int = 2024,
    fiscal_quarter: int = 1,
    ebit_margin: float = 0.12,
) -> dict[str, object]:
    return {
        "issuer_id": issuer_id,
        "accounting_regime": "CORPORATE",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fiscal_quarter,
        "period_end_date": period_end,
        "_period_available_at": avail,
        "BS_TOTAL_ASSETS": 2_000e9,
        "BS_TOTAL_LIABILITIES": 800e9,
        "BS_SHORT_TERM_BORROWINGS": 200e9,
        "BS_LONG_TERM_BORROWINGS": 200e9,
        "BS_CONVERTIBLE_BONDS": 0.0,
        "estimated_shares_outstanding": 100_000_000.0,
        "ebit_margin": ebit_margin,
        "cash_conversion_cycle": 40.0 + ebit_margin * 100.0,
        "asset_turnover": 0.8 + ebit_margin,
        "debt_to_equity": 0.6 + ebit_margin,
    }


def _target_period_row(
    issuer_id: str,
    *,
    avail: date,
    merton_effective_trade_date: date | None,
    period_end: date = date(2024, 3, 31),
    fiscal_year: int = 2024,
    fiscal_quarter: int = 1,
) -> dict[str, object]:
    return {
        "issuer_id": issuer_id,
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fiscal_quarter,
        "period_end_date": period_end,
        "accounting_regime": "CORPORATE",
        "BS_TOTAL_EQUITY": 1_200e9,
        "parent_equity": 1_150e9,
        "interest_coverage": 4.5,
        "CF_OPERATING_CASH_FLOW": 150e9,
        "current_ratio": 1.6,
        "roa": 0.06,
        "_period_available_at": avail,
        "merton_effective_trade_date": merton_effective_trade_date,
    }


def test_attach_merton_preserves_period_available_at_and_emits_effective_trade_date() -> (
    None
):
    """Weekend Merton alignment emits merton_effective_trade_date without mutating _period_available_at."""
    prices = _weekday_prices(["AAA"], date(2023, 4, 1), date(2024, 5, 10))
    sat_filing = date(2024, 4, 27)
    mon_trade = date(2024, 4, 29)
    fri_filing = date(2024, 4, 26)

    periods = pl.DataFrame(
        [
            _merton_period_row(
                "AAA",
                avail=sat_filing,
                period_end=date(2024, 3, 31),
                fiscal_year=2024,
                fiscal_quarter=1,
            ),
            _merton_period_row(
                "AAA",
                avail=fri_filing,
                period_end=date(2023, 12, 31),
                fiscal_year=2023,
                fiscal_quarter=4,
            ),
            _merton_period_row(
                "NO_PX",
                avail=sat_filing,
                period_end=date(2024, 3, 31),
                fiscal_year=2024,
                fiscal_quarter=1,
            ),
        ]
    )

    attached = attach_merton_dtd_to_periods(
        periods,
        prices,
        as_of=date(2024, 5, 10),
    )

    assert "merton_effective_trade_date" in attached.columns
    assert attached.schema["merton_effective_trade_date"] == pl.Date
    assert attached["_period_available_at"].to_list() == [
        sat_filing,
        fri_filing,
        sat_filing,
    ]

    sat_row = attached.row(0, named=True)
    assert sat_row["_period_available_at"] == sat_filing
    assert sat_row["merton_effective_trade_date"] == mon_trade
    assert sat_row["dtd_flag"] == "VALID"
    assert sat_row["merton_dtd"] is not None

    fri_row = attached.row(1, named=True)
    assert fri_row["_period_available_at"] == fri_filing
    assert fri_row["merton_effective_trade_date"] == fri_filing
    assert fri_row["dtd_flag"] == "VALID"

    unmatched_row = attached.row(2, named=True)
    assert unmatched_row["_period_available_at"] == sat_filing
    assert unmatched_row["merton_effective_trade_date"] is None
    assert unmatched_row["merton_dtd"] is None

    empty_attached = attach_merton_dtd_to_periods(
        periods.head(0),
        prices,
        as_of=date(2024, 5, 10),
    )
    assert "merton_effective_trade_date" in empty_attached.columns
    assert empty_attached.schema["merton_effective_trade_date"] == pl.Date


def test_build_distress_targets_uses_effective_origin_for_weekend_merton_filings() -> (
    None
):
    """Mode B targets anchor active state, onset window, horizon, and as_of cutoff to effective origin."""
    sat_filing = date(2024, 4, 27)
    mon_trade = date(2024, 4, 29)

    periods = pl.DataFrame(
        [
            _target_period_row(
                "WKND",
                avail=sat_filing,
                merton_effective_trade_date=mon_trade,
            ),
        ]
    )
    reg_events = pl.DataFrame(
        {
            "issuer_id": ["WKND"],
            "event_date": [mon_trade],
            "effective_from": [mon_trade],
            "resolution_date": [None],
            "event_type": ["CONTROL"],
            "event_stage": ["FIRST_ENTRY"],
        },
        schema={
            "issuer_id": pl.String,
            "event_date": pl.Date,
            "effective_from": pl.Date,
            "resolution_date": pl.Date,
            "event_type": pl.String,
            "event_stage": pl.String,
        },
    )

    labeled = build_distress_targets(
        periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2025, 5, 1),
        regulatory_events=reg_events,
    )
    assert labeled.height == 1
    assert "_effective_origin" not in labeled.columns
    row = labeled.row(0, named=True)
    assert row["_period_available_at"] == sat_filing
    assert row["already_distressed_at_t"] is True
    assert row["distress_target"] == 0
    assert row["label_available_at"] == mon_trade + timedelta(days=365)

    # Horizon completeness: 2024-04-29 + 365d = 2025-04-29 > 2025-04-27 (not complete yet)
    incomplete = build_distress_targets(
        periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2025, 4, 27),
        regulatory_events=reg_events,
    )
    assert incomplete.height == 1
    assert incomplete.row(0, named=True)["distress_target"] is None
    assert incomplete.row(0, named=True)["label_available_at"] is None

    # PIT cutoff on Sunday 2024-04-28 excludes Monday 2024-04-29 Merton-aligned row,
    # while preserving an unmatched control row whose _period_available_at <= 2024-04-28.
    mixed = pl.DataFrame(
        [
            _target_period_row(
                "WKND",
                avail=sat_filing,
                merton_effective_trade_date=mon_trade,
            ),
            _target_period_row(
                "CTRL_NULL",
                avail=sat_filing,
                merton_effective_trade_date=None,
            ),
        ]
    )
    excluded = build_distress_targets(
        mixed,
        mode="REGULATORY_DISTRESS",
        as_of=date(2024, 4, 28),
        regulatory_events=reg_events,
    )
    assert excluded["issuer_id"].to_list() == ["CTRL_NULL"]

    only_weekend_excluded = build_distress_targets(
        periods,
        mode="REGULATORY_DISTRESS",
        as_of=date(2024, 4, 28),
        regulatory_events=reg_events,
    )
    assert only_weekend_excluded.height == 0


def test_build_distress_targets_mode_a_respects_merton_effective_trade_date_as_of() -> (
    None
):
    """Mode A (FUNDAMENTAL_DISTRESS) uses unified _effective_origin <= as_of PIT cutoff."""
    sat_filing = date(2024, 4, 27)
    mon_trade = date(2024, 4, 29)
    fri_filing = date(2024, 4, 26)

    mixed = pl.DataFrame(
        [
            _target_period_row(
                "WKND",
                avail=sat_filing,
                merton_effective_trade_date=mon_trade,
            ),
            _target_period_row(
                "CTRL_NULL",
                avail=sat_filing,
                merton_effective_trade_date=None,
            ),
            _target_period_row(
                "FRI",
                avail=fri_filing,
                merton_effective_trade_date=fri_filing,
            ),
        ]
    )

    at_sunday = build_distress_targets(
        mixed,
        mode="FUNDAMENTAL_DISTRESS",
        as_of=date(2024, 4, 28),
    )
    assert "_effective_origin" not in at_sunday.columns
    assert sorted(at_sunday["issuer_id"].to_list()) == ["CTRL_NULL", "FRI"]

    at_monday = build_distress_targets(
        mixed,
        mode="FUNDAMENTAL_DISTRESS",
        as_of=date(2024, 4, 29),
    )
    assert sorted(at_monday["issuer_id"].to_list()) == ["CTRL_NULL", "FRI", "WKND"]

    only_wknd = build_distress_targets(
        mixed.filter(pl.col("issuer_id") == "WKND"),
        mode="FUNDAMENTAL_DISTRESS",
        as_of=date(2024, 4, 28),
    )
    assert only_wknd.height == 0
    assert "distress_target" in only_wknd.columns


def test_purged_splits_block_saturday_dec31_filing_with_monday_jan2_merton_price() -> (
    None
):
    """Both purged_two_way_split and purged_walk_forward_split enforce effective feature time."""
    test_start = date(2023, 1, 1)
    leaky = pl.DataFrame(
        {
            "issuer_id": ["LEAKY"],
            "period_end_date": [date(2022, 9, 30)],
            "_period_available_at": [date(2022, 12, 31)],
            "merton_effective_trade_date": [date(2023, 1, 3)],
            "label_available_at": [date(2022, 12, 31)],
            "distress_target": [0],
        },
        schema={
            "issuer_id": pl.String,
            "period_end_date": pl.Date,
            "_period_available_at": pl.Date,
            "merton_effective_trade_date": pl.Date,
            "label_available_at": pl.Date,
            "distress_target": pl.Int8,
        },
    )
    control = pl.DataFrame(
        {
            "issuer_id": ["CTRL"],
            "period_end_date": [date(2022, 9, 30)],
            "_period_available_at": [date(2022, 12, 30)],
            "merton_effective_trade_date": [date(2022, 12, 30)],
            "label_available_at": [date(2022, 12, 30)],
            "distress_target": [1],
        },
        schema=leaky.schema,
    )

    assert purged_two_way_split(leaky, test_start=test_start)["train"].height == 0
    assert (
        purged_walk_forward_split(
            leaky,
            validation_start=test_start,
            test_start=date(2024, 1, 1),
        )["train"].height
        == 0
    )
    assert (
        purged_walk_forward_split(
            leaky,
            validation_start=date(2022, 1, 1),
            test_start=test_start,
        )["validation"].height
        == 0
    )

    two_way_ctrl = purged_two_way_split(
        pl.concat([leaky, control]), test_start=test_start
    )
    assert two_way_ctrl["train"]["issuer_id"].to_list() == ["CTRL"]

    wf_ctrl = purged_walk_forward_split(
        pl.concat([leaky, control]),
        validation_start=test_start,
        test_start=date(2024, 1, 1),
    )
    assert wf_ctrl["train"]["issuer_id"].to_list() == ["CTRL"]


def test_weekend_filing_sector_z_parity_between_wf_and_serving() -> None:
    """sector_z_ebit_margin is bit-for-bit identical before vs after attach_merton_dtd_to_periods."""
    peers = [f"P{i:02d}" for i in range(10)]
    prices = _weekday_prices(peers, date(2023, 4, 1), date(2024, 5, 10))
    fri = date(2024, 4, 26)
    sat = date(2024, 4, 27)
    sun = date(2024, 4, 28)
    mon = date(2024, 4, 29)
    tue = date(2024, 4, 30)

    avail_schedule = [fri, fri, sat, sat, sat, sun, sun, mon, mon, tue]
    periods = pl.DataFrame(
        [
            _merton_period_row(
                issuer_id,
                avail=avail_dt,
                ebit_margin=0.05 + 0.03 * idx,
            )
            for idx, (issuer_id, avail_dt) in enumerate(
                zip(peers, avail_schedule, strict=True)
            )
        ]
    )

    serving_order = attach_merton_dtd_to_periods(
        attach_pit_sector_z_features(periods, mode="PIT_REGIME_SYMMETRIC"),
        prices,
        as_of=date(2024, 5, 10),
    ).sort("issuer_id")

    wf_order = attach_pit_sector_z_features(
        attach_merton_dtd_to_periods(periods, prices, as_of=date(2024, 5, 10)),
        mode="PIT_REGIME_SYMMETRIC",
    ).sort("issuer_id")

    assert (
        serving_order["_period_available_at"].to_list()
        == wf_order["_period_available_at"].to_list()
    )
    sat_rows = wf_order.filter(pl.col("_period_available_at") == sat)
    assert sat_rows["merton_effective_trade_date"].to_list() == [mon] * sat_rows.height

    diffs = [
        abs(a - b)
        for a, b in zip(
            serving_order["sector_z_ebit_margin"].to_list(),
            wf_order["sector_z_ebit_margin"].to_list(),
            strict=True,
        )
        if a is not None and b is not None
    ]
    assert len(diffs) == len(peers)
    assert max(diffs) == 0.0
    assert serving_order["sector_z_ebit_margin"].to_list() == (
        wf_order["sector_z_ebit_margin"].to_list()
    )

    # Non-vacuity: Saturday cohort must NOT include Sunday/Monday peers (so Sat z != shifted-to-Mon z).
    shifted_to_mon = periods.with_columns(
        pl.when(pl.col("_period_available_at").is_in([sat, sun]))
        .then(pl.lit(mon))
        .otherwise(pl.col("_period_available_at"))
        .alias("_period_available_at")
    )
    shifted_z = attach_pit_sector_z_features(
        shifted_to_mon, mode="PIT_REGIME_SYMMETRIC"
    ).sort("issuer_id")
    sat_mask = wf_order["_period_available_at"] == sat
    assert (
        wf_order.filter(sat_mask)["sector_z_ebit_margin"].to_list()
        != shifted_z.filter(sat_mask)["sector_z_ebit_margin"].to_list()
    )


def test_effective_feature_available_at_expr_contract() -> None:
    """effective_feature_available_at_expr returns max(_period_available_at, merton_effective_trade_date) cleanly."""
    from finintel.ml.supervised.target import effective_feature_available_at_expr

    df = pl.DataFrame(
        {
            "_period_available_at": [
                date(2024, 4, 27),
                date(2024, 4, 26),
                date(2024, 4, 27),
            ],
            "merton_effective_trade_date": [
                date(2024, 4, 29),
                date(2024, 4, 26),
                None,
            ],
        },
        schema={
            "_period_available_at": pl.Date,
            "merton_effective_trade_date": pl.Date,
        },
    )
    out = df.select(effective_feature_available_at_expr(df.columns).alias("eff"))[
        "eff"
    ].to_list()
    assert out == [date(2024, 4, 29), date(2024, 4, 26), date(2024, 4, 27)]

    df_no_merton = df.drop("merton_effective_trade_date")
    out_no_merton = df_no_merton.select(
        effective_feature_available_at_expr(df_no_merton.columns).alias("eff")
    )["eff"].to_list()
    assert out_no_merton == [
        date(2024, 4, 27),
        date(2024, 4, 26),
        date(2024, 4, 27),
    ]

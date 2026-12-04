"""Strict behavioral & PIT causality tests for Shumway/Campbell market & VN liquidity signals (Task T5.1)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from finintel.analytics.market_signals import (
    DEFAULT_STALENESS_TOLERANCE,
    MARKET_RETURN_CLIP_ABS,
    MARKET_SIGNAL_FEATURES,
    MAX_RETURN_GAP_DAYS,
    MIN_IDIO_VOL_SESSIONS,
    TRAILING_6M_CALENDAR_DAYS,
    TRAILING_1Y_CALENDAR_DAYS,
    attach_pit_market_signals,
    compute_market_signals_coverage_by_exchange,
    compute_pit_market_signals_series,
)
from finintel.analytics.merton_dtd import compute_merton_dtd_series
from finintel.exceptions import ContractViolationError


def _weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_prices(
    rows: Sequence[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ],
) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "issuer_id": [r[0] for r in rows],
            "ticker": [r[1] for r in rows],
            "trade_date": [r[2] for r in rows],
            "close_raw": [r[3] for r in rows],
            "close_adj": [r[4] for r in rows],
            "volume": [r[5] for r in rows],
            "shares_outstanding_market": [r[6] for r in rows],
            "source_provider": ["vietcap_iq"] * len(rows),
        },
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


def _sample_std_ddof1(values: Sequence[float]) -> float:
    n = len(values)
    assert n >= 2
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1)
    return math.sqrt(var)


def test_market_signals_strictly_exclude_post_availability_prices() -> None:
    """Crash (-50% price, zero volume, -80% mcap) at a_t+1 or Monday must leave a_t signals bit-for-bit identical."""
    # Build 280 weekday sessions ending on Friday 2025-04-25 + Monday 2025-04-28 + Tuesday 2025-04-29.
    base_days = _weekdays(date(2024, 3, 25), 285)
    # Pick a Friday well after >= 252 sessions so all 5 features are populated and non-trivial.
    fri = next(d for d in reversed(base_days[:-3]) if d.weekday() == 4)
    sat = fri + timedelta(days=1)
    mon = fri + timedelta(days=3)
    tue = fri + timedelta(days=4)
    clean_days = [d for d in base_days if d <= fri]

    clean_rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    for idx, d in enumerate(clean_days):
        # 3 issuers with distinct drifts, oscillations, zero-volume ratios, and market caps.
        p_a = 20_000.0 * (1.0 + 0.0008 * idx + 0.015 * math.sin(idx * 0.4))
        p_b = 30_000.0 * (1.0 + 0.0003 * idx + 0.010 * math.cos(idx * 0.3))
        p_c = 10_000.0 * (1.0 - 0.0002 * idx + 0.020 * math.sin(idx * 0.7))
        vol_a = 0.0 if idx % 5 == 0 else 100_000.0
        clean_rows.append(("AAA", "AAA", d, p_a, p_a, vol_a, 100_000_000.0))
        clean_rows.append(("BBB", "BBB", d, p_b, p_b, 200_000.0, 200_000_000.0))
        clean_rows.append(("CCC", "CCC", d, p_c, p_c, 50_000.0, 50_000_000.0))

    crash_rows = list(clean_rows)
    # Inject extreme post-availability crash on Monday (a_t_fri + 3d / a_t_sat + 2d) and Tuesday.
    last_a = clean_rows[-3][4]
    last_b = clean_rows[-2][4]
    last_c = clean_rows[-1][4]
    assert last_a is not None and last_b is not None and last_c is not None
    for post_day, factor in ((mon, 0.50), (tue, 0.30)):
        crash_rows.append(
            (
                "AAA",
                "AAA",
                post_day,
                last_a * factor,
                last_a * factor,
                0.0,
                10_000_000.0,
            )
        )
        crash_rows.append(
            (
                "BBB",
                "BBB",
                post_day,
                last_b * 1.10,
                last_b * 1.10,
                300_000.0,
                250_000_000.0,
            )
        )
        crash_rows.append(
            (
                "CCC",
                "CCC",
                post_day,
                last_c * 1.05,
                last_c * 1.05,
                80_000.0,
                80_000_000.0,
            )
        )

    px_clean = _make_prices(clean_rows)
    px_crash = _make_prices(crash_rows)

    periods = pl.DataFrame(
        {
            "issuer_id": ["AAA", "AAA", "BBB"],
            "period_end_date": [
                date(2025, 3, 31),
                date(2025, 3, 31),
                date(2025, 3, 31),
            ],
            "_period_available_at": [fri, sat, fri],
        }
    )

    out_clean = attach_pit_market_signals(periods, px_clean)
    out_crash_no_asof = attach_pit_market_signals(periods, px_crash)
    out_crash_future_asof = attach_pit_market_signals(
        periods, px_crash, as_of=tue + timedelta(days=5)
    )

    # 1. All 5 signals must be populated and strictly bit-for-bit identical despite the post-a_t crash.
    for col in MARKET_SIGNAL_FEATURES:
        assert out_clean[col].null_count() == 0, f"{col} unexpectedly null"
    assert_frame_equal(out_clean, out_crash_no_asof)
    assert_frame_equal(out_clean, out_crash_future_asof)

    # 2. _period_available_at must NEVER be mutated; Saturday must snap backward to Friday (identical to Friday).
    assert out_crash_no_asof["_period_available_at"].to_list() == [fri, sat, fri]
    row_fri = out_crash_no_asof.row(0, named=True)
    row_sat = out_crash_no_asof.row(1, named=True)
    for col in MARKET_SIGNAL_FEATURES:
        assert row_sat[col] == row_fri[col]

    # 3. Non-vacuous check: a period available ON Monday DOES observe the Monday crash.
    mon_period = pl.DataFrame(
        {
            "issuer_id": ["AAA"],
            "period_end_date": [date(2025, 3, 31)],
            "_period_available_at": [mon],
        }
    )
    row_mon = attach_pit_market_signals(mon_period, px_crash).row(0, named=True)
    assert row_mon["drawdown_from_52w_high"] > row_fri["drawdown_from_52w_high"] + 0.30
    assert row_mon["excess_return_12m"] < row_fri["excess_return_12m"] - 0.30
    assert (
        row_mon["idiosyncratic_volatility_1y"] > row_fri["idiosyncratic_volatility_1y"]
    )
    assert row_mon["relative_market_cap_pct"] < row_fri["relative_market_cap_pct"]


def test_market_signals_handles_zero_volume_and_sparse_history() -> None:
    """Verify exact mathematical formulas, 60-session idio-vol threshold, split-safe drawdown, zero-vol ratio, and mcap rank."""
    assert MARKET_SIGNAL_FEATURES == (
        "excess_return_12m",
        "idiosyncratic_volatility_1y",
        "drawdown_from_52w_high",
        "zero_volume_day_ratio_6m",
        "relative_market_cap_pct",
    )
    assert MIN_IDIO_VOL_SESSIONS == 60
    assert MAX_RETURN_GAP_DAYS == 15
    assert MARKET_RETURN_CLIP_ABS == 0.50
    assert DEFAULT_STALENESS_TOLERANCE == "30d"
    assert TRAILING_1Y_CALENDAR_DAYS == 365
    assert TRAILING_6M_CALENDAR_DAYS == 180

    # --- A. Sparse history (<60 vs >=60 valid return sessions) & exact hand-calculated formulas ---
    # Use 200 calendar-spaced trading days (every 2 days -> span = 398d > 365d, or weekdays).
    days = _weekdays(date(2024, 1, 2), 200)
    rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []

    # Stock S1 (sparse, 61 days starting at days[139] -> 60 return pairs on last day, 59 on second-to-last day)
    # Stock M1, M2, M3: 3 benchmark issuers present across all 200 weekdays so daily market median is exact.
    m1_px = 10_000.0
    m2_px = 20_000.0
    m3_px = 30_000.0
    mkt_rets_by_date: dict[date, float] = {}
    m1_series: dict[date, float] = {}

    for i, d in enumerate(days):
        if i > 0:
            # M1: +0.2% daily, M2: +0.5% daily (median!), M3: +1.0% daily (even day) / +0.8% (odd day)
            # Wait: median of {0.002, 0.005, 0.010} is ALWAYS 0.005!
            m1_px *= 1.002
            m2_px *= 1.005
            m3_px *= 1.010 if i % 2 == 0 else 1.008
            mkt_rets_by_date[d] = 0.005
        else:
            mkt_rets_by_date[d] = 0.0
        m1_series[d] = m1_px
        # M1 has 2-for-1 split in close_raw at i == 100 (close_adj unaffected!) -> drawdown must stay 0.0!
        m1_raw = m1_px / 2.0 if i >= 100 else m1_px
        # M1 shares = 100M (smallest mcap), M2 shares = 100M (middle), M3 shares = 100M (largest)
        rows.append(("M1", "M1", d, m1_raw, m1_px, 100_000.0, 100_000_000.0))
        rows.append(("M2", "M2", d, m2_px, m2_px, 100_000.0, 100_000_000.0))
        rows.append(("M3", "M3", d, m3_px, m3_px, 100_000.0, 100_000_000.0))

    # Add an outlier issuer with +80% daily jump (> MARKET_RETURN_CLIP_ABS=0.50) and zero-vol day
    # to confirm it does NOT distort the market median return.
    for i, d in enumerate(days):
        px_out = 10_000.0 * (1.8**i if i < 5 else 1.0)
        rows.append(("OUT", "OUT", d, px_out, px_out, 50_000.0, None))

    # Add Stock Z50: 1 stale observation >180d ago (outside 6m window) plus exactly 60
    # trading sessions inside the last 180d (30 zero-volume, 30 positive-volume -> exact 0.5).
    # Also test 50% drawdown from 52w peak on last day!
    # First day is 61st-from-end (within 180d? Wait: 60 weekdays ~ 84 calendar days), so put
    # 60 sessions in z50_days[1:] and put z50_days[0] at days[-1] - 190d (outside 180d, > 15d gap).
    # Wait: z50_days needs 60 valid consecutive return pairs! With 61 consecutive weekdays (span ~84d):
    # put 30 with vol==0 and 30 with vol>0 on k=1..60, and add 1 more row at k=0? Wait: 61 rows
    # in 180d cannot have exact 0.5 ratio (30.5/61)! So use 62 consecutive weekdays (k=0..61 ->
    # 61 valid return pairs on last day, 59 on k=59, 60 on k=60, and 31 zero-vol / 31 pos-vol = 0.5!).
    z50_days = days[
        -62:
    ]  # 62 weekdays (~85 calendar days < 180d): 59 pairs at k=59, 60 pairs at k=60, 61 at k=61
    z50_prices: list[float] = []
    px_z = 100.0
    for k, d in enumerate(z50_days):
        if k == 0:
            px_z = 100.0
        elif k < 61:
            # Alternate +2% / -1% so excess return std is strictly positive and hand-verifiable
            px_z *= 1.02 if k % 2 == 1 else 0.99
        else:
            # Final day (k=61): drop to exactly 50% of the running 52w peak!
            peak = max(z50_prices)
            px_z = 0.50 * peak
        z50_prices.append(px_z)
        # 31 zero-volume sessions (k=0..30) and 31 positive-volume sessions (k=31..61) -> exact 31/62 = 0.5!
        vol_z = 0.0 if k <= 30 else 5_000.0
        rows.append(("Z50", "Z50", d, px_z, px_z, vol_z, None))

    # Also add an older zero-volume row for Z50 strictly > 180d before z50_days[-1] (outside 6m window)
    # to verify old rows do NOT contaminate zero_volume_day_ratio_6m (and gap > 15d creates no return).
    old_z50_date = z50_days[-1] - timedelta(days=200)
    rows.append(("Z50", "Z50", old_z50_date, 80.0, 80.0, 0.0, None))

    # Add a single-issuer isolated date (earlier than all others) to verify singleton relative_market_cap_pct == 50.0.
    singleton_date = date(2023, 12, 1)
    rows.append(
        ("SOLO", "SOLO", singleton_date, 15_000.0, 15_000.0, 10_000.0, 50_000_000.0)
    )

    px = _make_prices(rows)
    series = compute_pit_market_signals_series(px)

    # 1. Verify Z50 at k=59 (59 valid return sessions < 60) -> idio_vol MUST be None;
    #    at k=60 (60 valid sessions) and k=61 (61 valid sessions) -> exact hand-calc!
    z50_ser = series.filter(
        (pl.col("issuer_id") == "Z50") & (pl.col("trade_date") >= z50_days[0])
    ).sort("trade_date")
    assert z50_ser.height == 62
    row_59 = z50_ser.row(59, named=True)
    row_60 = z50_ser.row(60, named=True)
    row_61 = z50_ser.row(61, named=True)
    assert row_59["idiosyncratic_volatility_1y"] is None
    assert row_60["idiosyncratic_volatility_1y"] is not None
    assert row_61["idiosyncratic_volatility_1y"] is not None

    # Exact hand-calculated idiosyncratic volatility on Z50 at k=60 (60 pairs: k=1..60):
    expected_e: list[float] = []
    for k in range(1, 61):
        d_k = z50_days[k]
        i_global = days.index(d_k)
        r_m1 = 0.002
        r_m2 = 0.005
        r_m3 = 0.010 if i_global % 2 == 0 else 0.008
        r_out = 0.0
        r_z = z50_prices[k] / z50_prices[k - 1] - 1.0
        pool = [r_m1, r_m2, r_m3, r_out]
        if k > 30 and abs(r_z) <= 0.50:
            pool.append(r_z)
        pool.sort()
        mid = len(pool) // 2
        r_mkt = pool[mid] if len(pool) % 2 == 1 else 0.5 * (pool[mid - 1] + pool[mid])
        expected_e.append(r_z - r_mkt)
    expected_idio = math.sqrt(252.0) * _sample_std_ddof1(expected_e)
    assert row_60["idiosyncratic_volatility_1y"] == pytest.approx(
        expected_idio, rel=1e-9, abs=1e-12
    )

    # 2. Exact zero_volume_day_ratio_6m == 0.5 on row_61 (old row at -200d excluded from 180d window!).
    assert row_61["zero_volume_day_ratio_6m"] == pytest.approx(0.5, abs=1e-12)

    # 3. Exact 50% drawdown from 52w peak on Z50 (row_61), and split-safe 0.0 drawdown on M1 (despite 2-for-1 split in close_raw!).
    assert row_61["drawdown_from_52w_high"] == pytest.approx(0.5, abs=1e-12)
    m1_last = series.filter(
        (pl.col("issuer_id") == "M1") & (pl.col("trade_date") == days[-1])
    ).row(0, named=True)
    assert m1_last["drawdown_from_52w_high"] == pytest.approx(0.0, abs=1e-12)

    # 4. Short-listed Z50 span (using z50_days only, or even with old_z50_date check k=60 span vs <60):
    # Wait: with old_z50_date at -200d (total 63 valid price rows spanning 200d >= 180d and >= 60 sessions!),
    # test a genuinely newly-listed stock NEW2M with 40 sessions (~55 calendar days < 180d) -> excess_return_12m MUST be None!
    assert (
        row_61["excess_return_12m"] is not None
    )  # span=200d >= 180d and 63 >= 60 valid prices!
    new_rows = [
        (
            "NEW2M",
            "NEW2M",
            d,
            10_000.0 + k * 10.0,
            10_000.0 + k * 10.0,
            1000.0,
            10_000_000.0,
        )
        for k, d in enumerate(days[-40:])
    ]
    new_ser = compute_pit_market_signals_series(_make_prices(new_rows)).sort(
        "trade_date"
    )
    assert new_ser.row(-1, named=True)["excess_return_12m"] is None
    assert new_ser.row(-1, named=True)["idiosyncratic_volatility_1y"] is None

    # 5. M1 has full 200 weekdays (~278 calendar days >= 180d and 200 >= 60 sessions) -> exact hand-calc excess_return_12m!
    # Reconstruct exact cumulative mkt_idx from days[0] to days[-1]
    mkt_idx = 1.0
    base_date = next(d for d in days if d >= days[-1] - timedelta(days=365))
    assert base_date == days[0]
    base_mkt_idx = 1.0
    for i in range(1, len(days)):
        d_i = days[i]
        r_m1 = 0.002
        r_m2 = 0.005
        r_m3 = 0.010 if i % 2 == 0 else 0.008
        pool = [r_m1, r_m2, r_m3]
        if i >= 5:
            # OUT return: at i=5, 1.0 / (1.8**4) - 1 = -0.9047 (|r| > 0.50 -> clipped out!)
            # for i >= 6, OUT return is 0.0
            if i >= 6:
                pool.append(0.0)
        # Check if Z50 has positive-vol valid return on d_i
        if d_i in z50_days:
            k_z = z50_days.index(d_i)
            if k_z > 30:
                r_z = z50_prices[k_z] / z50_prices[k_z - 1] - 1.0
                if abs(r_z) <= 0.50:
                    pool.append(r_z)
        pool.sort()
        mid = len(pool) // 2
        r_mkt = pool[mid] if len(pool) % 2 == 1 else 0.5 * (pool[mid - 1] + pool[mid])
        mkt_idx *= 1.0 + r_mkt
    expected_m1_ret = m1_series[days[-1]] / m1_series[base_date] - 1.0
    expected_mkt_ret = mkt_idx / base_mkt_idx - 1.0
    assert m1_last["excess_return_12m"] == pytest.approx(
        expected_m1_ret - expected_mkt_ret, rel=1e-9, abs=1e-12
    )

    # 6. Cross-sectional relative_market_cap_pct: M1 < M2 < M3 -> 0.0, 50.0, 100.0; Z50 null shares -> None; SOLO -> 50.0.
    day_last = series.filter(pl.col("trade_date") == days[-1])
    mcap_map = {
        r["issuer_id"]: r["relative_market_cap_pct"] for r in day_last.to_dicts()
    }
    assert mcap_map["M1"] == pytest.approx(0.0, abs=1e-12)
    assert mcap_map["M2"] == pytest.approx(50.0, abs=1e-12)
    assert mcap_map["M3"] == pytest.approx(100.0, abs=1e-12)
    assert mcap_map["Z50"] is None
    assert mcap_map["OUT"] is None

    solo_row = series.filter(pl.col("issuer_id") == "SOLO").row(0, named=True)
    assert solo_row["relative_market_cap_pct"] == pytest.approx(50.0, abs=1e-12)


def test_market_signals_edge_cases_and_fail_closed() -> None:
    """Verify empty inputs, fail-closed target guard, staleness tolerance, NaN/inf sanitization, idempotency, and row order."""
    days = _weekdays(date(2024, 1, 2), 200)
    px = _make_prices(
        [
            (
                "AAA",
                "AAA",
                d,
                10_000.0 + i * 10.0,
                10_000.0 + i * 10.0,
                1000.0,
                10_000_000.0,
            )
            for i, d in enumerate(days)
        ]
        + [
            (
                "BBB",
                "BBB",
                d,
                20_000.0 + i * 20.0,
                20_000.0 + i * 20.0,
                2000.0,
                20_000_000.0,
            )
            for i, d in enumerate(days)
        ]
    )

    # 1. Fail-closed guard when distress_target already exists
    periods_with_target = pl.DataFrame(
        {
            "issuer_id": ["AAA"],
            "_period_available_at": [days[-1]],
            "distress_target": [0],
        }
    )
    with pytest.raises(ContractViolationError, match="build_distress_targets"):
        attach_pit_market_signals(periods_with_target, px)

    # 2. Empty periods -> preserves schema + adds 5 Float64 columns
    empty_periods = pl.DataFrame(
        schema={"issuer_id": pl.String, "_period_available_at": pl.Date}
    )
    res_empty_p = attach_pit_market_signals(empty_periods, px)
    assert res_empty_p.height == 0
    for col in MARKET_SIGNAL_FEATURES:
        assert res_empty_p.schema[col] == pl.Float64

    # 3. Empty market_prices -> preserves periods rows + adds 5 null Float64 columns
    periods_unsorted = pl.DataFrame(
        {
            "issuer_id": ["BBB", "AAA", "AAA"],
            "row_tag": ["first", "second", "third"],
            "_period_available_at": [days[-1], None, days[-10]],
        }
    )
    empty_px = _make_prices([])
    res_empty_px = attach_pit_market_signals(periods_unsorted, empty_px)
    assert res_empty_px.height == 3
    assert res_empty_px["row_tag"].to_list() == ["first", "second", "third"]
    for col in MARKET_SIGNAL_FEATURES:
        assert res_empty_px.schema[col] == pl.Float64
        assert res_empty_px[col].null_count() == 3

    # 4. Row-order preservation, null _period_available_at handling, and idempotent re-attachment
    attached_once = attach_pit_market_signals(periods_unsorted, px)
    assert attached_once["row_tag"].to_list() == ["first", "second", "third"]
    assert attached_once.height == 3
    row_null_avail = attached_once.row(1, named=True)
    for col in MARKET_SIGNAL_FEATURES:
        assert row_null_avail[col] is None
    assert attached_once.row(0, named=True)["relative_market_cap_pct"] == pytest.approx(
        100.0
    )
    attached_twice = attach_pit_market_signals(attached_once, px)
    assert_frame_equal(attached_once, attached_twice)

    # 5. Staleness beyond tolerance returns None; within tolerance returns non-null
    stale_periods = pl.DataFrame(
        {
            "issuer_id": ["AAA", "AAA"],
            "_period_available_at": [
                days[-1] + timedelta(days=20),  # within 30d tolerance
                days[-1] + timedelta(days=45),  # beyond 30d tolerance
            ],
        }
    )
    stale_out = attach_pit_market_signals(stale_periods, px, staleness_tolerance="30d")
    assert stale_out.row(0, named=True)["drawdown_from_52w_high"] is not None
    for col in MARKET_SIGNAL_FEATURES:
        assert stale_out.row(1, named=True)[col] is None

    # 6. Invalid NaN / +inf / -inf / zero / negative prices, volumes, shares fail closed via validate_market_prices,
    #    AND extreme valid finite values (causing float64 overflow in close_adj ratio or mcap product) NEVER emit NaN/inf!
    for bad_row in (
        ("BAD", "BAD", date(2024, 1, 2), float("nan"), 10_000.0, 100.0, 1_000_000.0),
        ("BAD", "BAD", date(2024, 1, 2), 10_000.0, float("inf"), 100.0, 1_000_000.0),
        ("BAD", "BAD", date(2024, 1, 2), 0.0, 10_000.0, 100.0, 1_000_000.0),
        ("BAD", "BAD", date(2024, 1, 2), 10_000.0, -10.0, 100.0, 1_000_000.0),
        ("BAD", "BAD", date(2024, 1, 2), 10_000.0, 10_000.0, -5.0, 1_000_000.0),
        ("BAD", "BAD", date(2024, 1, 2), 10_000.0, 10_000.0, 100.0, 0.0),
    ):
        with pytest.raises(ContractViolationError):
            compute_pit_market_signals_series(_make_prices([bad_row]))

    # Extreme finite inputs that overflow float64 division (close_adj_t / close_adj_{t-1} -> inf)
    # and multiplication (close_raw * shares -> inf), plus all-zero-volume fallback day:
    extreme_rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = [
        ("EXT", "EXT", date(2024, 1, 2), 1e200, 1e-200, 0.0, 1e200),
        ("EXT", "EXT", date(2024, 1, 3), 1e200, 1e200, 0.0, 1e200),
        ("EXT", "EXT", date(2024, 1, 4), 10_000.0, 10_000.0, 0.0, 1_000_000.0),
    ]
    extreme_out = compute_pit_market_signals_series(_make_prices(extreme_rows))
    for col in MARKET_SIGNAL_FEATURES:
        non_null = extreme_out.filter(pl.col(col).is_not_null())[col]
        assert non_null.is_nan().sum() == 0, f"{col} produced NaN"
        assert non_null.is_infinite().sum() == 0, f"{col} produced +/-inf"
    # Overflowed mcap (1e200 * 1e200 == inf) must become None, while finite singleton on 2024-01-04 is 50.0!
    assert (
        extreme_out.filter(pl.col("trade_date") == date(2024, 1, 2)).row(0, named=True)[
            "relative_market_cap_pct"
        ]
        is None
    )
    assert extreme_out.filter(pl.col("trade_date") == date(2024, 1, 4)).row(
        0, named=True
    )["relative_market_cap_pct"] == pytest.approx(50.0)


def test_merton_dtd_multithread_determinism() -> None:
    """Deferred D1 (T3.6): compute_merton_dtd_series must be bit-for-bit deterministic with duplicate-date disclosures."""
    days = _weekdays(date(2024, 1, 2), 230)
    px = _make_prices(
        [
            (
                "DET",
                "DET",
                d,
                20_000.0 * (1.0 + 0.001 * i + 0.01 * math.sin(i)),
                20_000.0 * (1.0 + 0.001 * i + 0.01 * math.sin(i)),
                100_000.0,
                100_000_000.0,
            )
            for i, d in enumerate(days)
        ]
    )
    # Create duplicate-date disclosures across both:
    # (a) identical (issuer_id, disclosure_available_at) with different period_end_date, AND
    # (b) Saturday + Sunday disclosures both mapping forward to the same Monday effective_trade_date.
    sat_disc = next(d for d in days[190:210] if d.weekday() == 4) + timedelta(days=1)
    sun_disc = sat_disc + timedelta(days=1)
    wide_dups = pl.DataFrame(
        {
            "issuer_id": ["DET", "DET", "DET", "DET"],
            "statement_scope": ["CONSOLIDATED"] * 4,
            "period_type": ["QUARTER"] * 4,
            "period_end_date": [
                date(2024, 6, 30),
                date(2024, 9, 30),
                date(2024, 6, 30),
                date(2024, 9, 30),
            ],
            "_period_available_at": [sat_disc, sat_disc, sun_disc, sun_disc],
            "BS_TOTAL_ASSETS": [2_000e9, 2_000e9, 2_000e9, 2_000e9],
            "BS_TOTAL_LIABILITIES": [800e9, 900e9, 850e9, 1_100e9],
            "BS_SHORT_TERM_BORROWINGS": [200e9, 300e9, 250e9, 500e9],
            "BS_LONG_TERM_BORROWINGS": [100e9, 200e9, 150e9, 400e9],
            "BS_CONVERTIBLE_BONDS": [0.0, 0.0, 0.0, 0.0],
            "estimated_shares_outstanding": [100_000_000.0] * 4,
        }
    )

    baseline = compute_merton_dtd_series(px, wide_dups)
    for _ in range(10):
        repeated = compute_merton_dtd_series(px, wide_dups)
        assert_frame_equal(baseline, repeated)

    # Confirm the deterministic latest sorted row (period_end_date=2024-09-30, sun_disc, ST=500e9, LT=400e9 -> F=700e9) won!
    post_mon = baseline.filter(pl.col("trade_date") > sun_disc)
    assert post_mon.height > 5
    assert post_mon["default_point_vnd"].drop_nulls().unique().to_list() == [700e9]

    # Also verify long financial_facts path with duplicate (issuer_id, period_end_date, _disc, metric_id) rows
    long_rows: list[dict[str, Any]] = []
    for rev_no, st_val in ((1, 100e9), (2, 450e9), (0, 50e9)):
        for metric_id, val in (
            ("BS_TOTAL_ASSETS", 2_000e9),
            ("BS_TOTAL_LIABILITIES", 900e9),
            ("BS_SHORT_TERM_BORROWINGS", st_val),
            ("BS_LONG_TERM_BORROWINGS", 200e9),
            ("BS_CONVERTIBLE_BONDS", 0.0),
        ):
            long_rows.append(
                {
                    "issuer_id": "DET",
                    "statement_scope": "CONSOLIDATED",
                    "period_type": "QUARTER",
                    "period_end_date": date(2024, 9, 30),
                    "published_at_basis": "EXACT_FILING",
                    "published_at": sat_disc,
                    "effective_available_at": sat_disc,
                    "source_provider": "fhsc",
                    "revision_no": rev_no,
                    "filing_id": f"f_{rev_no}",
                    "metric_id": metric_id,
                    "value": val,
                }
            )
    long_facts = pl.DataFrame(long_rows)
    long_base = compute_merton_dtd_series(px, long_facts)
    for _ in range(10):
        assert_frame_equal(long_base, compute_merton_dtd_series(px, long_facts))
    long_post = long_base.filter(pl.col("trade_date") > sat_disc)
    # Highest revision_no=2 has ST=450e9, LT=200e9 -> F = 450e9 + 0.5*200e9 = 550e9
    assert long_post["default_point_vnd"].drop_nulls().unique().to_list() == [550e9]


def test_shumway_market_ablation_end_to_end_pit_split_and_coverage() -> None:
    """Verify 31-feature SHUMWAY_MARKET_ABLATION_FEATURES, B-06 PIT splitting, XGBoost fit, and exchange coverage."""
    from finintel.ml.supervised.temporal_split import (
        TEST_FEATURE_CUTOFF_DELAY_DAYS,
        build_pit_two_way_split,
    )
    from finintel.ml.supervised.train import (
        BASE_FEATURES,
        MERTON_ABLATION_FEATURES,
        SECTOR_ADJUSTED_FEATURES,
        SHUMWAY_MARKET_ABLATION_FEATURES,
        _constraints,
        score_distress_model,
        train_distress_model,
    )
    from tests.real_financial import AS_OF, SOURCE, VN30_CORPORATES

    # 1. Verify feature contracts & monotone constraints (BASE / SECTOR_ADJUSTED untouched at 23!)
    assert len(BASE_FEATURES) == 23
    assert len(SECTOR_ADJUSTED_FEATURES) == 23
    assert len(MERTON_ABLATION_FEATURES) == 26
    assert SHUMWAY_MARKET_ABLATION_FEATURES == (
        *MERTON_ABLATION_FEATURES,
        *MARKET_SIGNAL_FEATURES,
    )
    assert len(SHUMWAY_MARKET_ABLATION_FEATURES) == 31
    cmap = dict(
        zip(
            SHUMWAY_MARKET_ABLATION_FEATURES,
            _constraints(SHUMWAY_MARKET_ABLATION_FEATURES),
            strict=True,
        )
    )
    assert cmap["excess_return_12m"] == -1
    assert cmap["idiosyncratic_volatility_1y"] == 1
    assert cmap["drawdown_from_52w_high"] == 1
    assert cmap["zero_volume_day_ratio_6m"] == 1
    assert cmap["relative_market_cap_pct"] == 0

    # 2. Real archived subset -> build_pit_two_way_split(..., market_prices=...) materializes all 5 signals
    #    at test_feature_cutoff with zero post-cutoff lookahead, and fits 31-feature XGBoost cleanly.
    tickers = (
        *VN30_CORPORATES,
        "HBC",
        "HVN",
        "PVX",
        "TTF",
        "HNG",
        "POM",
        "QBS",
        "DLG",
        "NVL",
        "SMC",
        "SJF",
        "ITA",
        "OGC",
        "HAG",
        "AAM",
        "AAT",
    )
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2017))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    reg_events = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    prices = (
        pl.scan_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("issuer_id").is_in(tickers))
        .collect()
    )

    test_start = date(2024, 1, 1)
    test_end = date(2025, 1, 1)
    test_cutoff = min(AS_OF, test_end + timedelta(days=TEST_FEATURE_CUTOFF_DELAY_DAYS))

    split_clean = build_pit_two_way_split(
        facts,
        issuers,
        test_start=test_start,
        test_end=test_end,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        market_prices=prices,
    )
    # Corrupt ALL market prices strictly AFTER test_cutoff -> test fold signals MUST remain bit-for-bit identical!
    prices_future_corrupted = prices.with_columns(
        pl.when(pl.col("trade_date") > test_cutoff)
        .then(pl.col("close_adj") * 0.05)
        .otherwise(pl.col("close_adj"))
        .alias("close_adj"),
        pl.when(pl.col("trade_date") > test_cutoff)
        .then(pl.lit(0.0))
        .otherwise(pl.col("volume"))
        .alias("volume"),
    )
    split_corrupted = build_pit_two_way_split(
        facts,
        issuers,
        test_start=test_start,
        test_end=test_end,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        market_prices=prices_future_corrupted,
    )
    for col in MARKET_SIGNAL_FEATURES:
        assert col in split_clean["train"].columns
        assert col in split_clean["test"].columns
    assert_frame_equal(
        split_clean["train"].select(
            "issuer_id", "period_end_date", *MARKET_SIGNAL_FEATURES
        ),
        split_corrupted["train"].select(
            "issuer_id", "period_end_date", *MARKET_SIGNAL_FEATURES
        ),
    )
    assert_frame_equal(
        split_clean["test"].select(
            "issuer_id", "period_end_date", *MARKET_SIGNAL_FEATURES
        ),
        split_corrupted["test"].select(
            "issuer_id", "period_end_date", *MARKET_SIGNAL_FEATURES
        ),
    )

    # Fit & score 31-feature SHUMWAY_MARKET_ABLATION_FEATURES model cleanly
    trained = train_distress_model(
        split_clean["train"],
        None,
        features=SHUMWAY_MARKET_ABLATION_FEATURES,
        min_unique_positive_issuers=2,
    )
    scored = score_distress_model(trained, split_clean["test"])
    assert scored.height == split_clean["test"].height
    assert scored["calibrated_distress_prob"].is_finite().all()

    # 3. Verify compute_market_signals_coverage_by_exchange emits exact HOSE / HNX / UPCOM / ALL rates
    syn_issuers = pl.DataFrame(
        {
            "issuer_id": ["H1", "H2", "N1", "U1", "U2"],
            "exchange": ["HOSE", "HOSE", "HNX", "UPCOM", "UPCOM"],
        }
    )
    syn_periods = pl.DataFrame(
        {
            "issuer_id": ["H1", "H2", "N1", "U1", "U2"],
            "excess_return_12m": [0.1, 0.2, None, 0.05, None],
            "idiosyncratic_volatility_1y": [0.3, 0.4, 0.2, None, None],
            "drawdown_from_52w_high": [0.1, 0.0, 0.5, 0.2, 0.3],
            "zero_volume_day_ratio_6m": [0.0, 0.1, 0.2, 0.8, 0.9],
            "relative_market_cap_pct": [90.0, 80.0, None, None, 10.0],
        },
        schema={
            "issuer_id": pl.String,
            **dict.fromkeys(MARKET_SIGNAL_FEATURES, pl.Float64),
        },
    )
    cov = compute_market_signals_coverage_by_exchange(syn_periods, syn_issuers)
    assert set(cov.keys()) == {"HOSE", "HNX", "UPCOM", "ALL"}
    assert cov["HOSE"]["rows"] == 2
    assert cov["HOSE"]["issuers"] == 2
    assert cov["HOSE"]["coverage"]["excess_return_12m"] == pytest.approx(1.0)
    assert cov["HNX"]["rows"] == 1
    assert cov["HNX"]["coverage"]["excess_return_12m"] == pytest.approx(0.0)
    assert cov["HNX"]["coverage"]["idiosyncratic_volatility_1y"] == pytest.approx(1.0)
    assert cov["UPCOM"]["rows"] == 2
    assert cov["UPCOM"]["coverage"]["excess_return_12m"] == pytest.approx(0.5)
    assert cov["UPCOM"]["coverage"]["idiosyncratic_volatility_1y"] == pytest.approx(0.0)
    assert cov["UPCOM"]["coverage"]["drawdown_from_52w_high"] == pytest.approx(1.0)
    assert cov["UPCOM"]["coverage"]["relative_market_cap_pct"] == pytest.approx(0.5)
    assert cov["ALL"]["rows"] == 5
    assert cov["ALL"]["issuers"] == 5
    assert cov["ALL"]["coverage"]["excess_return_12m"] == pytest.approx(3 / 5)
    assert cov["ALL"]["coverage"]["idiosyncratic_volatility_1y"] == pytest.approx(3 / 5)
    assert cov["ALL"]["coverage"]["drawdown_from_52w_high"] == pytest.approx(1.0)
    assert cov["ALL"]["coverage"]["zero_volume_day_ratio_6m"] == pytest.approx(1.0)
    assert cov["ALL"]["coverage"]["relative_market_cap_pct"] == pytest.approx(3 / 5)


def test_idiosyncratic_volatility_caps_at_252_most_recent_sessions_in_365d() -> None:
    """When > 252 valid return sessions occur inside 365 calendar days, cap to the 252 most recent."""
    # Construct 260 consecutive calendar days (every day, 260 <= 365d -> 259 return pairs in 365d).
    # Make days 1..7 have huge +25% / -20% swings (outside the 252 most recent sessions on the last day!),
    # and days 8..259 have tiny alternating +0.5% / -0.5% returns.
    start = date(2024, 1, 1)
    days = [start + timedelta(days=i) for i in range(260)]
    rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    px_a = 10_000.0
    px_b = 10_000.0
    px_c = 10_000.0
    rets_a: list[float] = []
    for i, d in enumerate(days):
        if i > 0:
            if i <= 7:
                r_a = 0.25 if i % 2 == 1 else -0.20
            else:
                r_a = 0.005 if i % 2 == 1 else -0.005
            px_a *= 1.0 + r_a
            rets_a.append(r_a)
            # Market benchmark stays flat (0.0 return for B and C -> median = 0.0)
        rows.append(("CAP", "CAP", d, px_a, px_a, 10_000.0, 10_000_000.0))
        rows.append(("MKT1", "MKT1", d, px_b, px_b, 10_000.0, 10_000_000.0))
        rows.append(("MKT2", "MKT2", d, px_c, px_c, 10_000_000.0, 10_000_000.0))

    series = compute_pit_market_signals_series(_make_prices(rows))
    last_cap = series.filter(
        (pl.col("issuer_id") == "CAP") & (pl.col("trade_date") == days[-1])
    ).row(0, named=True)
    # Exactly the last 252 returns (days 8..259, all ±0.005) — NOT the early ±20-25% swings!
    expected_252 = math.sqrt(252.0) * _sample_std_ddof1(rets_a[-252:])
    unclipped_259 = math.sqrt(252.0) * _sample_std_ddof1(rets_a)
    assert expected_252 < unclipped_259 * 0.5
    assert last_cap["idiosyncratic_volatility_1y"] == pytest.approx(
        expected_252, rel=1e-9, abs=1e-12
    )


def test_run_ml_eval_685_renders_market_signal_coverage_and_section15_shumway_rule() -> (
    None
):
    """Report renderer emits HOSE/HNX/UPCOM coverage table and only dedups legacy Merton-identical shumway_market."""
    import scripts.run_ml_eval_685 as eval_mod
    from finintel.ml.supervised.train import (
        MERTON_ABLATION_FEATURES,
        MODEL_VERSION,
        SHUMWAY_MARKET_ABLATION_FEATURES,
    )

    tiers_ok = [
        {
            "risk_tier": f"R{i}",
            "count": 100,
            "positive_count": i,
            "empirical_event_rate": 0.01 * i,
        }
        for i in range(1, 6)
    ]
    m_ok = {
        "roc_auc": 0.80,
        "pr_auc": 0.25,
        "brier_score": 0.02,
        "brier_skill_score": 0.05,
        "f2_score": 0.35,
        "recall_at_top_5_percent": 0.30,
        "recall_at_top_10_percent": 0.50,
    }
    models_ok = {
        m: dict(m_ok) for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    boot_ok = {
        m: {
            "point": dict(m_ok),
            "ci95": {
                "roc_auc": [0.70, 0.88],
                "pr_auc": [0.15, 0.35],
                "brier_skill_score": [0.01, 0.09],
                "f2_score": [0.25, 0.45],
            },
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    yr_sum = {
        m: {
            "roc_auc": {"mean": 0.80, "std": 0.02},
            "pr_auc": {"mean": 0.25, "std": 0.03},
        }
        for m in ("Baseline_1_AltmanZ", "Baseline_2_Logit", "XGBoost")
    }
    per_year = {
        "2024": {
            "oof_strategy": "PURGED_TEMPORAL_OOF",
            "best_n_estimators": 60,
            "platt_slope": 1.2,
            "train_rows": 2000,
            "train_positive_rows": 60,
            "train_unique_positive_issuers": 20,
            "train_models": models_ok,
            "test": {
                "common_sample_count": 500,
                "positive_count": 15,
                "unique_positive_issuers": 10,
                "unique_issuers": 200,
                "models": models_ok,
            },
            "true_unseen_issuers": {
                "common_sample_count": 400,
                "positive_count": 10,
                "unique_positive_issuers": 8,
                "models": models_ok,
            },
        }
    }
    wf_base: dict[str, Any] = {
        "evaluated_years": [2024],
        "skipped_years": [2021],
        "skipped_year_reasons": {"2021": "insufficient history"},
        "per_year": per_year,
        "yearly_summary_all_oos": yr_sum,
        "yearly_summary_true_unseen": yr_sum,
        "pooled_oos_cluster_bootstrap": boot_ok,
        "pooled_true_unseen_cluster_bootstrap": boot_ok,
        "pooled_oos_risk_tier_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
    }
    psi_ok = {
        "reference_rows": 100,
        "target_rows": 50,
        "mean_feature_psi": 0.05,
        "max_feature_psi": 0.12,
        "features_psi_gt_0_25": [],
        "mean_ref_missing_rate": 0.01,
        "mean_tgt_missing_rate": 0.01,
        "score_drift": {
            "score_psi": 0.02,
            "ref_r4_r5_share": 0.10,
            "tgt_r4_r5_share": 0.11,
            "r4_r5_share_delta": 0.01,
        },
    }
    summary: dict[str, Any] = {
        "run_id": "run_t51_test",
        "model_version": MODEL_VERSION,
        "code_commit_sha": "1966881",
        "generated_at": "2026-12-05T00:00:00+00:00",
        "as_of": "2026-11-22",
        "issuers_count": 685,
        "exchange_counts": {"HOSE": 280, "HNX": 110, "UPCOM": 295},
        "facts_raw_rows": 100000,
        "stub_harmonized_rows": 0,
        "qg1_clean_facts": 99000,
        "qg1_critical_issuers": 0,
        "qg1_critical_ratio": 0.0,
        "reg_events_count": 1902,
        "reg_positive_issuers": 255,
        "reg_provenance_complete": True,
        "industry_snapshot_backdated_count": 0,
        "onset_by_year": [],
        "walk_forward_exact": wf_base,
        "walk_forward_expanded": wf_base,
        "walk_forward_expanded_delay37": wf_base,
        "walk_forward_mode_a": wf_base,
        "walk_forward_merton_ablation": {
            **wf_base,
            "features": list(MERTON_ABLATION_FEATURES),
        },
        "walk_forward_t25_ablations": {
            "shumway_market": {
                **wf_base,
                "features": list(SHUMWAY_MARKET_ABLATION_FEATURES),
                "paired_delta_pr_auc_vs_base_xgb": {
                    "point": 0.012,
                    "ci95": [-0.005, 0.029],
                },
            }
        },
        "market_signals_coverage_by_exchange": {
            "HOSE": {
                "rows": 1000,
                "issuers": 280,
                "coverage": dict.fromkeys(MARKET_SIGNAL_FEATURES, 0.95),
            },
            "HNX": {
                "rows": 400,
                "issuers": 110,
                "coverage": dict.fromkeys(MARKET_SIGNAL_FEATURES, 0.85),
            },
            "UPCOM": {
                "rows": 600,
                "issuers": 295,
                "coverage": dict.fromkeys(MARKET_SIGNAL_FEATURES, 0.70),
            },
            "ALL": {
                "rows": 2000,
                "issuers": 685,
                "coverage": dict.fromkeys(MARKET_SIGNAL_FEATURES, 0.855),
            },
        },
        "production_oof_reliability": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "reliability_exact_2022_2025": {
            "tiers": tiers_ok,
            "is_monotone_non_decreasing": True,
        },
        "psi_exact": psi_ok,
        "psi_expanded": psi_ok,
        "case_studies": [],
        "publish_info": None,
    }
    md_31 = eval_mod.render_report_markdown(summary)
    assert "HOSE" in md_31 and "HNX" in md_31 and "UPCOM" in md_31
    assert "95.0%" in md_31 and "70.0%" in md_31
    assert "`excess_return_12m`" in md_31
    # Distinct 31-feature shumway_market MUST appear in Section 15 when it has skipped years
    assert "T2.5 `shumway_market`" in md_31

    # Legacy Merton-identical shumway_market (26 features) MUST still be deduped in Section 15
    summary_legacy = {
        **summary,
        "walk_forward_t25_ablations": {
            "shumway_market": {
                **wf_base,
                "features": list(MERTON_ABLATION_FEATURES),
            }
        },
    }
    md_legacy = eval_mod.render_report_markdown(summary_legacy)
    assert "T2.5 `shumway_market`" not in md_legacy


def test_market_signals_boundary_mutants_span_count_gap_zero_vol_and_ties() -> None:
    """Fix Round 1 (F4): kill boundary mutants for span/count AND, _mkt_ret_any fallback, 15d vs 16d gap, and tied mcap."""
    # 1. Independent span >= 180 & cnt < 60 -> None, AND span < 180 & cnt >= 60 -> None (kills & -> | mutant).
    # SPARSE_LONG: 30 dates spaced 8 days apart (span = 232d >= 180d, count = 30 < 60).
    sparse_long_days = [date(2024, 1, 2) + timedelta(days=8 * i) for i in range(30)]
    # DENSE_SHORT: 65 consecutive calendar days (span = 64d < 180d, count = 65 >= 60).
    dense_short_days = [date(2024, 6, 1) + timedelta(days=i) for i in range(65)]
    rows_sc: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    for i, d in enumerate(sparse_long_days):
        px = 10_000.0 * (1.0 + 0.01 * i)
        rows_sc.append(("SLONG", "SLONG", d, px, px, 10_000.0, 10_000_000.0))
    for i, d in enumerate(dense_short_days):
        px = 10_000.0 * (1.0 + 0.005 * i)
        rows_sc.append(("DSHORT", "DSHORT", d, px, px, 10_000.0, 10_000_000.0))
    ser_sc = compute_pit_market_signals_series(_make_prices(rows_sc))
    slong_last = (
        ser_sc.filter(pl.col("issuer_id") == "SLONG")
        .sort("trade_date")
        .row(-1, named=True)
    )
    dshort_last = (
        ser_sc.filter(pl.col("issuer_id") == "DSHORT")
        .sort("trade_date")
        .row(-1, named=True)
    )
    assert (sparse_long_days[-1] - sparse_long_days[0]).days >= 180
    assert len(sparse_long_days) < MIN_IDIO_VOL_SESSIONS
    assert slong_last["excess_return_12m"] is None
    assert (dense_short_days[-1] - dense_short_days[0]).days < 180
    assert len(dense_short_days) >= MIN_IDIO_VOL_SESSIONS
    assert dshort_last["excess_return_12m"] is None

    # 2. All-zero-volume days must hit _mkt_ret_any fallback (not 0.0):
    # All 3 issuers trade with volume == 0.0 and identical alternating +4% / -2% returns.
    # Under _mkt_ret_any fallback, r_mkt == r_i on every day so e_{i,t} == 0.0 and idio_vol == 0.0.
    # If _mkt_ret_any were dropped (r_mkt == 0.0), idio_vol would be ~sqrt(252)*0.03 > 0.45!
    zv_days = _weekdays(date(2024, 1, 2), 65)
    zv_rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    px_zv = 10_000.0
    for i, d in enumerate(zv_days):
        if i > 0:
            px_zv *= 1.04 if i % 2 == 1 else 0.98
        for iss_id in ("ZV1", "ZV2", "ZV3"):
            zv_rows.append((iss_id, iss_id, d, px_zv, px_zv, 0.0, 10_000_000.0))
    zv_ser = compute_pit_market_signals_series(_make_prices(zv_rows))
    zv1_last = (
        zv_ser.filter(pl.col("issuer_id") == "ZV1")
        .sort("trade_date")
        .row(-1, named=True)
    )
    assert zv1_last["idiosyncratic_volatility_1y"] == pytest.approx(0.0, abs=1e-12)
    assert zv1_last["zero_volume_day_ratio_6m"] == pytest.approx(1.0, abs=1e-12)

    # 3. Exact 15d vs 16d gap boundary (MAX_RETURN_GAP_DAYS = 15):
    # 60 consecutive weekdays give 59 return pairs; adding one more date at +15d gives 60 pairs (non-null idio_vol),
    # while adding one more date at +16d gives 59 pairs (idio_vol MUST be None!).
    gap_base = _weekdays(date(2024, 1, 2), 60)
    d_gap15 = gap_base[-1] + timedelta(days=15)
    d_gap16 = gap_base[-1] + timedelta(days=16)
    gap_rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    px_g15 = 10_000.0
    px_g16 = 10_000.0
    for i, d in enumerate(gap_base):
        if i > 0:
            step = 1.02 if i % 2 == 1 else 0.99
            px_g15 *= step
            px_g16 *= step
        gap_rows.append(("G15", "G15", d, px_g15, px_g15, 10_000.0, 10_000_000.0))
        gap_rows.append(("G16", "G16", d, px_g16, px_g16, 10_000.0, 10_000_000.0))
    gap_rows.append(
        ("G15", "G15", d_gap15, px_g15 * 1.01, px_g15 * 1.01, 10_000.0, 10_000_000.0)
    )
    gap_rows.append(
        ("G16", "G16", d_gap16, px_g16 * 1.01, px_g16 * 1.01, 10_000.0, 10_000_000.0)
    )
    gap_ser = compute_pit_market_signals_series(_make_prices(gap_rows))
    g15_last = gap_ser.filter(
        (pl.col("issuer_id") == "G15") & (pl.col("trade_date") == d_gap15)
    ).row(0, named=True)
    g16_last = gap_ser.filter(
        (pl.col("issuer_id") == "G16") & (pl.col("trade_date") == d_gap16)
    ).row(0, named=True)
    assert g15_last["idiosyncratic_volatility_1y"] is not None
    assert g16_last["idiosyncratic_volatility_1y"] is None

    # 4. Tied market_cap must yield exact 50.0 for both issuers (method="average", kills "ordinal"/"min"/"max").
    tie_date = date(2024, 5, 2)
    tie_px = _make_prices(
        [
            ("TIE_A", "TIE_A", tie_date, 10_000.0, 10_000.0, 5_000.0, 20_000_000.0),
            ("TIE_B", "TIE_B", tie_date, 20_000.0, 20_000.0, 5_000.0, 10_000_000.0),
        ]
    )
    tie_ser = compute_pit_market_signals_series(tie_px)
    tie_map = {r["issuer_id"]: r["relative_market_cap_pct"] for r in tie_ser.to_dicts()}
    assert tie_map["TIE_A"] == pytest.approx(50.0, abs=1e-12)
    assert tie_map["TIE_B"] == pytest.approx(50.0, abs=1e-12)


def test_merton_dtd_period_type_tiebreak_prefers_annual_in_both_row_orders() -> None:
    """Fix Round 1 (F2): on tied (issuer_id, disclosure_available_at, period_end_date), audited ANNUAL must deterministically win over QUARTER regardless of input row order."""
    days = _weekdays(date(2024, 1, 2), 230)
    disc_date = days[195]
    px = _make_prices(
        [
            (
                "TIEP",
                "TIEP",
                d,
                20_000.0 * (1.0 + 0.0005 * i + 0.01 * math.sin(i)),
                20_000.0 * (1.0 + 0.0005 * i + 0.01 * math.sin(i)),
                100_000.0,
                100_000_000.0,
            )
            for i, d in enumerate(days)
        ]
    )

    q_row = {
        "issuer_id": "TIEP",
        "statement_scope": "CONSOLIDATED",
        "period_type": "QUARTER",
        "period_end_date": date(2024, 12, 31),
        "_period_available_at": disc_date,
        "BS_TOTAL_ASSETS": 2_000e9,
        "BS_TOTAL_LIABILITIES": 800e9,
        "BS_SHORT_TERM_BORROWINGS": 150e9,
        "BS_LONG_TERM_BORROWINGS": 100e9,  # F = 200e9
        "BS_CONVERTIBLE_BONDS": 0.0,
        "estimated_shares_outstanding": 100_000_000.0,
    }
    a_row = {
        **q_row,
        "period_type": "ANNUAL",
        "BS_SHORT_TERM_BORROWINGS": 500e9,
        "BS_LONG_TERM_BORROWINGS": 200e9,  # F = 600e9
    }

    res_qa = compute_merton_dtd_series(px, pl.DataFrame([q_row, a_row]))
    res_aq = compute_merton_dtd_series(px, pl.DataFrame([a_row, q_row]))
    assert_frame_equal(res_qa, res_aq)

    post = res_qa.filter(pl.col("trade_date") >= disc_date)
    assert post.height > 10
    assert post["default_point_vnd"].drop_nulls().unique().to_list() == [600e9]

    # Also verify large multi-issuer interleaved wide frame (50 issuers x QUARTER/ANNUAL) is 100% deterministic.
    interleaved_wide: list[dict[str, Any]] = []
    interleaved_px_rows: list[
        tuple[str, str, date, float | None, float | None, float | None, float | None]
    ] = []
    short_days = _weekdays(date(2024, 1, 2), 205)
    d_ref = short_days[195]
    for idx in range(50):
        iss = f"ISS{idx:03d}"
        for k, d in enumerate(short_days):
            p = 15_000.0 * (1.0 + 0.0005 * k + 0.008 * math.sin(k + idx))
            interleaved_px_rows.append((iss, iss, d, p, p, 50_000.0, 50_000_000.0))
        qr = {**q_row, "issuer_id": iss, "_period_available_at": d_ref}
        ar = {**a_row, "issuer_id": iss, "_period_available_at": d_ref}
        if idx % 2 == 0:
            interleaved_wide.extend([qr, ar])
        else:
            interleaved_wide.extend([ar, qr])
    res_multi = compute_merton_dtd_series(
        _make_prices(interleaved_px_rows), pl.DataFrame(interleaved_wide)
    )
    post_multi = res_multi.filter(pl.col("trade_date") >= d_ref)
    assert post_multi["default_point_vnd"].drop_nulls().unique().to_list() == [600e9]


def test_temporal_split_precomputed_merton_only_weekend_parity() -> None:
    """Fix Round 1 (F1): precomputed Merton-only frame must match fresh weekend backward snap."""
    import finintel.ml.supervised.temporal_split as ts_mod
    from finintel.analytics.intermediates import prepare_periods
    from finintel.analytics.merton_dtd import attach_merton_dtd_to_periods
    from finintel.analytics.ratios import calculate_ratios
    from finintel.ml.classical_scores import add_classical_scores
    from tests.real_financial import AS_OF, SOURCE

    # Pick tickers known to include weekend/holiday filings in 2024 (e.g., HAG, HVN, FPT, VNM)
    tickers = ("FPT", "VNM", "HAG", "HVN", "HBC", "HPG")
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2022))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    reg_events = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    prices = (
        pl.scan_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("issuer_id").is_in(tickers))
        .collect()
    )

    # F1: Precompute Merton-only scored frame at AS_OF (advances weekend/holiday _period_available_at forward!)
    scored_as_of = add_classical_scores(
        calculate_ratios(
            prepare_periods(facts, issuers, as_of=AS_OF, include_ml_inputs=True)
        )
    )
    scored_merton_only = attach_merton_dtd_to_periods(
        scored_as_of, prices, financial_facts=facts, as_of=AS_OF
    )
    assert "merton_dtd" in scored_merton_only.columns
    assert not set(MARKET_SIGNAL_FEATURES).issubset(scored_merton_only.columns)

    fresh = ts_mod.build_pit_two_way_split(
        facts,
        issuers,
        test_start=date(2024, 1, 1),
        test_end=None,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        precomputed_as_of_scored=None,
        market_prices=prices,
    )
    with_pre = ts_mod.build_pit_two_way_split(
        facts,
        issuers,
        test_start=date(2024, 1, 1),
        test_end=None,
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        precomputed_as_of_scored=scored_merton_only,
        market_prices=prices,
    )
    key_and_sigs = ("issuer_id", "period_end_date", *MARKET_SIGNAL_FEATURES)
    assert_frame_equal(
        fresh["test"].select(*key_and_sigs).sort(["issuer_id", "period_end_date"]),
        with_pre["test"].select(*key_and_sigs).sort(["issuer_id", "period_end_date"]),
    )


def test_expanding_walk_forward_splits_skips_wasted_as_of_market_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fix Round 1 (F3): build_expanding_walk_forward_splits must not run a wasted as_of market/Merton pass."""
    import finintel.ml.supervised.temporal_split as ts_mod
    from tests.real_financial import AS_OF, SOURCE

    tickers = ("FPT", "VNM", "HAG", "HVN")
    facts = (
        pl.scan_parquet(
            SOURCE / "curated/financial_facts/ml03b_full/financial_facts.parquet"
        )
        .filter(pl.col("issuer_id").is_in(tickers) & (pl.col("fiscal_year") >= 2022))
        .collect()
    )
    issuers = pl.read_parquet(SOURCE / "curated/issuers.parquet").filter(
        pl.col("issuer_id").is_in(tickers)
    )
    reg_events = pl.read_parquet(SOURCE / "regulatory_ledger/regulatory_events.parquet")
    prices = (
        pl.scan_parquet(SOURCE / "market_prices/market_prices.parquet")
        .filter(pl.col("issuer_id").is_in(tickers))
        .collect()
    )

    from finintel.analytics.merton_dtd import (
        attach_merton_dtd_to_periods as real_attach_merton,
    )

    sig_calls = 0
    merton_calls = 0
    real_attach_sig = attach_pit_market_signals

    def _count_sig(*args: Any, **kwargs: Any) -> pl.DataFrame:
        nonlocal sig_calls
        sig_calls += 1
        return real_attach_sig(*args, **kwargs)

    def _count_merton(*args: Any, **kwargs: Any) -> pl.DataFrame:
        nonlocal merton_calls
        merton_calls += 1
        return real_attach_merton(*args, **kwargs)

    monkeypatch.setattr(ts_mod, "attach_pit_market_signals", _count_sig)
    monkeypatch.setattr(ts_mod, "attach_merton_dtd_to_periods", _count_merton)

    wf_folds = ts_mod.build_expanding_walk_forward_splits(
        facts,
        issuers,
        test_years=(2024, 2025),
        as_of=AS_OF,
        require_exact_filing=False,
        regulatory_events=reg_events,
        precomputed_as_of_scored=None,
        market_prices=prices,
    )
    assert set(wf_folds.keys()) == {2024, 2025}
    for yr in (2024, 2025):
        for col in MARKET_SIGNAL_FEATURES:
            assert col in wf_folds[yr]["test"].columns
    assert sig_calls == 4
    assert merton_calls == 4


def test_coverage_by_exchange_handles_caller_exchange_norm_col_and_null_issuer_id() -> (
    None
):
    """Fix Round 1 (F4): caller '_exchange_norm' column must not collide and null issuer_id must not inflate issuer count."""
    issuers = pl.DataFrame(
        {
            "issuer_id": ["H1", "U1"],
            "exchange": ["HOSE", "UPCOM"],
        }
    )
    periods = pl.DataFrame(
        {
            "issuer_id": ["H1", "U1", None],
            "_exchange_norm": ["HOSE", "HOSE", "HOSE"],
            "excess_return_12m": [0.1, 0.2, None],
            "idiosyncratic_volatility_1y": [0.3, 0.4, None],
            "drawdown_from_52w_high": [0.1, 0.2, None],
            "zero_volume_day_ratio_6m": [0.0, 0.5, None],
            "relative_market_cap_pct": [80.0, 20.0, None],
        },
        schema={
            "issuer_id": pl.String,
            "_exchange_norm": pl.String,
            **dict.fromkeys(MARKET_SIGNAL_FEATURES, pl.Float64),
        },
    )
    cov = compute_market_signals_coverage_by_exchange(periods, issuers)
    assert cov["HOSE"]["rows"] == 1
    assert cov["HOSE"]["issuers"] == 1
    assert cov["UPCOM"]["rows"] == 1
    assert cov["UPCOM"]["issuers"] == 1
    assert cov["ALL"]["rows"] == 3
    assert cov["ALL"]["issuers"] == 2

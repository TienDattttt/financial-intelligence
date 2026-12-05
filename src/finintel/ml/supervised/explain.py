"""Local and global TreeSHAP explanations for the fitted distress screen.

Verified Sources:
    https://shap.readthedocs.io/en/stable/generated/shap.TreeExplainer.html
    https://xgboost.readthedocs.io/en/stable/tutorials/monotonic.html
    Lundberg, S. M. et al. (2020). "From local explanations to global understanding
        with explainable AI for trees." Nature Machine Intelligence, Vol. 2, pp. 56-67.
    Raw-margin SHAP values are additive to XGBoost's log-odds output within 1e-5 (float32 ULP).
    Missingness indicator contributions are folded into their corresponding original
    financial feature so exact additivity holds over original feature names without
    leaking synthetic *_missing columns into downstream UI payloads.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl
import shap  # type: ignore[import-untyped]
from numpy.typing import NDArray

from finintel.exceptions import ContractViolationError
from finintel.ml.supervised.temporal_split import PeerStandardizationMode
from finintel.ml.supervised.train import TrainingResult
from finintel.storage.schemas import ML_SCORES_KEY

_FEATURE_DISPLAY_NAME_VN: dict[str, str] = {
    "accruals_to_assets": "Dồn tích trên tổng tài sản",
    "altman_z_double_prime": "Điểm Altman Z''",
    "asset_turnover": "Vòng quay tổng tài sản",
    "audit_qualified_or_gc_count_8q": "Số ý kiến kiểm toán ngoại trừ / nghi ngờ hoạt động liên tục (8Q)",
    "auditor_change_count_8q": "Số lần thay đổi tổ chức kiểm toán (8Q)",
    "cash_conversion_cycle": "Chu kỳ chuyển đổi tiền mặt (CCC)",
    "cash_ratio": "Tỷ số thanh khoản tiền mặt",
    "consecutive_loss_quarters": "Số quý lỗ ròng liên tiếp",
    "cross_sectional_asset_size_pct": "Phân vị quy mô tổng tài sản theo quý",
    "current_ratio": "Tỷ số thanh khoản hiện hành",
    "debt_to_equity": "Nợ vay trên vốn chủ sở hữu (D/E)",
    "dechow_f_score_proxy": "Chỉ số rủi ro sai phạm BCTC Dechow F-Score (proxy)",
    "delta_current_ratio_4q": "Biến động thanh khoản hiện hành (Δ4Q)",
    "delta_liabilities_to_assets_4q": "Biến động nợ phải trả trên tài sản (Δ4Q)",
    "delta_roa_4q": "Biến động ROA 4 quý (Δ4Q)",
    "drawdown_from_52w_high": "Mức sụt giảm từ đỉnh 52 tuần",
    "ebit_margin": "Biên lợi nhuận EBIT",
    "equity_volatility_1y": "Biến động giá cổ phiếu năm hóa (1Y)",
    "excess_return_12m": "Tỷ suất sinh lời vượt trội so với thị trường (12T)",
    "fcf_to_revenue": "Dòng tiền tự do trên doanh thu",
    "filing_extension_notice_count_4q": "Số lần xin gia hạn / bị nhắc nhở chậm nộp BCTC (4Q)",
    "financial_debt_to_assets": "Nợ vay trên tổng tài sản",
    "idiosyncratic_volatility_1y": "Độ biến động đặc thù cổ phiếu (1Y)",
    "interest_coverage": "Khả năng chi trả lãi vay",
    "is_filed_late": "Cờ nộp trễ hoặc quá hạn công bố BCTC",
    "is_negative_equity": "Cờ âm vốn chủ sở hữu (VCSH ≤ 0)",
    "is_non_positive_ebitda": "Cờ EBITDA không dương (EBITDA ≤ 0)",
    "key_exec_turnover_count_4q": "Số lần biến động lãnh đạo chủ chốt (4Q)",
    "liabilities_to_assets": "Nợ phải trả trên tổng tài sản",
    "merton_dtd": "Khoảng cách vỡ nợ cấu trúc thị trường Merton (DTD)",
    "naive_edf": "Xác suất vỡ nợ ngụ ý Merton (Naive EDF)",
    "net_debt_to_ebitda": "Nợ vay ròng trên EBITDA",
    "ocf_to_current_liabilities": "Dòng tiền HĐKD trên nợ ngắn hạn",
    "ocf_to_total_debt": "Dòng tiền HĐKD trên tổng nợ vay tài chính",
    "overdue_or_late_count_4q": "Số quý nộp trễ hoặc quá hạn công bố BCTC (4Q)",
    "piotroski_f_score": "Điểm Piotroski F-Score",
    "prior_warning_active_at_t": "Trạng thái cảnh báo sàn trước kỳ (PIT)",
    "q4_audit_ni_downward_gap_to_assets": "Chênh lệch giảm LNST sau kiểm toán Q4 trên tổng tài sản",
    "quick_ratio": "Tỷ số thanh khoản nhanh",
    "relative_market_cap_pct": "Phân vị vốn hóa thị trường theo quý",
    "revenue_growth_yoy": "Tăng trưởng doanh thu thuần YoY",
    "roa": "Tỷ suất sinh lời trên tài sản (ROA)",
    "roe_parent": "Tỷ suất sinh lời trên VCSH công ty mẹ (ROE)",
    "roic": "Tỷ suất sinh lời trên vốn đầu tư (ROIC)",
    "sector_z_asset_turnover": "Vòng quay tài sản chuẩn hóa ngành (Z-Score)",
    "sector_z_cash_conversion_cycle": "Chu kỳ tiền mặt chuẩn hóa ngành (Z-Score)",
    "sector_z_debt_to_equity": "Đòn bẩy D/E chuẩn hóa ngành (Z-Score)",
    "sector_z_ebit_margin": "Biên EBIT chuẩn hóa ngành (Z-Score)",
    "zero_volume_day_ratio_6m": "Tỷ lệ phiên giao dịch trắng thanh khoản (6T)",
}

_SECTOR_Z_MARKET_DISPLAY_NAME_VN: dict[str, str] = {
    "sector_z_asset_turnover": "Vòng quay tài sản chuẩn hóa toàn thị trường (Z-Score)",
    "sector_z_cash_conversion_cycle": "Chu kỳ tiền mặt chuẩn hóa toàn thị trường (Z-Score)",
    "sector_z_debt_to_equity": "Đòn bẩy D/E chuẩn hóa toàn thị trường (Z-Score)",
    "sector_z_ebit_margin": "Biên EBIT chuẩn hóa toàn thị trường (Z-Score)",
}

_SECTOR_Z_CLUSTER_DISPLAY_NAME_VN: dict[str, str] = {
    "sector_z_asset_turnover": "Vòng quay tài sản chuẩn hóa cụm đồng đẳng kế toán (PIT, Z-Score)",
    "sector_z_cash_conversion_cycle": "Chu kỳ tiền mặt chuẩn hóa cụm đồng đẳng kế toán (PIT, Z-Score)",
    "sector_z_debt_to_equity": "Đòn bẩy D/E chuẩn hóa cụm đồng đẳng kế toán (PIT, Z-Score)",
    "sector_z_ebit_margin": "Biên EBIT chuẩn hóa cụm đồng đẳng kế toán (PIT, Z-Score)",
}


def get_feature_display_names(
    peer_standardization_mode: PeerStandardizationMode = "PIT_REGIME_SYMMETRIC",
) -> dict[str, str]:
    """Return Vietnamese SHAP feature labels tailored to the active standardization mode."""
    if peer_standardization_mode == "PIT_ICB":
        return dict(_FEATURE_DISPLAY_NAME_VN)
    if peer_standardization_mode == "PIT_REGIME_SYMMETRIC":
        return {**_FEATURE_DISPLAY_NAME_VN, **_SECTOR_Z_MARKET_DISPLAY_NAME_VN}
    if peer_standardization_mode == "PIT_ACCOUNTING_CLUSTER":
        return {**_FEATURE_DISPLAY_NAME_VN, **_SECTOR_Z_CLUSTER_DISPLAY_NAME_VN}
    if peer_standardization_mode == "STATIC_ICB_ABLATION_ONLY":
        raise ContractViolationError(
            "peer_standardization_mode='STATIC_ICB_ABLATION_ONLY' is ablation-only and "
            "must never be used for live SHAP explanations or serving."
        )
    raise ContractViolationError(
        f"Unsupported peer_standardization_mode {peer_standardization_mode!r}."
    )


_DRIVER_LIST_DTYPE = pl.List(
    pl.Struct(
        {
            "feature": pl.String,
            "display_name_vn": pl.String,
            "value": pl.Float64,
            "peer_median": pl.Float64,
            "shap_delta": pl.Float64,
        }
    )
)
_PEER_JOIN_CANDIDATES = (
    "issuer_id",
    "accounting_regime",
    "statement_scope",
    "period_type",
    "period_end_date",
)


def _original_feature_index_groups(
    model_features: tuple[str, ...],
) -> list[tuple[str, tuple[int, ...]]]:
    """Group model feature indices by original feature name (folding ``*_missing``)."""
    if len(set(model_features)) != len(model_features):
        raise ContractViolationError(
            "training.features contains duplicate feature names."
        )
    feature_to_index = {name: idx for idx, name in enumerate(model_features)}
    original_features = tuple(
        name for name in model_features if not name.endswith("_missing")
    )
    groups: list[tuple[str, tuple[int, ...]]] = []
    covered: set[int] = set()
    for name in original_features:
        indices = [feature_to_index[name]]
        missing_name = f"{name}_missing"
        if missing_name in feature_to_index:
            indices.append(feature_to_index[missing_name])
        covered.update(indices)
        groups.append((name, tuple(indices)))
    if len(covered) != len(model_features):
        orphans = [
            name for idx, name in enumerate(model_features) if idx not in covered
        ]
        raise ContractViolationError(
            f"Orphan missingness indicators without base feature: {orphans}."
        )
    return groups


def _resolve_booster_feature_keys(
    model_features: tuple[str, ...], booster: Any
) -> tuple[str, ...]:
    """Map ``model_features`` positionally to booster score/tree keys, failing closed on mismatch."""
    num_booster_features = int(booster.num_features())
    if num_booster_features != len(model_features):
        raise ContractViolationError(
            f"Booster expects {num_booster_features} features, "
            f"but training.features has {len(model_features)}."
        )
    booster_feature_names = booster.feature_names
    if booster_feature_names is None:
        return tuple(f"f{idx}" for idx in range(len(model_features)))
    if tuple(booster_feature_names) != tuple(model_features):
        raise ContractViolationError(
            "Booster feature_names do not match training.features."
        )
    return tuple(model_features)


def _extract_feature_tree_ids(
    booster: Any, num_rounds: int
) -> dict[str, set[int]]:
    """Return unique tree IDs where each booster feature key appears in a split node."""
    if num_rounds <= 0:
        return {}
    trees_df = booster.trees_to_dataframe()
    split_nodes = trees_df.loc[trees_df["Feature"] != "Leaf", ["Tree", "Feature"]]
    tree_ids_by_key: dict[str, set[int]] = {}
    for tree_id, feat_key in zip(
        split_nodes["Tree"].tolist(), split_nodes["Feature"].tolist(), strict=True
    ):
        tree_ids_by_key.setdefault(str(feat_key), set()).add(int(tree_id))
    return tree_ids_by_key


def compute_shap_contributions(
    result: TrainingResult, frame: pl.DataFrame
) -> tuple[float, tuple[str, ...], NDArray[np.float64], NDArray[np.float64]]:
    """Return base_value, original_features, aggregated SHAP matrix and raw margins."""
    transformed = result.preprocessor.transform(frame)
    matrix = transformed.select(result.features).to_numpy()
    explainer = shap.TreeExplainer(result.classifier, model_output="raw")
    values = np.asarray(explainer.shap_values(matrix), dtype=np.float64)
    if values.ndim == 3:
        values = values[:, :, -1]
    base = np.asarray(explainer.expected_value, dtype=np.float64).reshape(-1)
    base_value = float(base[-1])
    margin = np.asarray(
        result.classifier.predict(matrix, output_margin=True), dtype=np.float64
    )
    if values.shape != matrix.shape:
        raise ContractViolationError(
            "TreeSHAP output does not match the model feature matrix."
        )

    groups = _original_feature_index_groups(result.features)
    original_features = tuple(name for name, _ in groups)
    aggregated = np.zeros((frame.height, len(groups)), dtype=np.float64)
    for out_idx, (_, indices) in enumerate(groups):
        contrib = values[:, indices[0]]
        for extra_idx in indices[1:]:
            contrib = contrib + values[:, extra_idx]
        aggregated[:, out_idx] = contrib

    if not np.allclose(
        base_value + aggregated.sum(axis=1), margin, rtol=1e-5, atol=1e-5
    ):
        raise ContractViolationError(
            "TreeSHAP additivity check failed against XGBoost raw margins."
        )
    return base_value, original_features, aggregated, margin


def _resolve_peer_medians_long(
    frame_with_id: pl.DataFrame,
    original_features: tuple[str, ...],
    peer_medians: pl.DataFrame | None,
) -> pl.DataFrame:
    empty = pl.DataFrame(
        schema={"_row_id": pl.UInt32, "feature": pl.String, "peer_median": pl.Float64}
    )
    if peer_medians is None or peer_medians.is_empty():
        return empty
    if {"metric_or_ratio_name", "peer_median"} - set(peer_medians.columns):
        raise ContractViolationError(
            "peer_medians requires metric_or_ratio_name and peer_median columns."
        )
    filtered = peer_medians.filter(
        pl.col("metric_or_ratio_name").is_in(original_features)
    ).with_columns(
        pl.when(pl.col("peer_median").cast(pl.Float64).is_finite())
        .then(pl.col("peer_median").cast(pl.Float64))
        .otherwise(None)
        .alias("peer_median")
    )
    if filtered.is_empty():
        return empty

    join_keys = [
        key
        for key in _PEER_JOIN_CANDIDATES
        if key in frame_with_id.columns and key in filtered.columns
    ]
    if join_keys:
        dedup_keys = [*join_keys, "metric_or_ratio_name"]
        if filtered.select(pl.struct(dedup_keys).is_duplicated().any()).item():
            raise ContractViolationError(
                "peer_medians contains duplicate benchmark rows for the same entity/period/metric."
            )
        return (
            frame_with_id.select("_row_id", *join_keys)
            .join(
                filtered.select(*join_keys, "metric_or_ratio_name", "peer_median"),
                on=join_keys,
                how="inner",
            )
            .rename({"metric_or_ratio_name": "feature"})
            .select("_row_id", "feature", "peer_median")
        )

    if filtered["metric_or_ratio_name"].is_duplicated().any():
        raise ContractViolationError(
            "Multi-row peer_medians requires matching entity/period join keys on frame."
        )
    return (
        frame_with_id.select("_row_id")
        .join(
            filtered.select(
                pl.col("metric_or_ratio_name").alias("feature"), "peer_median"
            ),
            how="cross",
        )
        .select("_row_id", "feature", "peer_median")
    )


def explain_distress(
    result: TrainingResult,
    frame: pl.DataFrame,
    *,
    peer_medians: pl.DataFrame | None = None,
    peer_standardization_mode: PeerStandardizationMode = "PIT_REGIME_SYMMETRIC",
) -> pl.DataFrame:
    """Return vectorized JSON contributions whose base + top drivers + other_features_delta reproduces raw margin."""
    display_names = get_feature_display_names(peer_standardization_mode)
    present_keys = [name for name in ML_SCORES_KEY if name in frame.columns]
    if frame.is_empty():
        empty_json = pl.DataFrame(schema={"shap_top_drivers_json": pl.String})
        return (
            frame.select(present_keys).hstack(empty_json)
            if present_keys
            else empty_json
        )

    base_value, original_features, orig_shap, margin = compute_shap_contributions(
        result, frame
    )
    indexed = frame.with_row_index("_row_id")

    shap_long = (
        pl.DataFrame(orig_shap, schema=list(original_features), orient="row")
        .with_row_index("_row_id")
        .unpivot(
            index="_row_id",
            on=list(original_features),
            variable_name="feature",
            value_name="shap_delta",
        )
    )
    values_long = indexed.select(
        "_row_id",
        *(
            pl.when(pl.col(name).cast(pl.Float64).is_finite())
            .then(pl.col(name).cast(pl.Float64))
            .otherwise(pl.lit(None, dtype=pl.Float64))
            .alias(name)
            if name in indexed.columns
            else pl.lit(None, dtype=pl.Float64).alias(name)
            for name in original_features
        ),
    ).unpivot(
        index="_row_id",
        on=list(original_features),
        variable_name="feature",
        value_name="value",
    )
    medians_long = _resolve_peer_medians_long(indexed, original_features, peer_medians)

    drivers_long = (
        shap_long.join(values_long, on=["_row_id", "feature"], how="left")
        .join(medians_long, on=["_row_id", "feature"], how="left")
        .select(
            "_row_id",
            "feature",
            pl.col("feature")
            .replace_strict(display_names, default=pl.col("feature"))
            .cast(pl.String)
            .alias("display_name_vn"),
            pl.col("value").cast(pl.Float64),
            pl.when(pl.col("feature").str.starts_with("sector_z_"))
            .then(
                pl.coalesce(
                    pl.col("peer_median").cast(pl.Float64),
                    pl.lit(0.0, dtype=pl.Float64),
                )
            )
            .otherwise(pl.col("peer_median").cast(pl.Float64))
            .alias("peer_median"),
            pl.col("shap_delta").cast(pl.Float64),
        )
    )
    increasing = (
        drivers_long.filter(pl.col("shap_delta") > 0.0)
        .sort(["_row_id", "shap_delta", "feature"], descending=[False, True, False])
        .group_by("_row_id", maintain_order=True)
        .agg(
            pl.struct(
                "feature",
                "display_name_vn",
                "value",
                "peer_median",
                "shap_delta",
            )
            .head(5)
            .alias("top_risk_increasing"),
            pl.col("shap_delta").head(5).sum().alias("_inc_sum"),
        )
    )
    decreasing = (
        drivers_long.filter(pl.col("shap_delta") < 0.0)
        .sort(["_row_id", "shap_delta", "feature"], descending=[False, False, False])
        .group_by("_row_id", maintain_order=True)
        .agg(
            pl.struct(
                "feature",
                "display_name_vn",
                "value",
                "peer_median",
                "shap_delta",
            )
            .head(5)
            .alias("top_risk_decreasing"),
            pl.col("shap_delta").head(5).sum().alias("_dec_sum"),
        )
    )

    output = (
        pl.DataFrame(
            {
                "_row_id": np.arange(frame.height, dtype=np.uint32),
                "base_value": np.full(frame.height, base_value, dtype=np.float64),
                "prediction_score": margin,
            }
        )
        .join(increasing, on="_row_id", how="left")
        .join(decreasing, on="_row_id", how="left")
        .with_columns(
            pl.col("top_risk_increasing").fill_null(
                pl.lit([], dtype=_DRIVER_LIST_DTYPE)
            ),
            pl.col("top_risk_decreasing").fill_null(
                pl.lit([], dtype=_DRIVER_LIST_DTYPE)
            ),
            (
                pl.col("prediction_score")
                - pl.col("base_value")
                - pl.col("_inc_sum").fill_null(0.0)
                - pl.col("_dec_sum").fill_null(0.0)
            )
            .cast(pl.Float64)
            .alias("other_features_delta"),
        )
        .sort("_row_id")
        .select(
            pl.struct(
                "base_value",
                "prediction_score",
                "other_features_delta",
                "top_risk_increasing",
                "top_risk_decreasing",
            )
            .struct.json_encode()
            .alias("shap_top_drivers_json")
        )
    )
    return frame.select(present_keys).hstack(output) if present_keys else output


def explain_global_importance(
    result: TrainingResult, frame: pl.DataFrame
) -> dict[str, float]:
    """Summarize global mean absolute TreeSHAP contributions by original feature."""
    if frame.is_empty():
        return {}
    _, original_features, orig_shap, _ = compute_shap_contributions(result, frame)
    return {
        name: float(np.abs(orig_shap[:, index]).mean())
        for index, name in enumerate(original_features)
    }


def export_global_feature_importance(
    training: TrainingResult, reference_frame: pl.DataFrame
) -> dict[str, Any]:
    """Combine booster gain/split/tree coverage with exact TreeSHAP (PLAN_03 T3.3, B-11).

    Booster scores come from ``training.classifier.get_booster().get_score``
    and tree split coverage from ``booster.trees_to_dataframe()``: both unnamed
    boosters (``feature_names is None``, keyed ``f{i}`` positionally) and named
    boosters (``tuple(feature_names) == tuple(training.features)``) are
    supported; any schema mismatch or unmapped booster key fails closed with
    ``ContractViolationError``.

    Splits on a ``foo_missing`` indicator are folded into ``foo``:
    - ``gain_share`` and ``split_share`` sum the base and ``*_missing`` values
      and normalize over total booster gain/splits (summing to 1.0 when splits
      exist).
    - ``tree_coverage`` is the folded unique-tree fraction in ``[0.0, 1.0]``:
      ``len(tree_ids_using_base_or_missing) / booster.num_boosted_rounds()``
      (union of tree IDs so a tree splitting on both base and ``*_missing`` is
      counted once; ``0.0`` when ``num_boosted_rounds() == 0``).
    - ``mean_abs_shap`` reuses ``explain_global_importance`` (exact TreeSHAP,
      folded identically) over the supplied bounded evaluation ``reference_frame``
      without implicit cohort filtering.

    Entries are sorted by ``gain_share`` descending (ties by feature name
    ascending). Fail-closed: after validating the booster, schema, and required
    reference columns, an empty ``reference_frame`` or a zero-split booster
    returns ``{"features": [], "total_gain": <true booster gain>,
    "total_splits": <true booster splits>, "reference_rows": <row count>}``.
    """
    get_booster = getattr(training.classifier, "get_booster", None)
    if not callable(get_booster):
        raise ContractViolationError(
            "export_global_feature_importance requires an XGBoost classifier "
            "with get_booster()."
        )
    booster = get_booster()
    groups = _original_feature_index_groups(training.features)
    feature_keys = _resolve_booster_feature_keys(training.features, booster)
    mapped_keys = set(feature_keys)

    gain = booster.get_score(importance_type="total_gain")
    weight = booster.get_score(importance_type="weight")
    num_rounds = int(booster.num_boosted_rounds())
    tree_ids_by_key = _extract_feature_tree_ids(booster, num_rounds)
    unmapped_keys = (set(gain) | set(weight) | set(tree_ids_by_key)) - mapped_keys
    if unmapped_keys:
        raise ContractViolationError(
            f"Booster returned unmapped feature keys: {sorted(unmapped_keys)}."
        )

    total_gain = float(sum(float(value) for value in gain.values()))
    total_splits = int(sum(int(value) for value in weight.values()))

    missing_columns = set(training.preprocessor.features) - set(reference_frame.columns)
    if missing_columns:
        raise ContractViolationError(
            "reference_frame is missing required ML features: "
            f"{sorted(missing_columns)}."
        )

    reference_rows = int(reference_frame.height)
    if reference_frame.is_empty() or total_splits == 0:
        return {
            "features": [],
            "total_gain": total_gain,
            "total_splits": total_splits,
            "reference_rows": reference_rows,
        }

    shap_importance = explain_global_importance(training, reference_frame)
    entries: list[dict[str, Any]] = []
    for name, indices in groups:
        keys = [feature_keys[idx] for idx in indices]
        folded_gain = sum(float(gain.get(key, 0.0)) for key in keys)
        folded_splits = sum(int(weight.get(key, 0.0)) for key in keys)
        if num_rounds > 0:
            covered_trees: set[int] = set()
            for key in keys:
                covered_trees.update(tree_ids_by_key.get(key, ()))
            tree_coverage = len(covered_trees) / num_rounds
        else:
            tree_coverage = 0.0
        entries.append(
            {
                "feature": name,
                "gain_share": min(1.0, folded_gain / total_gain)
                if total_gain > 0.0
                else 0.0,
                "split_share": folded_splits / total_splits,
                "tree_coverage": float(tree_coverage),
                "mean_abs_shap": float(shap_importance[name]),
            }
        )
    entries.sort(key=lambda entry: (-entry["gain_share"], entry["feature"]))
    return {
        "features": entries,
        "total_gain": total_gain,
        "total_splits": total_splits,
        "reference_rows": reference_rows,
    }

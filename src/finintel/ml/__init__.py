"""Layer 4B surface API.

Verified Sources:
    improve_ML_docs/01_SPEC_ML_IMPROVEMENT_V1.md.
"""

from importlib import import_module
from typing import Any

from finintel.ml.classical_scores import add_classical_scores

__all__ = [
    "add_classical_scores",
    "CrossSectionalPreprocessor",
    "FinancialArchetypes",
    "UNSUPERVISED_FEATURE_SET",
    "attach_active_regulatory_distress",
    "build_distress_targets",
    "purged_walk_forward_split",
    "purged_two_way_split",
    "build_pit_ml_splits",
    "build_pit_two_way_split",
    "build_expanding_walk_forward_splits",
    "attach_multimodal_features_for_serving",
    "resolve_multimodal_inputs_for_features",
    "PAIRED_DELTA_PRACTICAL_MIN",
    "V2_PARSIMONIOUS_MULTIMODAL_FEATURES",
    "MLFeatureSet",
    "PriorShiftCalibrationMode",
    "resolve_feature_set",
    "validate_feature_set",
    "validate_prior_shift_calibration",
    "TrainingResult",
    "adjust_prior_shift_probabilities",
    "estimate_sld_em_prior",
    "train_distress_model",
    "evaluate_distress_models",
    "build_evaluation_report",
    "cluster_bootstrap_metrics",
    "filter_true_unseen_issuers",
    "run_expanding_walk_forward_evaluation",
    "select_champion_model",
    "PSI_MODERATE_DRIFT_THRESHOLD",
    "compute_feature_deciles",
    "compute_train_test_feature_drift_summary",
    "compute_taxonomy_drift_psi",
    "compute_ttc_risk_tier_cutoffs",
    "assign_risk_tiers",
    "compute_cross_sectional_risk_percentile",
    "evaluate_risk_tier_reliability",
    "score_distress_model",
    "compute_shap_contributions",
    "explain_distress",
    "explain_global_importance",
    "export_global_feature_importance",
    "MLArtifacts",
    "build_ml_artifacts",
]

_OPTIONAL_EXPORTS = {
    "CrossSectionalPreprocessor": "finintel.ml.unsupervised",
    "FinancialArchetypes": "finintel.ml.unsupervised",
    "UNSUPERVISED_FEATURE_SET": "finintel.ml.unsupervised",
    "attach_active_regulatory_distress": "finintel.ml.supervised.target",
    "build_distress_targets": "finintel.ml.supervised.target",
    "purged_walk_forward_split": "finintel.ml.supervised.temporal_split",
    "purged_two_way_split": "finintel.ml.supervised.temporal_split",
    "build_pit_ml_splits": "finintel.ml.supervised.temporal_split",
    "build_pit_two_way_split": "finintel.ml.supervised.temporal_split",
    "build_expanding_walk_forward_splits": "finintel.ml.supervised.temporal_split",
    "attach_multimodal_features_for_serving": "finintel.ml.supervised.temporal_split",
    "resolve_multimodal_inputs_for_features": "finintel.ml.supervised.temporal_split",
    "PAIRED_DELTA_PRACTICAL_MIN": "finintel.ml.supervised.train",
    "V2_PARSIMONIOUS_MULTIMODAL_FEATURES": "finintel.ml.supervised.train",
    "MLFeatureSet": "finintel.ml.supervised.train",
    "PriorShiftCalibrationMode": "finintel.ml.supervised.train",
    "resolve_feature_set": "finintel.ml.supervised.train",
    "validate_feature_set": "finintel.ml.supervised.train",
    "validate_prior_shift_calibration": "finintel.ml.supervised.train",
    "TrainingResult": "finintel.ml.supervised.train",
    "adjust_prior_shift_probabilities": "finintel.ml.supervised.train",
    "estimate_sld_em_prior": "finintel.ml.supervised.train",
    "train_distress_model": "finintel.ml.supervised.train",
    "evaluate_distress_models": "finintel.ml.supervised.train",
    "build_evaluation_report": "finintel.ml.supervised.train",
    "cluster_bootstrap_metrics": "finintel.ml.supervised.train",
    "filter_true_unseen_issuers": "finintel.ml.supervised.train",
    "run_expanding_walk_forward_evaluation": "finintel.ml.supervised.train",
    "select_champion_model": "finintel.ml.supervised.train",
    "PSI_MODERATE_DRIFT_THRESHOLD": "finintel.ml.supervised.train",
    "compute_feature_deciles": "finintel.ml.supervised.train",
    "compute_train_test_feature_drift_summary": "finintel.ml.supervised.train",
    "compute_taxonomy_drift_psi": "finintel.ml.supervised.train",
    "compute_ttc_risk_tier_cutoffs": "finintel.ml.supervised.train",
    "assign_risk_tiers": "finintel.ml.supervised.train",
    "compute_cross_sectional_risk_percentile": "finintel.ml.supervised.train",
    "evaluate_risk_tier_reliability": "finintel.ml.supervised.train",
    "score_distress_model": "finintel.ml.supervised.train",
    "compute_shap_contributions": "finintel.ml.supervised.explain",
    "explain_distress": "finintel.ml.supervised.explain",
    "explain_global_importance": "finintel.ml.supervised.explain",
    "export_global_feature_importance": "finintel.ml.supervised.explain",
    "MLArtifacts": "finintel.ml.tables",
    "build_ml_artifacts": "finintel.ml.tables",
}


def __getattr__(name: str) -> Any:
    module_name = _OPTIONAL_EXPORTS.get(name)
    if module_name is not None:
        module = import_module(module_name)
        return getattr(module, name)
    raise AttributeError(name)

# Design Spec: Academic ML Pipeline Notebook (`FinIntel ML v3 / V2-28`)

- **Date:** `2026-12-06`
- **Target Branch / Worktree:** `main` (`6b93deb`, executed cleanly in `D:\KiCuoiCung\DATN\financial-intelligence-ml-v3` without disturbing active `mobile-ui` working tree; final executed `.ipynb` also mirrored to `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\`)
- **Single Deliverable File:** `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`
- **Approved Approach:** **Approach A + Google Colab Ultra Max-Config** — full real-data execution (`685` issuers, `n_bootstrap = 1,000` locally for exact production parity, scaling automatically to `n_bootstrap = 2,000` + High-RAM multi-thread + A100 CUDA GPU XGBoost acceleration when opened on **Google Colab AI Ultra**), calling production `finintel` modules directly, zero mocks/synthetic shortcuts.
- **Colab Ultra First-Class Hardware Profile:** Embed `.ipynb` Colab metadata (`accelerator: "GPU"`, `gpuClass: "premium"`, `machine_shape: "hm"` High-RAM, `gpuType: "A100"`), auto-detect `google.colab` + CUDA GPU (`nvidia-smi`) + High-RAM CPU cores in Cell 1, include 1-click Google Drive mount + repo bootstrap + exact dependency install for Colab Ultra, dynamically configure High-RAM DuckDB/Polars resources (`16GB` / `min(cpu_count, 8)` threads on Colab Ultra vs deterministic `512MB` / `2` threads locally), and include an explicit A100 GPU vs CPU XGBoost (`device="cuda"`, `tree_method="hist"`) acceleration & hyperparameter-sensitivity validation block (running on CUDA GPU on Colab Ultra and cleanly on CPU `hist` locally with zero mock/skip).

---

## 1. Intent & Why
Create one clean, self-contained, thesis- and journal-grade Jupyter notebook documenting the complete machine learning lifecycle behind FinIntel's production distress model (`xgboost-layer4b-v3`, `V2_PARSIMONIOUS_MULTIMODAL` 28 features, Saerens 2002 `prior_adjusted_recent8q` calibration). The notebook serves both as:
1. A rigorous academic artifact for ĐATN defense and thesis figures/LaTeX tables.
2. A reproducible audit trail matching live production snapshot `snap_20261206T000644Z_ml03b_685_eval_2_b904d0e6` (`artifact_sha256 = 5d15e497be7857954f815a87e6f7140f89c8dccd0468eefa6293e9ef216ff53c`).

## 2. Methodological Standards (Beyond `thanhhien0402/DATN_fraud`)
While borrowing the intuitive end-to-end visual narrative flow of `DATN_fraud` (EDA -> Split -> Preprocessing -> Modeling/Threshold -> Time-Series CV -> Comparison -> Deployment), this notebook elevates to peer-reviewed financial ML standards:
- **Process Framework:** CRISP-DM + Marcos López de Prado (*AFML*, 2018) Purged Temporal Walk-Forward Validation.
- **Imbalanced Credit Evaluation:** Saito & Rehmsmeier (2015) PR-AUC primary metric with prevalence baseline, F2-Score at frozen OOF threshold, paired issuer-clustered bootstrap 95% CIs & two-sided p-values.
- **Probability Calibration:** Platt scaling on purged OOF margins + Saerens, Latinne & Decaestecker (2002) Theorem 1 prior-shift calibration (`calibration_prevalence -> recent_8q`), evaluated via 10-bin Reliability Diagrams, uniform/quantile ECE, and Brier Skill Score (BSS).
- **Explainability:** Lundberg et al. (2020) exact TreeSHAP with float32 additivity verification (`< 1e-5`), global Beeswarm + Mean `|SHAP|` bar, and local Waterfall case studies using truthful Vietnamese domain labels (`0` raw English leaks).
- **Governance & Transparency:** Mitchell et al. (2019) Model Card metrics, Federal Reserve SR 11-7 PSI drift (`TT200 -> TT99` & Train-vs-Test), Shumway (1997) survivorship bias quantification (`T5.6`), and `ANNUAL-685` coverage (`T5.5a`).

## 3. Approaches Considered
1. **Approach A (Selected):** Build & execute in `main` worktree (`6b93deb`) with `n_bootstrap = 1,000` on real 685-issuer data (~35–40m one-time execution), reading verified Gate 8B ablation / survivorship / annual JSON artifacts for secondary tracks so the notebook doesn't waste 2+ hours re-running 12 ablation arms; embed all outputs & 300-DPI figures directly in the single `.ipynb`, commit/push `main`, and mirror the executed `.ipynb` into `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\`.
2. **Approach B (Rejected):** Same as A with `n_bootstrap = 200` (~20m rerun, minor `~0.002` CI variance vs production `1,000`).
3. **Approach C (Rejected):** Build directly in `mobile-ui` working tree (missing V2-28 `src/finintel/ml/` code, risks git conflict with 35+ uncommitted mobile files).

## 4. Constraints, Goals & Anti-Goals
- **Goals:**
  - Exactly **1 clean `.ipynb` file** inside `notebooks/` (sibling of `frontend/`).
  - Strict "Restart & Run All" top-to-bottom execution with zero errors and clean output traces.
  - All ML computation delegates directly to `src/finintel/` (zero duplicated formulas, zero hardcoded results, zero synthetic/mock data).
  - Dual **Local Workstation + Google Colab (AI Ultra)** path/environment auto-detection in Cell 1.
  - Publication-grade `matplotlib`/`seaborn` figures (`300 DPI`, colorblind-safe Okabe-Ito/academic palette, consistent typography supporting Vietnamese glyphs via `DejaVu Sans`, clean captions, zero overlapping text).
- **Non-Goals / Anti-Goals:**
  - No modifications to `src/finintel/` ML logic, Docker production images (`Dockerfile` keeps `--group platform --no-dev`), or the user's `mobile-ui` edits.
  - No 12-file fragmentation, no repeated imports across cells, no bloated debug dumps, no unverified claims.

## 5. Notebook Blueprint (10 Academic Sections, 13 Publication Figures)
1. **Section 1 — Problem Formulation, Environment & Reproducibility Setup:** Research objectives, literature citations, auto-detect Local vs Google Colab (AI Ultra), deterministic env vars (`POLARS_MAX_THREADS=2`, `FININTEL_DUCKDB_THREADS=2`), software versions, `git SHA`, unified plotting theme & compact helper utilities.
2. **Section 2 — Data Understanding & Real-Universe EDA (`685` Issuers):** Load real curated facts, Vietcap supplement, issuers, EOD prices, V3 regulatory events, and leading disclosures; run `QualityGate1`; summary tables + **Fig 1** (Universe by Exchange/ICB L2 & Quarterly vs Annual-only UPCOM) + **Fig 2** (28-Feature Missingness Profile & Structural Missingness Mechanism).
3. **Section 3 — Regulatory Distress Label Engineering & PIT Audit (`Mode B`):** Exact formal definition $(a_t, a_t + 365\text{d}]$, `FIRST_ENTRY` vs `CONTINUATION`, 786,587-headline classifier audit summary (`P/R = 0.996/0.996`), + **Fig 3** (Event Type Composition & Annual Class Prevalence Trajectory `2018–2025`).
4. **Section 4 — 28-Feature Multimodal Engineering & PIT Preprocessing:** Materialize real features via `prepare_periods` -> `calculate_ratios` -> `attach_multimodal_features_for_serving`, 5-block feature & monotone-constraint table, + **Fig 4** (28×28 Spearman Correlation Clustered Heatmap) + **Fig 5** (Distressed vs Healthy Distributions across 6 Key Multimodal Features).
5. **Section 5 — Purged Expanding Walk-Forward Protocol (`PURGED_TEMPORAL_OOF`):** Formal anti-leakage guarantees (`365d` purge, B-06 `test_end + 120d`, B-07 leave-one-issuer-out, `EXACT 2021` fail-closed explanation) + **Fig 6** (Walk-Forward `2022–2025` Timeline Gantt Diagram with sample/positive counts).
6. **Section 6 — Model Training, Benchmarking & Champion Selection (`n_bootstrap = 1,000`):** Live execution of `run_expanding_walk_forward_evaluation` (`XGBoost`, `Baseline_2_Logit`, `Baseline_1_AltmanZ`) on All OOS & True Unseen Issuers, paired issuer-clustered bootstrap CIs/p-values, per-year & per-event-type tables + LaTeX export + **Fig 7** (Pooled OOS PR-AUC & ROC-AUC Curves with prevalence baseline) + **Fig 8** (Per-Year `2022–2025` PR/ROC Trajectory + Confusion Matrix & Threshold–Precision/Recall/F2 Curve).
7. **Section 7 — Probability Calibration (Platt + Saerens 2002 Prior-Shift) & Risk Tiers:** Bayes prior-shift theorem (Ruling `R15`), `raw_platt` vs `prior_adjusted_recent8q` vs `sld_em` diagnostic table + **Fig 9** (Reliability Diagram with density histogram + `R1`–`R5` Empirical Distress Rate & Lift Chart).
8. **Section 8 — Multimodal Ablation Study & Before/After Remediation Audit:** Verified Gate 8B & Gate 8C comparisons (`v2` old vs `Base-23` clean vs individual blocks vs `V2-28` vs `V2-41`) + **Fig 10** (Paired `ΔPR-AUC` 95% CI Forest Plot & All-vs-Unseen Comparison).
9. **Section 9 — Exact TreeSHAP Explainability & Real Vietnamese Case Studies:** Live `train_distress_model` (`as_of = 2026-11-22`), verify float32 additivity `< 1e-5`, `0` English label leaks, and exact `artifact_sha256` parity with live production + **Fig 11** (Global TreeSHAP Beeswarm & Mean `|SHAP|` Bar in Vietnamese) + **Fig 12** (Local TreeSHAP Waterfall Case Studies: High-Risk Distressed Issuer vs Healthy Blue-Chip Issuer).
10. **Section 10 — SR 11-7 MRM Governance, Coverage Audits, Limitations & Reproducibility Verification:** Live `compute_taxonomy_drift_psi` (`TT200 -> TT99`), train-vs-test PSI, `T5.6` Survivorship Bias (`61/154 = 39.61%`), `T5.5a` `ANNUAL-685`, transparent limitations summary + **Fig 13** (`TT200 -> TT99` Feature PSI Bar highlighting `excess_return_12m = 0.2680` vs VAS `< 0.033` + Survivorship Coverage by Exchange).

## 6. Dependencies & Verification Plan
- Add `matplotlib`, `seaborn`, `ipykernel`, `nbformat`, `nbconvert` under `[dependency-groups] notebooks` in `pyproject.toml` (`uv sync --group ml --group dev --group notebooks` — isolated from Docker `platform` image).
- Execute end-to-end via `jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=3600` (single clean top-to-bottom run).
- Independent verification: assert zero cell errors/tracebacks, assert `artifact_sha256 == 5d15e497be7857954f815a87e6f7140f89c8dccd0468eefa6293e9ef216ff53c`, assert all 13 figures rendered as non-empty embedded PNGs, visually inspect rendered figures via `read_file` to guarantee publication clarity (zero clipped Vietnamese labels or overlapping legends), and run `ruff` check on notebook code cells.

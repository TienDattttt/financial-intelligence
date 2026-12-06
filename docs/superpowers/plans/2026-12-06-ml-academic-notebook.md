# Academic ML Pipeline Notebook (`FinIntel ML v3 / V2-28`) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build, execute end-to-end on real 685-issuer Vietnamese financial data (`n_bootstrap = 1,000`), verify, and deliver one clean, self-contained academic Jupyter notebook (`notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`) documenting FinIntel's production V2-28 multimodal financial distress pipeline.

**Architecture:** All ML computations delegate directly to production `finintel` modules (`prepare_periods`, `calculate_ratios`, `attach_multimodal_features_for_serving`, `build_pit_ml_splits`, `run_expanding_walk_forward_evaluation(..., return_pooled_scores=True)`, `train_distress_model`, `explain_distress`, `explain_global_importance`, `select_champion_model`, `compute_taxonomy_drift_psi`, `compute_train_test_feature_drift_summary`) with zero duplicated formulas and zero synthetic/mock data. All 13 publication-grade `300 DPI` matplotlib/seaborn figures and real tables are executed top-to-bottom ("Restart & Run All") and embedded directly inside the single `.ipynb`, with Cell 1 auto-detecting Local vs Google Colab (AI Ultra) runtime environments.

**Tech Stack:** Python 3.11, Polars 1.35, DuckDB 1.4, XGBoost 2.1, Scikit-learn 1.7, SHAP 0.49, Matplotlib, Seaborn, Jupyter (`ipykernel`, `nbformat`, `nbconvert`), Ruff, Pytest.

**Spec:** `docs/superpowers/specs/2026-12-06-ml-academic-notebook-design.md`

---

## Global Constraints
- Single deliverable notebook file inside `notebooks/`: `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` (sibling of `frontend/`).
- Work strictly on `main` (`6b93deb`) inside worktree `D:\KiCuoiCung\DATN\financial-intelligence-ml-v3`; NEVER modify `D:\KiCuoiCung\DATN\financial-intelligence` git state (`mobile-ui` branch with 35+ uncommitted files), except mirroring the final executed `.ipynb` file into `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\` at the end.
- NEVER modify `src/finintel/` ML logic, Docker production images (`Dockerfile` keeps `--group platform --no-dev`), or production `data/lakehouse/` / Postgres databases.
- Zero synthetic/mock data, zero hardcoded model metrics, zero `# type: ignore` / `# noqa` suppressions, zero repeated imports across cells.
- Deterministic execution env: `POLARS_MAX_THREADS=2`, `FININTEL_DUCKDB_THREADS=2`, `FININTEL_DUCKDB_MEMORY_LIMIT=512MB`, `seed=42`, `as_of=date(2026, 11, 22)`, `n_bootstrap=1000`.
- Live production parity target: `artifact_sha256 == "5d15e497be7857954f815a87e6f7140f89c8dccd0468eefa6293e9ef216ff53c"`.

## Review Focus
1. **Vietnamese Glyph Rendering & Figure Layout:** Matplotlib fonts (`DejaVu Sans`) must render every Vietnamese diacritic cleanly with zero tofu boxes, zero clipped axis labels, and zero overlapping legends across all 13 embedded PNGs (verified visually via `read_file`).
2. **Colab / Clean-Checkout Portability:** Cell 1 must auto-detect `'google.colab' in sys.modules` vs local repo root, and optional audit JSON paths (`v2_combined_ablation_summary.json`, `t55a_annual_685_summary.json`, `survivorship_audit_report.json`) must resolve cleanly from `data/metadata/` with fallback to `.superpowers/sdd/ml-v3/sandbox/` (and clean explicit message if absent on a fresh Colab mount).
3. **Production Bit-for-Bit Parity:** The notebook's live `train_distress_model` and `run_expanding_walk_forward_evaluation` runs must reproduce production's exact `artifact_sha256` (`5d15e497...`), `PR-AUC = 0.3201`, `ROC-AUC = 0.8154`, `ECE_uniform = 0.01365`, `selected_model = "XGBoost"`, and `max TreeSHAP residual < 1e-5` with zero English SHAP leaks.
4. **Notebook Hygiene & Ruff Cleanliness:** Zero execution errors/tracebacks, strictly sequential `execution_count` (`1..N`), zero massive raw stdout dumps, zero unused/duplicate imports across code cells, and `ruff check` passing on extracted notebook code.
5. **Zero Unintended Side Effects:** No writes to production `data/lakehouse/` or Postgres, `Dockerfile` platform-only build stays intact, and `tests/unit/test_option_b_dagster.py` continues passing.

---

## File Structure
- **Modify:** `pyproject.toml` — add `matplotlib`, `seaborn`, `ipykernel`, `nbformat`, `nbconvert` under `[dependency-groups] notebooks` (isolated from `platform` Docker group) and update `uv.lock`.
- **Create:** `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` — single self-contained 10-section academic notebook with 13 embedded `300 DPI` publication figures and real executed outputs.
- **Create:** `tests/unit/test_ml_academic_notebook_contract.py` — automated structural, execution-integrity, parity, and hygiene test pinning the executed notebook contract (10 sections, >= 13 embedded PNGs, sequential execution counts, zero errors, production `artifact_sha256` & V2-28 metric assertions, zero English SHAP leaks, Colab compatibility hook, Ruff check).
- **Mirror (non-git copy for user convenience):** Copy executed `.ipynb` into `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`.

---

### Task 1: Add Isolated Notebook Dependencies & Stage Auxiliary Audit JSONs

**Files:**
- Modify: `pyproject.toml:32-34`
- Update: `uv.lock`
- Stage (data dir only, outside git): copy `.superpowers/sdd/ml-v3/sandbox/{v2_combined_ablation_summary.json,t55a_annual_685_summary.json}` -> `D:\KiCuoiCung\DATN\financial-intelligence\data\metadata\ml_audits\`

**Interfaces:**
- Produces: Working `matplotlib`, `seaborn`, `ipykernel`, `nbformat`, `nbconvert` inside `.venv`; stable `data/metadata/ml_audits/` paths alongside existing `data/metadata/survivorship_audit_report.json`.

- [ ] **Step 1: Update `[dependency-groups] notebooks` in `pyproject.toml`**
  Add pinned versions (`matplotlib`, `seaborn`, `ipykernel`, `nbformat`, `nbconvert`) alongside existing `plotly==6.0.1` inside `[dependency-groups] notebooks` ONLY (do NOT touch `dependencies`, `ml`, or `platform`).
- [ ] **Step 2: Sync local `.venv` cleanly with `uv`**
  Run: `uv sync --group ml --group dev --group notebooks --group platform` inside `D:\KiCuoiCung\DATN\financial-intelligence-ml-v3` (verify `finintel` `.venv` imports `matplotlib`, `seaborn`, `nbformat`, `nbconvert`, `ipykernel`, `xgboost`, `shap`, `polars` with exit `0`).
- [ ] **Step 3: Stage read-only audit JSONs for clean `data/metadata/` discovery**
  Copy `v2_combined_ablation_summary.json` and `t55a_annual_685_summary.json` from `.superpowers/sdd/ml-v3/sandbox/` to `D:\KiCuoiCung\DATN\financial-intelligence\data\metadata\ml_audits\` (verify SHA-256 parity; zero modification to `data/lakehouse/`).
- [ ] **Step 4: Verify no regression on platform-only tests**
  Run: `pytest tests/unit/test_option_b_dagster.py -v`
  Expected: `11 passed, 1 skipped`, `0` failed.
- [ ] **Step 5: Commit dependency update**
  `git add pyproject.toml uv.lock docs/superpowers/specs/2026-12-06-ml-academic-notebook-design.md docs/superpowers/plans/2026-12-06-ml-academic-notebook.md`
  `git commit -m "build(notebooks): add academic visualization and jupyter dependencies plus design/plan docs"`

---

### Task 2: Author the Single Clean 10-Section Academic Notebook (Modular, Clean Code, Dual Local/Colab)

**Files:**
- Create: `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`
- Create: `tests/unit/test_ml_academic_notebook_contract.py`

**Interfaces:**
- Consumes: `finintel.ml.supervised.train` (`V2_PARSIMONIOUS_MULTIMODAL_FEATURES`, `SECTOR_ADJUSTED_FEATURES`, `MONOTONE_CONSTRAINTS`, `run_expanding_walk_forward_evaluation`, `train_distress_model`, `select_champion_model`, `compute_taxonomy_drift_psi`, `compute_train_test_feature_drift_summary`), `finintel.ml.supervised.temporal_split` (`attach_multimodal_features_for_serving`, `build_pit_ml_splits`), `finintel.ml.supervised.explain` (`explain_distress`, `explain_global_importance`, `get_feature_display_names`), `finintel.ml.tables` (`_compute_training_artifact_sha256`), `finintel.analytics.ratios` (`prepare_periods`, `calculate_ratios`), `finintel.quality.gate1` (`run_quality_gate_1`), `finintel.normalization.supplement_merge` (`merge_supplementary_facts`).
- Produces: Executed `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` with 10 structured academic Markdown sections, LaTeX equations, 13 `300 DPI` publication-grade charts, clean Pandas/LaTeX tables, and embedded verification outputs.

- [ ] **Step 1: Write RED structural & execution-contract test in `tests/unit/test_ml_academic_notebook_contract.py`**
  Pin all Review Focus checks:
  - `test_academic_notebook_exists_and_has_valid_nbformat` (asserts exact path `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`, valid `nbformat` v4, sole `.ipynb` in `notebooks/`).
  - `test_academic_notebook_structure_colab_hook_and_clean_code` (asserts all 10 Markdown section headings exist, `'google.colab'` detection present in Cell 1, zero duplicate `import matplotlib` across cells, zero `mock`/`unittest.mock` usage, `ruff check` passes on extracted code cells).
  - `test_academic_notebook_executed_outputs_figures_and_production_parity` (asserts every code cell has sequential `execution_count` `1..N`, zero error outputs, `>= 13` embedded `image/png` figures each `> 10 KB`, embedded output contains exact production `artifact_sha256` `5d15e497be7857954f815a87e6f7140f89c8dccd0468eefa6293e9ef216ff53c`, `v2_parsimonious_multimodal`, `prior_adjusted_recent8q`, `XGBoost`, and TreeSHAP additivity & `0` English leak verification pass).
- [ ] **Step 2: Run test to witness RED**
  Run: `pytest tests/unit/test_ml_academic_notebook_contract.py -v`
  Expected: FAIL (`AssertionError: Notebook does not exist`).
- [ ] **Step 3: Construct `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` cleanly via `nbformat`**
  Implement all 10 academic sections cleanly with zero redundant boilerplate:
  - **Cell 0 (Title & Abstract Markdown):** Academic title, author/project metadata, executive summary, CRISP-DM + AFML methodology table, key literature citations.
  - **Section 1 (Setup & Global Academic Plot Helpers):** Single clean import cell (Local vs Google Colab Ultra auto-detection, deterministic env setup, environment version table, global `matplotlib` `300 DPI` `DejaVu Sans` theme, Okabe-Ito/Navy-Slate-Coral colorblind-safe palette, compact reusable formatting helpers).
  - **Section 2 (Data Understanding & EDA — 685 Real Issuers):** Real parquet load + `merge_supplementary_facts` + `run_quality_gate_1` + universe/exchange/ICB/coverage table + **Fig 1** (Universe & Quarterly vs Annual-only UPCOM) + **Fig 2** (28-Feature Missingness Profile).
  - **Section 3 (Label Engineering `Mode B` & PIT Audit):** LaTeX definition of $(a_t, a_t+365\text{d}]$, `FIRST_ENTRY` vs `CONTINUATION`, 786,587-headline audit summary + **Fig 3** (Event Type Composition & Annual Prevalence `2018–2025`).
  - **Section 4 (28-Feature Multimodal Engineering & PIT Preprocessing):** Live `prepare_periods` -> `calculate_ratios` -> `attach_multimodal_features_for_serving` -> 5-block feature & monotone-constraint table + **Fig 4** (28×28 Spearman Correlation Clustered Heatmap) + **Fig 5** (Distressed vs Healthy Distributions for 6 Key Multimodal Signals).
  - **Section 5 (Purged Expanding Walk-Forward Protocol):** Formal anti-leakage guarantees (`365d` purge, B-06 `test_end+120d`, B-07 LOO, `EXACT 2021` fail-closed) + **Fig 6** (Walk-Forward `2022–2025` Timeline Gantt Chart).
  - **Section 6 (Model Training, Benchmarking & Champion Selection, `n_bootstrap=1000`):** Live `run_expanding_walk_forward_evaluation(..., features=V2_PARSIMONIOUS_MULTIMODAL_FEATURES, prior_shift_calibration="prior_adjusted_recent8q", n_bootstrap=1000, strict_years=False, return_pooled_scores=True)` + `select_champion_model` + All OOS / True Unseen / Per-Year / Per-Event-Type summary tables + clean LaTeX table output + **Fig 7** (Pooled OOS PR-AUC with prevalence baseline & ROC-AUC) + **Fig 8** (Per-Year `2022–2025` Trajectory + Confusion Matrix & Threshold–P/R/F2 Curve).
  - **Section 7 (Calibration Platt + Saerens 2002 & Risk Tiers `R1–R5`):** Bayes prior-shift LaTeX formula + `raw_platt` vs `prior_adjusted_recent8q` vs `sld_em` comparison table + **Fig 9** (Reliability Diagram with density histogram + `R1–R5` Empirical Event Rate & Lift Chart).
  - **Section 8 (Multimodal Ablation Study & Before/After Remediation Audit):** Read verified real Gate 8B ablation + pre-refactor V2 comparison + **Fig 10** (Paired `ΔPR-AUC` 95% CI Forest Plot & All-vs-Unseen Comparison).
  - **Section 9 (Exact TreeSHAP Explainability & Real Vietnamese Case Studies):** Live `train_distress_model` on production split (`as_of=2026-11-22`), assert exact `artifact_sha256` parity (`5d15e497...`), float32 additivity `< 1e-5`, and `0` English leaks + **Fig 11** (Global TreeSHAP Beeswarm & Mean `|SHAP|` Bar in Vietnamese) + **Fig 12** (Local TreeSHAP Waterfall: High-Risk Distressed Issuer `HBC`/`DDG` vs Healthy Blue-Chip `FPT`).
  - **Section 10 (SR 11-7 MRM Governance, Coverage, Limitations & Production Verification):** Live `compute_taxonomy_drift_psi` (`TT200 -> TT99`), `compute_train_test_feature_drift_summary`, real `T5.6` Survivorship Bias & `T5.5a` `ANNUAL-685` summary tables + **Fig 13** (`TT200 -> TT99` PSI Bar highlighting `excess_return_12m = 0.2680` vs VAS `< 0.033` + Survivorship by Exchange) + honest academic limitations & future work.
- [ ] **Step 4: Execute Notebook End-to-End ("Restart & Run All" on Real 685-Issuer Data, `n_bootstrap = 1,000`)**
  Run with `POLARS_MAX_THREADS=2`, `FININTEL_DUCKDB_THREADS=2`, `FININTEL_DUCKDB_MEMORY_LIMIT=512MB`:
  `jupyter nbconvert --to notebook --execute --inplace --ExecutePreprocessor.timeout=3600 notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`
  Expected: Exit `0`, zero cell errors, all 13 figures embedded cleanly, `artifact_sha256 == 5d15e497...`.
- [ ] **Step 5: Run Contract Test to Confirm GREEN**
  Run: `pytest tests/unit/test_ml_academic_notebook_contract.py -v`
  Expected: `3 passed`, `0` failed.

---

### Task 3: Visual Figure Quality Audit, Cold Review, Commit/Push `main` & Mirror to Main Repo

**Files:**
- Inspect (read-only): exported temp PNGs of all 13 embedded figures from `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`
- Modify (only if visual/review fix needed): `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`
- Mirror: `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb`

- [ ] **Step 1: Visually inspect all 13 rendered figures**
  Extract the 13 embedded PNGs to scratch dir and inspect them directly via `read_file` to confirm crisp Vietnamese typography, zero overlapping labels/legends, zero clipped titles, publication readability. Fix and re-execute if any figure has a visual defect.
- [ ] **Step 2: Independent Cold Review of Notebook & Contract Test**
  Verify clean code quality, academic rigor (methodology, LaTeX equations, citations, zero hardcoded numbers, zero mock/synthetic shortcuts, Colab compatibility), `ruff check`, and `pytest tests/unit/test_ml_academic_notebook_contract.py -v` PASS.
- [ ] **Step 3: Commit on `feat/ml-v3-remediation`, Push & FF-Merge `main` (`origin/main`), and Mirror to Primary Repo Folder**
  - Commit `notebooks/FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` & `tests/unit/test_ml_academic_notebook_contract.py` in worktree (`feat/ml-v3-remediation`).
  - Push `origin/feat/ml-v3-remediation`, strict FF-update `main`, and push `origin/main` (leaving `D:\KiCuoiCung\DATN\financial-intelligence` untouched on `mobile-ui`!).
  - Copy the final executed `.ipynb` into `D:\KiCuoiCung\DATN\financial-intelligence\notebooks\FinIntel_ML_v3_Distress_Prediction_Academic_Pipeline.ipynb` so `notebooks/` exists directly sibling to `frontend/` in your active workspace immediately!

"""Deterministic audit of the Port 1 regulatory headline classifier (T1.3).

Reads the raw archived headlines under ``data/universe_600_800/raw_regulatory/``
(read-only), rebuilds the Port 1 ledger with the current classifier, and reports:

- stage counts (``FIRST_ENTRY`` / ``ESCALATION`` / ``CONTINUATION``) by
  ``event_type`` and year;
- suspected leftover removal phrases (``ra khỏi`` / ``gỡ bỏ`` / ``dỡ bỏ`` /
  ``thoát khỏi``) still sitting in ``FIRST_ENTRY`` (target ``0``);
- pure ``duy trì`` / ``giữ nguyên`` / ``tiếp tục`` headlines still sitting in
  ``FIRST_ENTRY`` (target ``0``);
- CEO personal-ban headlines still sitting in ``FIRST_ENTRY`` (target ``0``);
- unmatched keyword headlines (contain a distress keyword, are not excluded,
  but classify to ``None``) grouped into top-30 templates;
- silent-drop recovery counts for the five groups T1.1/T1.2 restored.

The script also exports a stratified validation sample (``n_samples`` rows,
40 per stratum by default, ``seed=42``) and can evaluate a hand-labeled CSV
against the classifier's predictions (Precision / Recall / F1 per
``event_type`` and for the ``FIRST_ENTRY`` onset class).

Determinism: file iteration is sorted, sampling is seeded, template ranking
breaks ties alphabetically, and no wall-clock time or unseeded randomness
enters any output. The script only reads the raw archive and writes reports
to ``--output-dir``. Exit code is ``1`` when a parse error occurred, when no
headlines were loaded at all (fail-closed on an empty archive), or when any
of the three zero-targets is non-zero, after all outputs are written.

T4.5 adds the dual-annotator agreement evaluation for T1.4
(``compute_inter_annotator_agreement`` + ``export_blinded_annotator_frame``):
two independent annotators label the same blinded sample (prompt 06), their
Cohen's κ is measured per Gilardi et al. (2023, *PNAS*), and only the
disagreement / LOW-confidence rows are exported for human review.

Run from the worktree root, for example::

    .venv/bin/python scripts/audit_regulatory_classifier.py \\
        --raw-dir data/universe_600_800/raw_regulatory \\
        --output-dir .superpowers/sdd/ml-v3/label_audit
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import polars as pl

from finintel.exceptions import ContractViolationError
from finintel.storage.schemas import REGULATORY_EVENT_STAGES
from finintel.ingestion.regulatory_events_collector import (
    RawHeadlineCandidate,
    _CONTINUATION_RE,
    _EXCLUDE_PATTERNS,
    _NEW_ENTRY_VERB_RE,
    build_regulatory_events_table,
    classify_regulatory_headline,
    compute_payload_sha256,
    parse_cafef_events_candidates,
    parse_vietcap_news_candidates,
)

# Suspected removal phrases: a FIRST_ENTRY row whose headline carries one of
# these WITHOUT a genuine Port-1 entry verb is a leftover removal onset.
REMOVAL_PHRASES: tuple[str, ...] = ("ra khỏi", "gỡ bỏ", "dỡ bỏ", "thoát khỏi")

# Distress keywords that mark a headline as an unmatched near-miss when the
# classifier returns None and no exclusion pattern fires.
KEYWORDS: tuple[str, ...] = (
    "hạn chế giao dịch",
    "kiểm soát",
    "đình chỉ",
    "hủy niêm yết",
)

# The six strata of the validation sample (PLAN_02 T1.3). Note that
# ADVERSE_OR_DISCLAIMER_AUDIT events are not sampled: the brief fixes six
# strata of 40, and audit-disclaimer events are rare in the archive.
STRATA: tuple[str, ...] = (
    "CONTROL",
    "TRADING_RESTRICTION",
    "SUSPENSION",
    "FORCED_DELISTING",
    "RESOLUTION",
    "UNMATCHED_KEYWORD_NEAR_MISS",
)

AUDIT_KINDS: tuple[str, ...] = ("EVENT", "RESOLUTION", "NONE")
AUDIT_EVENT_TYPES: tuple[str, ...] = (
    "CONTROL",
    "TRADING_RESTRICTION",
    "SUSPENSION",
    "FORCED_DELISTING",
    "ADVERSE_OR_DISCLAIMER_AUDIT",
    "NONE",
)

EXAMPLE_CAP = 50

# Mirror of the executive / insider personal-penalty exclusion in
# regulatory_events_collector.py (_EXCLUDE_PATTERNS). Kept as an explicit
# mirror (not imported) because the exclusion tuple carries no name for it;
# test_audit_classified_ledger_catches_ceo_personal_ban_in_first_entry pins
# the mirror against the real classifier on the PBC headline.
_CEO_PERSONAL_BAN_RE = re.compile(
    r"(?:tổng\s+giám\s+đốc|giám\s+đốc|chủ\s+tịch|thành\s+viên\s+hđqt"
    r"|cổ\s+đông\s+lớn|người\s+nội\s+bộ|cá\s+nhân)"
    r".*?(?:bị\s+phạt|đình\s+chỉ\s+giao\s+dịch)",
    flags=re.IGNORECASE,
)

_UPCOM_TR_NOTIFICATION_RE = re.compile(
    r"thông\s+báo(?:\s+về\s+việc)?\s+hạn\s+chế\s+giao\s+dịch",
    flags=re.IGNORECASE,
)

# Ticker prefixes are upper- or lowercase and may contain digits (G20, A32,
# BT6); the leading letter requirement keeps a bare year ("2024: ...") intact.
_TICKER_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9]{1,5}\s*:\s*")

_VIETCAP_SOURCE_URL = (
    "https://iq.vietcap.com.vn/api/iq-insight-service/v1/news?ticker={ticker}"
)
_CAFEF_SOURCE_URL = (
    "https://cafef.vn/du-lieu/Ajax/Events_RelatedNews_New.aspx?symbol={ticker}"
)

_LABELED_REQUIRED_COLUMNS: tuple[str, ...] = (
    "row_id",
    "ticker",
    "event_date",
    "raw_headline",
    "predicted_kind",
    "predicted_event_type",
    "predicted_is_continuation",
    "gold_kind",
    "gold_event_type",
    "gold_is_continuation",
    "confidence",
)

# Prompt 06 columns: one annotator's labeled frame over the blinded sample.
_ANNOTATOR_REQUIRED_COLUMNS: tuple[str, ...] = (
    "row_id",
    "ticker",
    "event_date",
    "raw_headline",
    "gold_kind",
    "gold_event_type",
    "gold_is_continuation",
    "confidence",
)

# The only columns the annotators may see (prompt 06): no predictions.
_BLINDED_ANNOTATOR_COLUMNS: tuple[str, ...] = (
    "row_id",
    "ticker",
    "event_date",
    "raw_headline",
)

_SAMPLE_SCHEMA = pl.Schema(
    {
        "row_id": pl.String,
        "ticker": pl.String,
        "event_date": pl.Date,
        "raw_headline": pl.String,
        "stratum": pl.String,
        "predicted_kind": pl.String,
        "predicted_event_type": pl.String,
        "predicted_is_continuation": pl.Boolean,
        "source_provider": pl.String,
    }
)


def _template_of(headline: str) -> str:
    """Normalize a headline into a grouping template (ticker prefix stripped)."""
    text = _TICKER_PREFIX_RE.sub("", headline.strip().lower())
    return re.sub(r"\s+", " ", text).strip()


def _ledger_example(row: dict[str, Any]) -> dict[str, Any]:
    event_date = row["event_date"]
    return {
        "issuer_id": row["issuer_id"],
        "event_date": event_date.isoformat()
        if isinstance(event_date, date)
        else str(event_date),
        "event_type": row["event_type"],
        "raw_headline": row["raw_headline"],
    }


def _is_excluded(headline: str) -> bool:
    return any(pat.search(headline) is not None for pat in _EXCLUDE_PATTERNS)


def _first_keyword(headline: str) -> str | None:
    lowered = headline.lower()
    for keyword in KEYWORDS:
        if keyword in lowered:
            return keyword
    return None


def audit_classified_ledger(
    candidates: list[RawHeadlineCandidate] | tuple[RawHeadlineCandidate, ...],
    ledger_df: pl.DataFrame,
) -> dict[str, Any]:
    """Audit a built Port 1 ledger against its raw headline candidates.

    Pure function: no I/O, no mutation. ``candidates`` are the raw headlines
    the ledger was built from; ``ledger_df`` is the validated
    ``regulatory_events`` frame (``REGULATORY_EVENTS_SCHEMA``).
    """
    required = {"issuer_id", "event_date", "event_type", "event_stage", "raw_headline"}
    missing = required - set(ledger_df.columns)
    if missing:
        raise ContractViolationError(
            f"Ledger frame is missing columns: {sorted(missing)}."
        )

    stage_counts: dict[str, dict[str, dict[str, int]]] = {}
    first_entry_rows: list[dict[str, Any]] = []
    for row in ledger_df.iter_rows(named=True):
        stage = str(row["event_stage"])
        if stage not in REGULATORY_EVENT_STAGES:
            raise ContractViolationError(f"Ledger event_stage is unknown: {stage!r}.")
        event_type = str(row["event_type"])
        event_date = row["event_date"]
        if not isinstance(event_date, date):
            raise ContractViolationError(
                f"Ledger event_date is not a date: {event_date!r}."
            )
        year = str(event_date.year)
        stage_counts.setdefault(stage, {}).setdefault(event_type, {}).setdefault(
            year, 0
        )
        stage_counts[stage][event_type][year] += 1
        if stage == "FIRST_ENTRY":
            first_entry_rows.append(row)
    stage_counts = {
        stage: {
            event_type: dict(sorted(years.items()))
            for event_type, years in sorted(types.items())
        }
        for stage, types in sorted(stage_counts.items())
    }

    ordered_first_entries = sorted(
        first_entry_rows,
        key=lambda r: (r["event_date"], r["issuer_id"], r["raw_headline"]),
    )
    removal_examples: list[dict[str, Any]] = []
    duy_tri_examples: list[dict[str, Any]] = []
    ceo_examples: list[dict[str, Any]] = []
    for row in ordered_first_entries:
        headline = str(row["raw_headline"])
        lowered = headline.lower()
        has_entry_verb = _NEW_ENTRY_VERB_RE.search(headline) is not None
        if not has_entry_verb and any(phrase in lowered for phrase in REMOVAL_PHRASES):
            removal_examples.append(_ledger_example(row))
        if not has_entry_verb and _CONTINUATION_RE.search(headline) is not None:
            duy_tri_examples.append(_ledger_example(row))
        if _CEO_PERSONAL_BAN_RE.search(headline) is not None:
            ceo_examples.append(_ledger_example(row))

    recovery: Counter[str] = Counter()
    unmatched: list[tuple[RawHeadlineCandidate, str]] = []
    for cand in candidates:
        headline = cand.raw_headline
        lowered = headline.lower()
        cls = classify_regulatory_headline(
            headline, event_date=cand.event_date, body_text=cand.body_text
        )
        if cls is None:
            keyword = _first_keyword(headline)
            if keyword is not None and not _is_excluded(headline):
                unmatched.append((cand, keyword))
            continue
        if cls.kind == "EVENT" and cls.event_type == "TRADING_RESTRICTION":
            if _UPCOM_TR_NOTIFICATION_RE.search(headline) is not None:
                recovery["upcom_tr_notification"] += 1
        if cls.kind == "EVENT" and cls.event_type == "CONTROL":
            if "diện bị kiểm soát" in lowered:
                recovery["dien_bi_kiem_soat"] += 1
            if "điện kiểm soát" in lowered:
                recovery["dien_typo_dien_kiem_soat"] += 1
        if cls.kind == "RESOLUTION":
            if "dỡ bỏ" in lowered:
                recovery["do_bo_resolution"] += 1
            if cls.event_type == "CONTROL" and "ra khỏi diện bị kiểm soát" in lowered:
                recovery["ra_khoi_dien_bi_kiem_soat_resolution"] += 1

    keyword_counts: Counter[str] = Counter()
    template_groups: dict[str, list[RawHeadlineCandidate]] = {}
    for cand, keyword in unmatched:
        keyword_counts[keyword] += 1
        template_groups.setdefault(_template_of(cand.raw_headline), []).append(cand)
    top_templates: list[dict[str, Any]] = []
    for template, items in sorted(
        template_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])
    )[:30]:
        ordered_items = sorted(
            items, key=lambda c: (c.event_date, c.ticker, c.raw_headline)
        )
        example = ordered_items[0]
        top_templates.append(
            {
                "template": template,
                "count": len(items),
                "example_headline": example.raw_headline,
                "example_ticker": example.ticker,
                "example_event_date": example.event_date.isoformat(),
            }
        )

    return {
        "total_candidates": len(candidates),
        "total_ledger_rows": ledger_df.height,
        "stage_counts_by_type_and_year": stage_counts,
        "removal_in_first_entry": len(removal_examples),
        "removal_in_first_entry_examples": removal_examples[:EXAMPLE_CAP],
        "pure_duy_tri_in_first_entry": len(duy_tri_examples),
        "pure_duy_tri_in_first_entry_examples": duy_tri_examples[:EXAMPLE_CAP],
        "ceo_personal_ban_in_first_entry": len(ceo_examples),
        "ceo_personal_ban_in_first_entry_examples": ceo_examples[:EXAMPLE_CAP],
        "unmatched_keyword_headlines": len(unmatched),
        "unmatched_keyword_by_keyword": dict(sorted(keyword_counts.items())),
        "unmatched_top_templates": top_templates,
        "silent_drop_recovery": {
            "upcom_tr_notification": recovery["upcom_tr_notification"],
            "dien_bi_kiem_soat": recovery["dien_bi_kiem_soat"],
            "dien_typo_dien_kiem_soat": recovery["dien_typo_dien_kiem_soat"],
            "do_bo_resolution": recovery["do_bo_resolution"],
            "ra_khoi_dien_bi_kiem_soat_resolution": recovery[
                "ra_khoi_dien_bi_kiem_soat_resolution"
            ],
        },
    }


def _classify_stratum(
    cand: RawHeadlineCandidate,
) -> tuple[str, str, str, bool] | None:
    """Assign a candidate to one of the six sample strata, or None.

    Returns ``(stratum, predicted_kind, predicted_event_type,
    predicted_is_continuation)``. ``ADVERSE_OR_DISCLAIMER_AUDIT`` events fit
    none of the six brief strata and are skipped (documented, not silent:
    the CLI reports the per-stratum counts).
    """
    cls = classify_regulatory_headline(
        cand.raw_headline, event_date=cand.event_date, body_text=cand.body_text
    )
    if cls is None:
        if _first_keyword(cand.raw_headline) is not None and not _is_excluded(
            cand.raw_headline
        ):
            return ("UNMATCHED_KEYWORD_NEAR_MISS", "NONE", "NONE", False)
        return None
    if cls.kind == "RESOLUTION":
        return ("RESOLUTION", cls.kind, cls.event_type, cls.is_continuation)
    if cls.event_type in (
        "CONTROL",
        "TRADING_RESTRICTION",
        "SUSPENSION",
        "FORCED_DELISTING",
    ):
        return (cls.event_type, cls.kind, cls.event_type, cls.is_continuation)
    return None


def export_stratified_validation_sample(
    candidates: list[RawHeadlineCandidate] | tuple[RawHeadlineCandidate, ...],
    *,
    n_samples: int = 240,
    seed: int = 42,
) -> pl.DataFrame:
    """Build a deterministic stratified validation sample from candidates.

    ``n_samples // 6`` rows per stratum (40 by default); ``n_samples`` must
    be divisible by 6 (otherwise the remainder would be silently dropped).
    Strata with fewer candidates contribute all of them. Rows within a
    stratum are sorted by ``(event_date, ticker, raw_headline)`` before a
    seeded sample is drawn, so the same input and seed always produce the
    same frame. The returned frame carries the classifier's predictions so
    the coordinator can join hand labels back for evaluation; the CLI writes
    a blinded CSV without the prediction columns for the annotators
    (prompt 06).
    """
    if n_samples <= 0:
        raise ContractViolationError("n_samples must be positive.")
    if n_samples % len(STRATA) != 0:
        raise ContractViolationError(
            f"n_samples must be divisible by the number of strata ({len(STRATA)})."
        )
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ContractViolationError("seed must be an int.")
    per_stratum = n_samples // len(STRATA)
    if per_stratum <= 0:
        raise ContractViolationError("n_samples is too small to cover all six strata.")

    buckets: dict[str, list[dict[str, Any]]] = {s: [] for s in STRATA}
    for cand in candidates:
        assigned = _classify_stratum(cand)
        if assigned is None:
            continue
        stratum, kind, event_type, is_continuation = assigned
        buckets[stratum].append(
            {
                "ticker": cand.ticker,
                "event_date": cand.event_date,
                "raw_headline": cand.raw_headline,
                "stratum": stratum,
                "predicted_kind": kind,
                "predicted_event_type": event_type,
                "predicted_is_continuation": is_continuation,
                "source_provider": cand.source_provider,
            }
        )

    frames: list[pl.DataFrame] = []
    for stratum in STRATA:
        rows = sorted(
            buckets[stratum],
            key=lambda r: (r["event_date"], r["ticker"], r["raw_headline"]),
        )
        if not rows:
            continue
        frame = pl.DataFrame(
            rows,
            schema={
                name: dtype
                for name, dtype in _SAMPLE_SCHEMA.items()
                if name != "row_id"
            },
        )
        if frame.height > per_stratum:
            frame = frame.sample(per_stratum, seed=seed, shuffle=True)
        frame = frame.sort(["event_date", "ticker", "raw_headline"])
        frame = frame.with_columns(
            pl.Series(
                "row_id",
                [f"{stratum}-{i + 1:03d}" for i in range(frame.height)],
                dtype=pl.String,
            )
        )
        frames.append(frame.select(list(_SAMPLE_SCHEMA.keys())))
    if not frames:
        return pl.DataFrame(schema=_SAMPLE_SCHEMA)
    return pl.concat(frames, how="vertical")


def _as_bool(value: object, *, column: str, row_id: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered == "true":
            return True
        if lowered == "false":
            return False
    raise ContractViolationError(
        f"Row {row_id}: {column} must be true/false, got {value!r}."
    )


def _prf(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp > 0 else 0.0
    recall = tp / (tp + fn) if tp + fn > 0 else 0.0
    f1 = (
        2 * precision * recall / (precision + recall) if precision + recall > 0 else 0.0
    )
    return {"precision": precision, "recall": recall, "f1": f1}


def evaluate_hand_labeled_csv(labeled_csv: Path) -> dict[str, Any]:
    """Score a hand-labeled CSV against the classifier's predictions.

    The CSV must carry both the gold labels (``gold_kind``,
    ``gold_event_type``, ``gold_is_continuation``, ``confidence`` per
    prompt 06) and the predictions (``predicted_kind``,
    ``predicted_event_type``, ``predicted_is_continuation``) so the
    coordinator can join the blinded annotations back before calling this.
    Returns per-``event_type`` Precision / Recall / F1, the ``FIRST_ENTRY``
    onset-class metrics (gold ``EVENT`` with ``is_continuation=False`` vs
    predicted likewise), and the exact-match accuracy over the
    ``(kind, event_type, is_continuation)`` triple. Fail-closed on missing
    columns, empty files, or out-of-vocabulary labels.
    """
    if not labeled_csv.is_file():
        raise ContractViolationError(f"Hand-labeled CSV not found: {labeled_csv}")
    try:
        frame = pl.read_csv(labeled_csv)
    except Exception as exc:
        raise ContractViolationError(
            f"Cannot read hand-labeled CSV {labeled_csv}: {exc}."
        ) from exc
    missing = [c for c in _LABELED_REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        raise ContractViolationError(f"Hand-labeled CSV is missing columns: {missing}.")
    if frame.height == 0:
        raise ContractViolationError("Hand-labeled CSV has no rows.")

    gold_types: set[str] = set()
    pred_types: set[str] = set()
    seen_row_ids: set[str] = set()
    exact_matches = 0
    first_tp = first_fp = first_fn = 0
    confusion: Counter[tuple[str, str]] = Counter()
    for row in frame.iter_rows(named=True):
        row_id = str(row["row_id"])
        if row_id in seen_row_ids:
            raise ContractViolationError(
                f"Hand-labeled CSV has a duplicate row_id: {row_id!r}."
            )
        seen_row_ids.add(row_id)
        pred_kind = str(row["predicted_kind"])
        pred_type = str(row["predicted_event_type"])
        pred_cont = _as_bool(
            row["predicted_is_continuation"],
            column="predicted_is_continuation",
            row_id=row_id,
        )
        gold_kind = str(row["gold_kind"])
        gold_type = str(row["gold_event_type"])
        gold_cont = _as_bool(
            row["gold_is_continuation"],
            column="gold_is_continuation",
            row_id=row_id,
        )
        if pred_kind not in AUDIT_KINDS or gold_kind not in AUDIT_KINDS:
            raise ContractViolationError(
                f"Row {row_id}: kind must be one of {AUDIT_KINDS}."
            )
        if pred_type not in AUDIT_EVENT_TYPES or gold_type not in AUDIT_EVENT_TYPES:
            raise ContractViolationError(
                f"Row {row_id}: event_type must be one of {AUDIT_EVENT_TYPES}."
            )
        if (pred_kind == "NONE") != (pred_type == "NONE"):
            raise ContractViolationError(
                f"Row {row_id}: NONE kind and NONE event_type must agree."
            )
        if (gold_kind == "NONE") != (gold_type == "NONE"):
            raise ContractViolationError(
                f"Row {row_id}: NONE kind and NONE event_type must agree."
            )
        if str(row["confidence"]) not in ("HIGH", "LOW"):
            raise ContractViolationError(
                f"Row {row_id}: confidence must be HIGH or LOW."
            )
        gold_types.add(gold_type)
        pred_types.add(pred_type)
        confusion[(gold_type, pred_type)] += 1
        if pred_kind == gold_kind and pred_type == gold_type and pred_cont == gold_cont:
            exact_matches += 1
        gold_first = gold_kind == "EVENT" and not gold_cont
        pred_first = pred_kind == "EVENT" and not pred_cont
        if gold_first and pred_first:
            first_tp += 1
        elif pred_first:
            first_fp += 1
        elif gold_first:
            first_fn += 1

    per_event_type: dict[str, dict[str, float | int]] = {}
    for event_type in sorted(gold_types | pred_types):
        tp = confusion[(event_type, event_type)]
        fp = sum(
            count
            for (gold, pred), count in confusion.items()
            if pred == event_type and gold != event_type
        )
        fn = sum(
            count
            for (gold, pred), count in confusion.items()
            if gold == event_type and pred != event_type
        )
        per_event_type[event_type] = {
            **_prf(tp, fp, fn),
            "support_gold": tp + fn,
            "support_pred": tp + fp,
        }
    first_entry = {
        **_prf(first_tp, first_fp, first_fn),
        "support_gold": first_tp + first_fn,
        "support_pred": first_tp + first_fp,
    }
    return {
        "total_rows": frame.height,
        "accuracy_exact": exact_matches / frame.height,
        "per_event_type": per_event_type,
        "first_entry": first_entry,
    }


def _cohen_kappa(a: list[str], b: list[str]) -> float:
    """Cohen's κ for two equal-length label lists: (p_o − p_e) / (1 − p_e).

    Degenerate case: when both annotators use a single category, p_e == 1
    and κ is 0/0 (``sklearn.metrics.cohen_kappa_score`` returns nan there);
    this implementation defines κ = 1.0 for perfect agreement instead of
    propagating nan into the T1.4 report.
    """
    n = len(a)
    observed = sum(1 for x, y in zip(a, b, strict=True) if x == y) / n
    counts_a: Counter[str] = Counter(a)
    counts_b: Counter[str] = Counter(b)
    expected = sum(
        (counts_a[cat] / n) * (counts_b[cat] / n)
        for cat in set(counts_a) | set(counts_b)
    )
    if expected == 1.0:
        return 1.0
    return (observed - expected) / (1.0 - expected)


def export_blinded_annotator_frame(sample: pl.DataFrame) -> pl.DataFrame:
    """Return the blinded annotator view of a validation sample frame.

    Exactly the columns the annotators may see (prompt 06): ``row_id``,
    ``ticker``, ``event_date``, ``raw_headline``. Prediction columns are
    dropped by selection, never copied — both T1.4 annotator exports are
    built from this frame so no classifier prediction can leak.
    """
    missing = [c for c in _BLINDED_ANNOTATOR_COLUMNS if c not in sample.columns]
    if missing:
        raise ContractViolationError(
            f"Sample frame is missing blinded columns: {missing}."
        )
    return sample.select(list(_BLINDED_ANNOTATOR_COLUMNS))


def compute_inter_annotator_agreement(
    df_a: pl.DataFrame,
    df_b: pl.DataFrame,
    *,
    output_path: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Compare two independent annotators' labels (prompt 06, T1.4) and
    triage disagreements for human review (Gilardi et al. 2023, *PNAS*).

    ``df_a`` / ``df_b`` are the annotators' labeled frames over the SAME
    blinded sample (prompt 06 columns: ``row_id``, ``ticker``,
    ``event_date``, ``raw_headline``, ``gold_kind``, ``gold_event_type``,
    ``gold_is_continuation``, ``confidence``). Returns Cohen's κ for
    ``gold_kind`` and ``gold_event_type``, the exact-agreement rate over
    the (kind, event_type, is_continuation) triple, the disagreement count,
    and writes ``disagreements_for_human_review.csv`` (default: that name
    in the current working directory, or ``output_path`` when given) with
    ONLY the rows where A ≠ B on kind, event_type, OR is_continuation, or
    where either annotator marked ``confidence == "LOW"`` (R8: an
    is_continuation mismatch changes the stage, hence the Mode B target,
    so it is triaged like any other disagreement). Refuses to overwrite
    an existing file unless ``overwrite=True``.

    Fail-closed: mismatched row sets, duplicate row_ids, unknown labels,
    NONE kind/type mismatch, non-HIGH/LOW confidence, headline mismatch
    for a shared row_id, RESOLUTION/NONE with is_continuation=True,
    non-``pl.Date`` event_date, or any non-annotator column in the
    inputs all raise ``ContractViolationError``.
    """
    for name, frame in (("A", df_a), ("B", df_b)):
        missing = [c for c in _ANNOTATOR_REQUIRED_COLUMNS if c not in frame.columns]
        if missing:
            raise ContractViolationError(
                f"Annotator {name} frame is missing columns: {missing}."
            )
        extra = [c for c in frame.columns if c not in _ANNOTATOR_REQUIRED_COLUMNS]
        if extra:
            raise ContractViolationError(
                f"Annotator {name} frame has non-annotator columns: {extra}."
            )
        if frame.height == 0:
            raise ContractViolationError(f"Annotator {name} frame has no rows.")
        if frame["row_id"].is_duplicated().any():
            raise ContractViolationError(
                f"Annotator {name} frame has a duplicate row_id."
            )
        if frame["event_date"].dtype != pl.Date:
            raise ContractViolationError(
                f"Annotator {name} frame event_date must be pl.Date, "
                f"got {frame['event_date'].dtype}."
            )

    ids_a = set(df_a["row_id"].to_list())
    ids_b = set(df_b["row_id"].to_list())
    if ids_a != ids_b:
        raise ContractViolationError(
            "Annotator row_id sets differ: "
            f"only in A: {sorted(ids_a - ids_b)[:5]}, "
            f"only in B: {sorted(ids_b - ids_a)[:5]}."
        )

    rows_a = {
        str(row["row_id"]): row for row in df_a.sort("row_id").iter_rows(named=True)
    }
    rows_b = {
        str(row["row_id"]): row for row in df_b.sort("row_id").iter_rows(named=True)
    }
    kinds_a: list[str] = []
    kinds_b: list[str] = []
    types_a: list[str] = []
    types_b: list[str] = []
    exact_matches = 0
    disagreements: list[dict[str, Any]] = []
    for row_id in sorted(ids_a):
        row_a = rows_a[row_id]
        row_b = rows_b[row_id]
        for column in ("ticker", "event_date", "raw_headline"):
            if str(row_a[column]) != str(row_b[column]):
                raise ContractViolationError(
                    f"Row {row_id}: annotators disagree on {column!r} — "
                    "both must label the same blinded sample."
                )
        kind_a = str(row_a["gold_kind"])
        kind_b = str(row_b["gold_kind"])
        type_a = str(row_a["gold_event_type"])
        type_b = str(row_b["gold_event_type"])
        cont_a = _as_bool(
            row_a["gold_is_continuation"],
            column="gold_is_continuation",
            row_id=row_id,
        )
        cont_b = _as_bool(
            row_b["gold_is_continuation"],
            column="gold_is_continuation",
            row_id=row_id,
        )
        conf_a = str(row_a["confidence"])
        conf_b = str(row_b["confidence"])
        for side, kind, event_type, cont, conf in (
            ("A", kind_a, type_a, cont_a, conf_a),
            ("B", kind_b, type_b, cont_b, conf_b),
        ):
            if kind not in AUDIT_KINDS:
                raise ContractViolationError(
                    f"Row {row_id}: annotator {side} kind must be one of {AUDIT_KINDS}."
                )
            if event_type not in AUDIT_EVENT_TYPES:
                raise ContractViolationError(
                    f"Row {row_id}: annotator {side} event_type must be one of "
                    f"{AUDIT_EVENT_TYPES}."
                )
            if (kind == "NONE") != (event_type == "NONE"):
                raise ContractViolationError(
                    f"Row {row_id}: annotator {side} NONE kind and NONE "
                    "event_type must agree."
                )
            if kind in ("RESOLUTION", "NONE") and cont:
                raise ContractViolationError(
                    f"Row {row_id}: annotator {side} {kind} cannot have "
                    "is_continuation=True (a resolution is not a "
                    "continuation; NONE has no event)."
                )
            if conf not in ("HIGH", "LOW"):
                raise ContractViolationError(
                    f"Row {row_id}: annotator {side} confidence must be HIGH or LOW."
                )
        kinds_a.append(kind_a)
        kinds_b.append(kind_b)
        types_a.append(type_a)
        types_b.append(type_b)
        if kind_a == kind_b and type_a == type_b and cont_a == cont_b:
            exact_matches += 1
        reasons: list[str] = []
        if kind_a != kind_b:
            reasons.append("kind")
        if type_a != type_b:
            reasons.append("event_type")
        if cont_a != cont_b:
            reasons.append("is_continuation")
        if conf_a == "LOW":
            reasons.append("low_confidence_a")
        if conf_b == "LOW":
            reasons.append("low_confidence_b")
        if (
            kind_a != kind_b
            or type_a != type_b
            or cont_a != cont_b
            or conf_a == "LOW"
            or conf_b == "LOW"
        ):
            disagreements.append(
                {
                    "row_id": row_id,
                    "ticker": str(row_a["ticker"]),
                    "event_date": row_a["event_date"],
                    "raw_headline": str(row_a["raw_headline"]),
                    "kind_a": kind_a,
                    "event_type_a": type_a,
                    "is_continuation_a": cont_a,
                    "confidence_a": conf_a,
                    "kind_b": kind_b,
                    "event_type_b": type_b,
                    "is_continuation_b": cont_b,
                    "confidence_b": conf_b,
                    "disagreement_reason": ";".join(reasons),
                }
            )

    total_rows = len(ids_a)
    target = output_path or Path("disagreements_for_human_review.csv")
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists() and not overwrite:
        raise ContractViolationError(
            f"Refusing to overwrite existing disagreements file: {target}. "
            "Pass overwrite=True to replace it."
        )
    pl.DataFrame(
        disagreements,
        schema={
            "row_id": pl.String,
            "ticker": pl.String,
            "event_date": pl.Date,
            "raw_headline": pl.String,
            "kind_a": pl.String,
            "event_type_a": pl.String,
            "is_continuation_a": pl.Boolean,
            "confidence_a": pl.String,
            "kind_b": pl.String,
            "event_type_b": pl.String,
            "is_continuation_b": pl.Boolean,
            "confidence_b": pl.String,
            "disagreement_reason": pl.String,
        },
    ).write_csv(target)
    return {
        "total_rows": total_rows,
        "cohen_kappa_kind": _cohen_kappa(kinds_a, kinds_b),
        "cohen_kappa_event_type": _cohen_kappa(types_a, types_b),
        "exact_agreement_rate": exact_matches / total_rows,
        "disagreement_count": len(disagreements),
        "disagreements_path": str(target),
    }


def _load_candidates(
    raw_dir: Path,
) -> tuple[list[RawHeadlineCandidate], list[dict[str, str]]]:
    """Load every raw headline under ``raw_dir`` (read-only).

    Returns ``(candidates, parse_errors)``; unparsable files are recorded,
    not silently skipped, and the caller fails closed on them.
    """
    if not raw_dir.is_dir():
        raise ContractViolationError(f"Raw regulatory dir not found: {raw_dir}")
    candidates: list[RawHeadlineCandidate] = []
    parse_errors: list[dict[str, str]] = []
    vietcap_dir = raw_dir / "vietcap_iq"
    if vietcap_dir.is_dir():
        for path in sorted(vietcap_dir.glob("*.json")):
            ticker = path.stem.split("_")[0]
            content = path.read_bytes()
            try:
                parsed, _ = parse_vietcap_news_candidates(
                    ticker,
                    content,
                    source_url=_VIETCAP_SOURCE_URL.format(ticker=ticker),
                    payload_sha256=compute_payload_sha256(content),
                )
            except ContractViolationError as exc:
                parse_errors.append({"file": str(path), "error": str(exc)})
                continue
            candidates.extend(parsed)
    cafef_dir = raw_dir / "cafef_events"
    if cafef_dir.is_dir():
        for path in sorted(cafef_dir.glob("*.html")):
            ticker = path.stem.split("_")[0]
            content = path.read_bytes()
            try:
                parsed = parse_cafef_events_candidates(
                    ticker,
                    content,
                    source_url=_CAFEF_SOURCE_URL.format(ticker=ticker),
                    payload_sha256=compute_payload_sha256(content),
                )
            except ContractViolationError as exc:
                parse_errors.append({"file": str(path), "error": str(exc)})
                continue
            candidates.extend(parsed)
    return candidates, parse_errors


def main(argv: list[str] | None = None) -> int:
    """CLI entry point: audit the full raw archive and export the sample."""
    parser = argparse.ArgumentParser(
        description="Deterministic audit of the Port 1 regulatory headline "
        "classifier over the full raw archive."
    )
    parser.add_argument("--raw-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--n-samples", type=int, default=240)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    raw_dir: Path = args.raw_dir
    output_dir: Path = args.output_dir
    candidates_raw, parse_errors = _load_candidates(raw_dir)
    seen: set[tuple[str, date, str]] = set()
    candidates: list[RawHeadlineCandidate] = []
    for cand in candidates_raw:
        key = (cand.issuer_id, cand.event_date, cand.raw_headline)
        if key in seen:
            continue
        seen.add(key)
        candidates.append(cand)
    if not candidates:
        # Fail closed: on an empty archive the three zero-targets are
        # vacuously 0, so without this guard a mistyped --raw-dir would
        # print "AUDIT PASSED" and exit 0. Raise before building the ledger
        # or writing any outputs.
        raise ContractViolationError(
            f"No raw regulatory headlines loaded from {raw_dir}; refusing "
            "to report a vacuous AUDIT PASSED."
        )

    ledger_df = build_regulatory_events_table(candidates)
    report = audit_classified_ledger(candidates, ledger_df)
    report["total_candidates_raw"] = len(candidates_raw)
    report["duplicate_candidates_removed"] = len(candidates_raw) - len(candidates)
    report["parse_errors"] = parse_errors
    report["parse_error_count"] = len(parse_errors)

    sample = export_stratified_validation_sample(
        candidates, n_samples=args.n_samples, seed=args.seed
    )
    report["validation_sample_rows"] = sample.height
    report["validation_sample_by_stratum"] = {
        stratum: int(sample.filter(pl.col("stratum") == stratum).height)
        for stratum in STRATA
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "audit_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )
    blinded = sample.select(["row_id", "ticker", "event_date", "raw_headline"])
    blinded.write_csv(output_dir / "validation_sample_blinded.csv")
    sample.write_parquet(output_dir / "validation_sample_predictions.parquet")

    recovery = report["silent_drop_recovery"]
    print(f"candidates: raw={len(candidates_raw)} deduped={len(candidates)}")
    print(f"ledger rows: {report['total_ledger_rows']}")
    print(
        "zero-targets: removal_in_first_entry="
        f"{report['removal_in_first_entry']} "
        f"pure_duy_tri_in_first_entry={report['pure_duy_tri_in_first_entry']} "
        f"ceo_personal_ban_in_first_entry={report['ceo_personal_ban_in_first_entry']}"
    )
    print(f"silent-drop recovery: {recovery}")
    print(
        "unmatched keyword headlines: "
        f"{report['unmatched_keyword_headlines']} "
        f"(by keyword: {report['unmatched_keyword_by_keyword']})"
    )
    for item in report["unmatched_top_templates"][:5]:
        print(f"  top template x{item['count']}: {item['template']}")
    print(
        f"validation sample: {sample.height} rows "
        f"{report['validation_sample_by_stratum']}"
    )
    if parse_errors:
        print(f"parse errors: {len(parse_errors)} (see audit_report.json)")
    violations = (
        report["removal_in_first_entry"]
        + report["pure_duy_tri_in_first_entry"]
        + report["ceo_personal_ban_in_first_entry"]
    )
    if parse_errors or violations:
        print(
            "AUDIT FAILED: parse errors or leftover noise in FIRST_ENTRY; "
            "see audit_report.json for the full findings."
        )
        return 1
    print("AUDIT PASSED: all three zero-targets are 0.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Hardened Symbolic Certifier (0 LLM) for pre-interrupt and final certification (B-07).

Enforces 5 deterministic verification gates BEFORE ``interrupt()`` AND before final
persistence:
1. Structured ``AtomicClaim`` numeric grounding (``math.isclose(rel_tol=1e-4, abs_tol=1e-6)``,
   exact sign & unit-family match, finite non-null on quantitative categories).
2. Display-unit half-ULP Vietnamese prose numeric scanner (ordered non-metric allowlist,
   Unicode minus ``U+2212``, accounting parentheses ``(123,4)``, units ``%``, ``điểm %``/``pp``,
   ``bps``, ``tỷ``, ``triệu``, ``lần``, ``abs(printed - expected_disp) <= max(0.55 * 10**-dp,
   abs(expected_disp) * 1e-4) + 1e-9``).
3. Exact ``PDF_MANAGEMENT_CLAIM`` quote grounding (whitespace/case-normalized exact
   substring + 100% identical digit sequences against scrubbed page text — never fuzzy).
4. Temporal PIT causality (``as_of_date <= run_as_of``), valid ``filing_ids``, and
   mandatory domain abstentions (``fx_debt_exposure``, ``merton_dtd``, ``corporate_bond_signals``,
   ``SCANNED_PDF_PII_POLICY``, ``PDF_UNAVAILABLE``).
5. Shared ``domain/compliance_guard.py`` (NFKC/Cf/Markdown + VN accented/ASCII/EN Decree 88
   & Law 56 bans + zero raw ``BS_*``/``RF_*``/``finintel_*`` technical token leaks).

Verified Sources:
- Spec v3 §6.5, Blocker B-07.
- ``src/finintel/domain/compliance_guard.py`` & ``src/finintel/agents/schemas.py``.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from finintel.agents.schemas import (
    AbstentionItem,
    AtomicClaim,
    CertifiedForensicDossier,
    DraftForensicDossier,
    ExecutionMode,
    PdfForensicExtract,
    VerifierStatus,
)
from finintel.domain.compliance import COMPLIANCE_DISCLAIMER_VI
from finintel.domain.compliance_guard import (
    check_compliance,
    sanitize_user_facing_text_vi,
)

QUANTITATIVE_CATEGORIES: frozenset[str] = frozenset(
    {"NUMERIC_RATIO", "STRESS_THRESHOLD", "ML_SHAP_DRIVER"}
)

_UNIT_FAMILIES: dict[str, str] = {
    "RATIO": "RATIO",
    "PCT": "PCT",
    "PP": "PCT",
    "PCT_POINT": "PCT_POINT",
    "VND": "VND",
    "BPS": "BPS",
    "COUNT": "COUNT",
    "DAYS": "DAYS",
    "NONE": "NONE",
}

# Ordered non-metric allowlist masked BEFORE prose numeric scanning (Spec v3 §6.5).
_NON_METRIC_MASK_PATTERNS: tuple[re.Pattern[str], ...] = (
    # Full dates (dd/mm/yyyy, yyyy-mm-dd, dd-mm-yyyy, mm/yyyy)
    re.compile(r"\b\d{4}-\d{2}-\d{2}\b"),
    re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b"),
    re.compile(r"\b\d{1,2}-\d{1,2}-\d{4}\b"),
    re.compile(r"\b(?:0?[1-9]|1[0-2])/(?:19|20)\d{2}\b"),
    # Quarters (Q1/2026, Q4 2025, 2025Q4, quý 1/2026, quý 4)
    re.compile(r"(?i)\b(?:19|20)\d{2}Q[1-4]\b"),
    re.compile(r"(?i)\bQ[1-4](?:\s*/\s*|\s+)(?:19|20)\d{2}\b"),
    re.compile(r"(?i)\bQ[1-4]\b"),
    re.compile(r"(?i)\bquý\s+[1-4](?:\s*/\s*(?:19|20)\d{2})?\b"),
    # Legal / Circular / Decree / Law references & articles (accented & ASCII)
    re.compile(r"(?i)\b\d+/\d{4}/(?:TT-BTC|NĐ-CP|ND-CP|QH\d+)\b"),
    re.compile(
        r"(?i)\b(?:thông\s+tư|thong\s+tu|nghị\s+định|nghi\s+dinh|"
        r"luật|luat|quyết\s+định|quyet\s+dinh)\s+"
        r"\d+(?:/\d{4}(?:/[A-ZĐ0-9\-]+)?)?\b"
    ),
    re.compile(r"(?i)\b(?:tt|nđ|nd)\s*\d+(?:/\d{4}(?:/[A-ZĐ0-9\-]+)?)?\b"),
    re.compile(r"(?i)\b(?:điều|dieu|khoản|khoan|mục|muc|điểm|diem)\s+\d+(?:\.\d+)?\b"),
    # Risk tiers (R1..R5, R1-R5, R3->R4)
    re.compile(r"\bR[1-5](?:\s*(?:->|→|–|-)\s*R[1-5])?\b"),
    # TT99 / VAS account & line codes (mã 120, ma 135, TK 135, mã 135 -> 120)
    re.compile(
        r"(?i)\b(?:mã(?:\s+số)?|ma(?:\s+so)?|tk|tài\s+khoản|tai\s+khoan|"
        r"chỉ\s+tiêu|chi\s+tieu)\s+\d{2,4}"
        r"(?:\s*(?:->|→|–|-|sang)\s*(?:(?:mã|ma)(?:\s+(?:số|so))?\s+)?\d{2,4})?\b"
    ),
    # Claim, page, tool, model version, and list-marker ordinal references
    re.compile(r"(?:^|\n)\s*\d{1,2}\.(?=\s+\S)"),
    re.compile(r"\bC\d+\b"),
    re.compile(r"(?i)\bp\.\s*\d+\b"),
    re.compile(r"(?i)\btrang\s+\d+(?:\s*[-–]\s*\d+)?\b"),
    re.compile(r"\bT[1-7]\b"),
    re.compile(r"(?i)\b(?:v\d+(?:\.\d+)?|wp/\d+/\d+|1:1)\b"),
    # Standalone years 19xx / 20xx (never mask monetary/metric amounts like "2000 tỷ đồng")
    re.compile(
        r"(?i)\b(?:19|20)\d{2}\b"
        r"(?!\s*(?:nghìn\s+tỷ|nghin\s+ty|ngàn\s+tỷ|ngan\s+ty|tỷ|ty|triệu|trieu|"
        r"đồng|dong|vnd|vnđ|usd|điểm|diem|%|pp|bps|lần|lan|ngày|ngay|x\b))"
    ),
)

# Prose numeric token matcher: supports optional sign (-, +, U+2212) or accounting parens
# plus optional Vietnamese/English unit suffix.
_PROSE_NUM_RE = re.compile(
    r"(?i)"
    r"(?P<paren_open>\()?"
    r"(?P<sign>[+\-\u2212])?"
    r"(?P<num>\d+(?:[.,]\d+)*)"
    r"(?P<paren_close_num>\))?"
    r"(?:\s*(?P<unit>điểm\s*%|diem\s*%|điểm\s+cơ\s+bản|diem\s+co\s+ban|"
    r"nghìn\s+tỷ(?:\s+đồng|\s+dong|\s+vnd)?|nghin\s+ty(?:\s+dong|\s+vnd)?|"
    r"ngàn\s+tỷ(?:\s+đồng|\s+dong|\s+vnd)?|ngan\s+ty(?:\s+dong|\s+vnd)?|"
    r"tỷ(?:\s+đồng|\s+dong|\s+vnd)?|ty(?:\s+dong|\s+vnd)?|"
    r"triệu(?:\s+đồng|\s+dong|\s+vnd)?|trieu(?:\s+dong|\s+vnd)?|"
    r"bps|pp|%|lần|lan|ngày|ngay|x(?=\s|$|[.,;:)\]])))?"
    r"(?P<paren_close_unit>\))?",
)

_UNIT_SCALES: dict[str, tuple[tuple[str, float], ...]] = {
    "%": (("PCT", 0.01), ("RATIO", 0.01), ("PCT_POINT", 1.0)),
    "pp": (("PP", 0.01), ("PCT", 0.01), ("PCT_POINT", 1.0)),
    "điểm %": (("PP", 0.01), ("PCT", 0.01), ("PCT_POINT", 1.0)),
    "diem %": (("PP", 0.01), ("PCT", 0.01), ("PCT_POINT", 1.0)),
    "bps": (("BPS", 1.0),),
    "điểm cơ bản": (("BPS", 1.0),),
    "diem co ban": (("BPS", 1.0),),
    "nghìn tỷ": (("VND", 1e12),),
    "nghin ty": (("VND", 1e12),),
    "ngàn tỷ": (("VND", 1e12),),
    "ngan ty": (("VND", 1e12),),
    "tỷ": (("VND", 1e9),),
    "ty": (("VND", 1e9),),
    "triệu": (("VND", 1e6),),
    "trieu": (("VND", 1e6),),
    "lần": (("RATIO", 1.0),),
    "lan": (("RATIO", 1.0),),
    "x": (("RATIO", 1.0),),
    "ngày": (("DAYS", 1.0),),
    "ngay": (("DAYS", 1.0),),
    "": (
        ("RATIO", 1.0),
        ("COUNT", 1.0),
        ("DAYS", 1.0),
        ("BPS", 1.0),
        ("VND", 1.0),
        ("PCT_POINT", 1.0),
        ("PCT", 1.0),
        ("PCT", 0.01),
    ),
}


@dataclass(frozen=True, slots=True)
class VerificationReport:
    """Detailed outcome of running all 5 deterministic Symbolic Certifier checks."""

    passed: bool
    compliance_passed: bool
    errors: tuple[str, ...] = ()
    compliance_violations: tuple[str, ...] = ()
    internal_token_leaks: tuple[str, ...] = ()


def _same_sign(a: float, b: float) -> bool:
    if abs(b) <= 1e-9:
        return abs(a) <= 1e-6
    return (a > 0.0 and b > 0.0) or (a < 0.0 and b < 0.0)


def _normalize_unit_suffix(raw_unit: str | None) -> str:
    if not raw_unit:
        return ""
    low = " ".join(raw_unit.strip().lower().split())
    for key in (
        "nghìn tỷ",
        "nghin ty",
        "ngàn tỷ",
        "ngan ty",
        "tỷ",
        "ty",
        "triệu",
        "trieu",
        "điểm %",
        "diem %",
        "điểm cơ bản",
        "diem co ban",
        "bps",
        "pp",
        "%",
        "lần",
        "lan",
        "ngày",
        "ngay",
        "x",
    ):
        if low == key or low.startswith(f"{key} "):
            return key
    return ""


def _parse_vn_or_iso_number(num_str: str) -> list[tuple[float, int]]:
    """Parse VN/ISO formatted number into ``[(value, decimal_places), ...]``."""
    has_dot = "." in num_str
    has_comma = "," in num_str

    if has_dot and has_comma:
        if num_str.rfind(",") > num_str.rfind("."):
            # Vietnamese style: 1.234,56
            int_part, frac = num_str.rsplit(",", 1)
            cleaned = int_part.replace(".", "") + "." + frac
            return [(float(cleaned), len(frac))]
        # ISO style: 1,234.56
        int_part, frac = num_str.rsplit(".", 1)
        cleaned = int_part.replace(",", "") + "." + frac
        return [(float(cleaned), len(frac))]

    if has_comma:
        parts = num_str.split(",")
        if len(parts) > 2:
            # Multiple commas -> thousands separators (1,200,000)
            return [(float(num_str.replace(",", "")), 0)]
        frac = parts[1]
        if len(frac) == 3 and len(parts[0]) <= 3 and not parts[0].startswith("0"):
            # Ambiguous between 3dp VN decimal (1,250) and ISO thousands (1,250)
            return [
                (float(f"{parts[0]}.{frac}"), 3),
                (float(f"{parts[0]}{frac}"), 0),
            ]
        return [(float(f"{parts[0]}.{frac}"), len(frac))]

    if has_dot:
        parts = num_str.split(".")
        if len(parts) > 2:
            # Multiple dots -> Vietnamese thousands separators (1.200.000)
            return [(float(num_str.replace(".", "")), 0)]
        frac = parts[1]
        if len(frac) == 3 and len(parts[0]) <= 3 and not parts[0].startswith("0"):
            # Ambiguous between ISO 3dp decimal (1.250) and VN thousands (1.250)
            return [
                (float(f"{parts[0]}.{frac}"), 3),
                (float(f"{parts[0]}{frac}"), 0),
            ]
        return [(float(f"{parts[0]}.{frac}"), len(frac))]

    return [(float(num_str), 0)]


def _mask_non_metric_tokens(
    text: str,
    *,
    filing_ids: Sequence[str] = (),
    ticker: str | None = None,
) -> str:
    """Mask ordered non-metric allowlist tokens so prose scanner only checks metrics."""
    masked = unicodedata.normalize("NFKC", text)
    for fid in sorted(filing_ids, key=len, reverse=True):
        if fid:
            masked = masked.replace(fid, " ")
    if ticker:
        masked = re.sub(rf"\b{re.escape(ticker)}\b", " ", masked, flags=re.IGNORECASE)
    for pattern in _NON_METRIC_MASK_PATTERNS:
        masked = pattern.sub(" ", masked)
    return masked


def _extract_scaled_numbers_from_text(text: str) -> list[tuple[float, str]]:
    """Extract canonical ``(value, unit)`` pairs present in verified PDF text."""
    extracted: list[tuple[float, str]] = []
    if not text or not text.strip():
        return extracted
    masked = _mask_non_metric_tokens(text)
    for match in _PROSE_NUM_RE.finditer(masked):
        raw_num = match.group("num")
        if not raw_num:
            continue
        paren_neg = bool(
            match.group("paren_open")
            and (match.group("paren_close_num") or match.group("paren_close_unit"))
        )
        sign_str = match.group("sign") or ""
        is_neg = paren_neg or sign_str in ("-", "\u2212")
        unit_key = _normalize_unit_suffix(match.group("unit"))
        scale_options = _UNIT_SCALES.get(unit_key, _UNIT_SCALES[""])
        for base_val, _dp in _parse_vn_or_iso_number(raw_num):
            signed_val = -abs(base_val) if is_neg else base_val
            for expected_unit, unit_scale in scale_options:
                canonical = signed_val * unit_scale
                if math.isfinite(canonical):
                    extracted.append((canonical, expected_unit))
    return extracted


def _collect_allowed_metric_values(
    evidence_ledger: Mapping[str, Any],
    *,
    extra_stress_result: Mapping[str, Any] | None = None,
) -> list[tuple[float, str]]:
    """Collect ``(value, unit)`` pairs from frozen EvidenceLedger + PDF pages + stress."""
    allowed: list[tuple[float, str]] = []
    raw_metrics = evidence_ledger.get("metrics")
    if isinstance(raw_metrics, Mapping):
        for meta in raw_metrics.values():
            if isinstance(meta, Mapping):
                val = meta.get("value")
                if (
                    isinstance(val, (int, float))
                    and not isinstance(val, bool)
                    and math.isfinite(val)
                ):
                    allowed.append((float(val), str(meta.get("unit") or "RATIO")))
    raw_pdf_pages = evidence_ledger.get("pdf_pages")
    if isinstance(raw_pdf_pages, Mapping):
        for page_text in raw_pdf_pages.values():
            if isinstance(page_text, str) and page_text.strip():
                allowed.extend(_extract_scaled_numbers_from_text(page_text))
    if isinstance(extra_stress_result, Mapping):
        for k, unit in (
            ("interest_rate_shock_bps", "BPS"),
            ("revenue_shock_pct", "PCT"),
            ("gross_margin_shock_pp", "PP"),
            ("dso_shock_days", "DAYS"),
            ("dio_shock_days", "DAYS"),
            ("fx_depreciation_pct", "PCT"),
            ("stressed_interest_coverage", "RATIO"),
            ("stressed_ebit_ttm", "VND"),
            ("stressed_borrowing_cost_ttm", "VND"),
            ("stressed_cfo_ttm", "VND"),
            ("stressed_total_debt", "VND"),
        ):
            val = extra_stress_result.get(k)
            if (
                isinstance(val, (int, float))
                and not isinstance(val, bool)
                and math.isfinite(val)
            ):
                allowed.append((float(val), unit))
    return allowed


def verify_prose_numbers(
    text: str,
    *,
    evidence_ledger: Mapping[str, Any],
    field_name: str,
    extra_stress_result: Mapping[str, Any] | None = None,
) -> list[str]:
    """Check 2: Display-unit half-ULP Vietnamese prose numeric grounding scanner."""
    if not text or not text.strip():
        return []
    raw_fids = evidence_ledger.get("filing_ids")
    filing_ids = (
        [x for x in raw_fids if isinstance(x, str)]
        if isinstance(raw_fids, list)
        else []
    )
    ticker = str(evidence_ledger.get("ticker") or "") or None
    masked = _mask_non_metric_tokens(text, filing_ids=filing_ids, ticker=ticker)
    allowed_values = _collect_allowed_metric_values(
        evidence_ledger, extra_stress_result=extra_stress_result
    )

    errors: list[str] = []
    for match in _PROSE_NUM_RE.finditer(masked):
        raw_num = match.group("num")
        if not raw_num:
            continue
        paren_neg = bool(
            match.group("paren_open")
            and (match.group("paren_close_num") or match.group("paren_close_unit"))
        )
        sign_str = match.group("sign") or ""
        is_neg = paren_neg or sign_str in ("-", "\u2212")
        unit_key = _normalize_unit_suffix(match.group("unit"))
        scale_options = _UNIT_SCALES.get(unit_key, _UNIT_SCALES[""])

        parsed_candidates = _parse_vn_or_iso_number(raw_num)
        matched_any = False
        for base_val, dp in parsed_candidates:
            printed = -abs(base_val) if is_neg else base_val
            for expected_unit, unit_scale in scale_options:
                for ledger_val, ledger_unit in allowed_values:
                    if _UNIT_FAMILIES.get(
                        ledger_unit, ledger_unit
                    ) != _UNIT_FAMILIES.get(expected_unit, expected_unit):
                        continue
                    expected_disp = ledger_val / unit_scale
                    if not _same_sign(printed, expected_disp):
                        continue
                    tol = max(0.55 * (10.0**-dp), abs(expected_disp) * 1e-4) + 1e-9
                    if abs(printed - expected_disp) <= tol:
                        matched_any = True
                        break
                if matched_any:
                    break
            if matched_any:
                break

        if not matched_any:
            errors.append(
                f"Prose numeric leak in {field_name}: ungrounded number {match.group(0).strip()!r}."
            )
    return errors


def _normalize_quote_text(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    no_cf = "".join(ch for ch in nfkc if unicodedata.category(ch) != "Cf")
    return " ".join(no_cf.lower().split())


def verify_pdf_quote(
    quote: str | None,
    *,
    evidence_ref: str,
    evidence_ledger: Mapping[str, Any],
) -> list[str]:
    """Check 3: Whitespace/case-normalized exact substring + 100% identical digits."""
    if not quote or not quote.strip():
        return [
            f"PDF_MANAGEMENT_CLAIM ({evidence_ref}) missing required exact_quote_vi."
        ]
    raw_pages = evidence_ledger.get("pdf_pages")
    if not isinstance(raw_pages, Mapping) or not raw_pages:
        return [
            f"PDF_MANAGEMENT_CLAIM ({evidence_ref}) has no scrubbed PDF page text in ledger."
        ]

    if evidence_ref not in raw_pages:
        return [
            f"PDF quote grounding failed for {evidence_ref}: unknown evidence_ref absent from scrubbed PDF pages."
        ]

    norm_quote = _normalize_quote_text(quote)
    if not norm_quote:
        return [
            f"PDF_MANAGEMENT_CLAIM ({evidence_ref}) missing required exact_quote_vi."
        ]
    quote_digits = re.findall(r"\d+", norm_quote)
    norm_page = _normalize_quote_text(str(raw_pages[evidence_ref]))

    start = 0
    while True:
        idx = norm_page.find(norm_quote, start)
        if idx == -1:
            break
        end = idx + len(norm_quote)
        left_ok = idx == 0 or not norm_page[idx - 1].isdigit()
        right_ok = end == len(norm_page) or not norm_page[end].isdigit()
        if left_ok and right_ok:
            matched_slice = norm_page[idx:end]
            if re.findall(r"\d+", matched_slice) == quote_digits:
                return []
        start = idx + 1

    return [
        f"PDF quote grounding failed for {evidence_ref}: exact_quote_vi not found verbatim with intact digit boundaries in scrubbed page text."
    ]


def verify_atomic_claim(
    claim: AtomicClaim,
    *,
    evidence_ledger: Mapping[str, Any],
    run_as_of: date,
) -> list[str]:
    """Checks 1, 3, and 4 on a single ``AtomicClaim``."""
    errors: list[str] = []
    if claim.as_of_date is not None and claim.as_of_date > run_as_of:
        errors.append(
            f"Claim {claim.claim_id} PIT violation: as_of_date {claim.as_of_date} > run_as_of {run_as_of}."
        )

    raw_fids = evidence_ledger.get("filing_ids")
    valid_fids = (
        set(x for x in raw_fids if isinstance(x, str))
        if isinstance(raw_fids, list)
        else set()
    )
    if claim.filing_ids:
        for fid in claim.filing_ids:
            if fid not in valid_fids:
                errors.append(
                    f"Claim {claim.claim_id} cites unknown filing_id {fid!r} absent from EvidenceLedger."
                )

    if claim.status == "ABSTAIN":
        return errors

    if claim.category == "PDF_MANAGEMENT_CLAIM":
        errors.extend(
            verify_pdf_quote(
                claim.exact_quote_vi,
                evidence_ref=claim.evidence_ref,
                evidence_ledger=evidence_ledger,
            )
        )
        if claim.claimed_value is None:
            return errors
        if not math.isfinite(claim.claimed_value):
            errors.append(
                f"Claim {claim.claim_id} (PDF_MANAGEMENT_CLAIM) has non-finite claimed_value."
            )
            return errors
        quote_nums = _extract_scaled_numbers_from_text(claim.exact_quote_vi or "")
        claim_fam = _UNIT_FAMILIES.get(claim.unit, claim.unit)
        matched_quote_num = any(
            (
                claim_fam in ("NONE", _UNIT_FAMILIES.get(q_unit, q_unit))
                or (
                    claim_fam == "PCT"
                    and _UNIT_FAMILIES.get(q_unit, q_unit) == "PCT_POINT"
                )
            )
            and _same_sign(claim.claimed_value, q_val)
            and math.isclose(claim.claimed_value, q_val, rel_tol=1e-4, abs_tol=1e-6)
            for q_val, q_unit in quote_nums
        )
        if not matched_quote_num:
            errors.append(
                f"Claim {claim.claim_id} (PDF_MANAGEMENT_CLAIM) claimed_value "
                f"{claim.claimed_value} ({claim.unit}) is not grounded in exact_quote_vi."
            )
        return errors

    if claim.category in QUANTITATIVE_CATEGORIES and claim.claimed_value is None:
        errors.append(
            f"Claim {claim.claim_id} ({claim.category}) requires finite non-null claimed_value."
        )
        return errors

    if claim.claimed_value is not None:
        if not math.isfinite(claim.claimed_value):
            errors.append(
                f"Claim {claim.claim_id} ({claim.category}) requires finite non-null claimed_value."
            )
            return errors
        raw_metrics = evidence_ledger.get("metrics")
        metrics = raw_metrics if isinstance(raw_metrics, Mapping) else {}
        entry = metrics.get(claim.evidence_ref)
        if not isinstance(entry, Mapping):
            errors.append(
                f"Claim {claim.claim_id} references unknown metric evidence_ref {claim.evidence_ref!r}."
            )
            return errors
        actual = entry.get("value")
        actual_unit = str(entry.get("unit") or "RATIO")
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            errors.append(
                f"Claim {claim.claim_id} ledger metric {claim.evidence_ref!r} has non-numeric value."
            )
            return errors
        actual_f = float(actual)
        claim_fam = _UNIT_FAMILIES.get(claim.unit, claim.unit)
        actual_fam = _UNIT_FAMILIES.get(actual_unit, actual_unit)
        if claim_fam != actual_fam and not (
            claim_fam == "PCT" and actual_fam == "PCT_POINT"
        ):
            errors.append(
                f"Claim {claim.claim_id} unit mismatch: claimed {claim.unit}, ledger {actual_unit}."
            )
        if not _same_sign(claim.claimed_value, actual_f):
            errors.append(
                f"Claim {claim.claim_id} sign mismatch: claimed {claim.claimed_value}, actual {actual_f}."
            )
        if not math.isclose(claim.claimed_value, actual_f, rel_tol=1e-4, abs_tol=1e-6):
            errors.append(
                f"Claim {claim.claim_id} numeric mismatch for {claim.evidence_ref}: "
                f"claimed {claim.claimed_value} vs actual {actual_f}."
            )
    return errors


def verify_draft_dossier(
    draft: DraftForensicDossier,
    *,
    evidence_ledger: Mapping[str, Any],
    run_as_of: date,
    extra_stress_result: Mapping[str, Any] | None = None,
) -> VerificationReport:
    """Run all 5 deterministic Symbolic Certifier checks over ``DraftForensicDossier``."""
    errors: list[str] = []

    # Check 1, 3, 4 on each AtomicClaim.
    for claim in draft.claims:
        errors.extend(
            verify_atomic_claim(
                claim, evidence_ledger=evidence_ledger, run_as_of=run_as_of
            )
        )

    # Check 2: Display-unit half-ULP prose numeric grounding across ALL prose surfaces.
    prose_fields: list[tuple[str, str]] = [
        ("executive_summary_vi", draft.executive_summary_vi),
    ]
    if draft.tt99_assessment_vi:
        prose_fields.append(("tt99_assessment_vi", draft.tt99_assessment_vi))
    for claim in draft.claims:
        prose_fields.append(
            (f"claims[{claim.claim_id}].statement_vi", claim.statement_vi)
        )
    for idx, rec in enumerate(draft.recommended_checks_vi):
        prose_fields.append((f"recommended_checks_vi[{idx}]", rec))
    for idx, abst in enumerate(draft.abstentions):
        prose_fields.append((f"abstentions[{idx}].domain", abst.domain))
        prose_fields.append((f"abstentions[{idx}].reason_code", abst.reason_code))
        prose_fields.append((f"abstentions[{idx}].detail_vi", abst.detail_vi))
    if draft.proposed_ops_escalation is not None:
        prose_fields.append(
            (
                "proposed_ops_escalation.summary_vi",
                draft.proposed_ops_escalation.summary_vi,
            )
        )
    for field_name, prose in prose_fields:
        errors.extend(
            verify_prose_numbers(
                prose,
                evidence_ledger=evidence_ledger,
                field_name=field_name,
                extra_stress_result=extra_stress_result,
            )
        )

    # Check 4b: Mandatory abstentions for missing domains.
    raw_mandatory = evidence_ledger.get("mandatory_abstentions")
    mandatory = (
        [x for x in raw_mandatory if isinstance(x, str)]
        if isinstance(raw_mandatory, list)
        else []
    )
    declared_tokens = {a.domain.strip().lower() for a in draft.abstentions} | {
        a.reason_code.strip().lower() for a in draft.abstentions
    }
    for req_dom in mandatory:
        low = req_dom.strip().lower()
        if low not in declared_tokens and not any(
            low in tok for tok in declared_tokens
        ):
            errors.append(
                f"Mandatory abstention missing for unavailable domain {req_dom!r}."
            )

    # Check 5: Shared Decree 88 / Law 56 compliance + zero raw technical token leaks.
    user_facing_payload: dict[str, Any] = {
        "executive_summary_vi": draft.executive_summary_vi,
        "tt99_assessment_vi": draft.tt99_assessment_vi,
        "claims": [c.statement_vi for c in draft.claims],
        "claim_quotes": [
            c.exact_quote_vi for c in draft.claims if c.exact_quote_vi is not None
        ],
        "recommended_checks_vi": list(draft.recommended_checks_vi),
        "abstentions": [a.detail_vi for a in draft.abstentions],
        "abstention_domains": [a.domain for a in draft.abstentions],
        "abstention_reason_codes": [a.reason_code for a in draft.abstentions],
        "proposed_ops_escalation": (
            draft.proposed_ops_escalation.summary_vi
            if draft.proposed_ops_escalation is not None
            else None
        ),
    }
    comp = check_compliance(user_facing_payload, check_internal_tokens=True)
    comp_violations = tuple(
        f"{v.rule} at {v.field_path}: {v.matched_text!r}" for v in comp.violations
    )
    token_leaks = tuple(f"{path}: {tok}" for path, tok in comp.internal_token_leaks)
    for msg in comp_violations:
        errors.append(f"Compliance violation: {msg}")
    for leak in token_leaks:
        errors.append(f"Internal token leak: {leak}")

    return VerificationReport(
        passed=(not errors),
        compliance_passed=(not comp_violations),
        errors=tuple(errors),
        compliance_violations=comp_violations,
        internal_token_leaks=token_leaks,
    )


_ABSTENTION_DOMAIN_LABELS_VI: dict[str, str] = {
    "fx_debt_exposure": "dữ liệu nợ ngoại tệ",
    "corporate_bond_signals": "tín hiệu trái phiếu doanh nghiệp",
    "merton_dtd": "chỉ số xác suất vỡ nợ cấu trúc Merton",
    "disclosure_pdf": "tài liệu giải trình công bố thông tin",
}


def humanize_abstention_detail_vi(domain: str, reason_code: str) -> str:
    """Build clean Vietnamese abstention text without embedding raw snake_case/ALL_CAPS keys."""
    clean_dom = domain.strip()
    clean_reason = reason_code.strip().upper()
    if clean_reason == "SCANNED_PDF_PII_POLICY":
        return (
            "Tài liệu PDF dạng ảnh quét chưa hỗ trợ trích xuất văn bản "
            "theo chính sách bảo mật dữ liệu."
        )
    if clean_reason == "PDF_UNAVAILABLE":
        return "Tài liệu giải trình PDF chưa khả dụng tại thời điểm tra cứu."
    if clean_reason == "PDF_NO_CLAIMS":
        return (
            "Tài liệu công bố không ghi nhận luận điểm số liệu bổ sung để trích xuất."
        )
    domain_vi = _ABSTENTION_DOMAIN_LABELS_VI.get(
        clean_dom.lower(), "dữ liệu định lượng mở rộng"
    )
    if clean_reason == "PORT_DATA_ABSENT":
        return f"Chưa ghi nhận {domain_vi} trong dữ liệu hiện hành của kỳ báo cáo."
    return f"Chưa ghi nhận {domain_vi} được công bố trong kỳ báo cáo."


def build_deterministic_dossier(
    *,
    ticker: str,
    snapshot_id: str,
    as_of_date: date,
    evidence_ledger: Mapping[str, Any],
    execution_mode: ExecutionMode,
    verifier_status: VerifierStatus,
    compliance_passed: bool = True,
    pdf_extract: PdfForensicExtract | None = None,
    human_stress_result: dict[str, Any] | None = None,
) -> CertifiedForensicDossier:
    """Compile a 100% grounded, compliant Vietnamese template dossier strictly from frozen ledger."""
    raw_tools = evidence_ledger.get("tools")
    tools: Mapping[str, Any] = raw_tools if isinstance(raw_tools, Mapping) else {}
    raw_t2 = tools.get("T2")
    t2: Mapping[str, Any] = raw_t2 if isinstance(raw_t2, Mapping) else {}
    raw_t3 = tools.get("T3")
    t3: Mapping[str, Any] = raw_t3 if isinstance(raw_t3, Mapping) else {}
    raw_t5 = tools.get("T5")
    t5: Mapping[str, Any] = raw_t5 if isinstance(raw_t5, Mapping) else {}
    raw_metrics = evidence_ledger.get("metrics")
    metrics: Mapping[str, Any] = raw_metrics if isinstance(raw_metrics, Mapping) else {}
    raw_fids = evidence_ledger.get("filing_ids")
    filing_ids = (
        [x for x in raw_fids if isinstance(x, str)]
        if isinstance(raw_fids, list)
        else []
    )
    default_fids = filing_ids[:3]

    claims: list[AtomicClaim] = []
    for idx, (prefix, label_vi) in enumerate(
        (
            ("T1.interest_coverage", "Hệ số khả năng trả lãi vay"),
            ("T1.cash_ratio", "Hệ số thanh toán tiền mặt"),
            ("T1.current_ratio", "Hệ số thanh toán hiện hành"),
            ("T1.debt_to_equity", "Tỷ lệ nợ vay trên vốn chủ sở hữu"),
        ),
        start=1,
    ):
        for ref, meta in metrics.items():
            if str(ref).startswith(prefix) and isinstance(meta, Mapping):
                val = meta.get("value")
                if (
                    isinstance(val, (int, float))
                    and not isinstance(val, bool)
                    and math.isfinite(val)
                ):
                    unit = str(meta.get("unit") or "RATIO")
                    val_f = float(val)
                    disp = f"{val_f * 100:.2f}%" if unit == "PCT" else f"{val_f:.2f}"
                    claims.append(
                        AtomicClaim(
                            claim_id=f"C{idx}",
                            category="NUMERIC_RATIO",
                            statement_vi=f"{label_vi} của {ticker} tại kỳ báo cáo đạt {disp}.",
                            metric_key=prefix,
                            claimed_value=val_f,
                            unit="PCT" if unit == "PCT" else "RATIO",
                            evidence_ref=str(ref),
                            filing_ids=default_fids,
                            as_of_date=as_of_date,
                            status="PROPOSED",
                        )
                    )
                    break

    raw_mandatory = evidence_ledger.get("mandatory_abstentions")
    mandatory = (
        [x for x in raw_mandatory if isinstance(x, str)]
        if isinstance(raw_mandatory, list)
        else []
    )
    abstentions = [
        AbstentionItem(
            domain=dom,
            reason_code="NOT_DISCLOSED",
            detail_vi=sanitize_user_facing_text_vi(
                humanize_abstention_detail_vi(dom, "NOT_DISCLOSED")
            ),
        )
        for dom in mandatory
    ]

    risk_tier = t3.get("risk_tier")
    tier_note = (
        f" Nhóm phân tầng rủi ro định lượng hiện tại là {risk_tier}."
        if isinstance(risk_tier, str) and risk_tier
        else ""
    )
    summary = sanitize_user_facing_text_vi(
        f"Hồ sơ chẩn đoán rủi ro tài chính định lượng cho {ticker} tính đến ngày "
        f"{as_of_date.isoformat()} được tổng hợp trực tiếp từ dữ liệu báo cáo tài chính, "
        f"đối chiếu chuyển tiếp Thông tư 99/2025/TT-BTC và mô phỏng kiểm tra sức chịu đựng."
        f"{tier_note}"
    )

    tt99_suspected = bool(t2.get("reclassification_artifact_suspected"))
    tt99_text = sanitize_user_facing_text_vi(
        "Ghi nhận chênh lệch giữa thanh toán tiền mặt thuần và khoản đầu tư tài chính ngắn hạn "
        "trong giai đoạn áp dụng Thông tư 99/2025/TT-BTC; cần đối chiếu thuyết minh mã 135 sang mã 120."
        if tt99_suspected
        else "Chưa phát hiện dấu hiệu biến dạng phân loại trọng yếu theo Thông tư 99/2025/TT-BTC."
    )

    return CertifiedForensicDossier(
        ticker=ticker,
        snapshot_id=snapshot_id,
        as_of_date=as_of_date,
        execution_mode=execution_mode,
        verifier_status=verifier_status,
        compliance_passed=compliance_passed,
        executive_summary_vi=summary,
        tt99_assessment_vi=tt99_text,
        claims=claims,
        abstentions=abstentions,
        recommended_checks_vi=[
            "Đối chiếu thuyết minh báo cáo tài chính và lịch sử công bố thông tin kỳ gần nhất."
        ],
        tt99_bridge=dict(t2) if isinstance(t2, Mapping) else None,
        reverse_stress_summary=dict(t5) if isinstance(t5, Mapping) else None,
        human_stress_result=human_stress_result,
        pdf_extract=pdf_extract,
        proposed_ops_escalation=None,
        compliance_disclaimer_vi=COMPLIANCE_DISCLAIMER_VI,
    )


__all__ = [
    "QUANTITATIVE_CATEGORIES",
    "VerificationReport",
    "build_deterministic_dossier",
    "humanize_abstention_detail_vi",
    "verify_atomic_claim",
    "verify_draft_dossier",
    "verify_pdf_quote",
    "verify_prose_numbers",
]

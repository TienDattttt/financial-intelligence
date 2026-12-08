"""Shared VN Decree 88/2014 & Securities Law 56/2024 compliance wording guard.

Verified Sources:
- Decree 88/2014/ND-CP (Credit rating service licensing boundary in Vietnam).
- Law on Securities 54/2019/QH14 amended by Law 56/2024/QH15 (Investment advisory boundary).
- Unicode Standard Annex #15 (NFKC normalization) & Unicode General Category ``Cf``.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from finintel.exceptions import ContractViolationError

_MARKDOWN_STRIP_RE = re.compile(r"[*`~]+")
_WHITESPACE_RE = re.compile(r"\s+")
_EMPTY_PARENS_RE = re.compile(r"\(\s*[,;:/-]*\s*\)")
_MULTI_PUNCT_SPACE_RE = re.compile(r"\s+([,.;:!?])")

_ACCENTED_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "decree_88_credit_rating_vi",
        re.compile(
            r"xếp\s+hạng\s+tín\s+nhiệm|(?:xếp\s+)?bậc\s+tín\s+nhiệm"
            r"|phân\s+tầng\s+tín\s+nhiệm|điểm\s+tín\s+nhiệm|\btín\s+nhiệm\b"
            r"|xếp\s+hạng\s+tín\s+dụng",
            re.IGNORECASE,
        ),
    ),
    (
        "law_56_advisory_vi",
        re.compile(
            r"khuyến\s+nghị\s+(?:mua|bán|nắm\s+giữ|tích\s+lũy|tích\s+luỹ|chờ\s+mua|chốt\s+lời|cắt\s+lỗ)"
            r"(?:\s*/\s*(?:mua|bán|nắm\s+giữ|tích\s+lũy|tích\s+luỹ))?"
            r"|\bnên\s+(?:mua(?:\s+vào)?|bán(?:\s+ra)?|nắm\s+giữ|tích\s+lũy|tích\s+luỹ|chốt\s+lời|cắt\s+lỗ)\b"
            r"|\bcắt\s+lỗ\b|\bchốt\s+lời\b|\bgiá\s+mục\s+tiêu\b|\btư\s+vấn\s+đầu\s+tư\b",
            re.IGNORECASE,
        ),
    ),
)

_ASCII_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "decree_88_credit_rating_ascii",
        re.compile(
            r"\bxep\s+hang\s+tin\s+nhiem\b|\b(?:xep\s+)?bac\s+tin\s+nhiem\b"
            r"|\bphan\s+tang\s+tin\s+nhiem\b|\bdiem\s+tin\s+nhiem\b"
            r"|\btin\s+nhiem\b|\bxep\s+hang\s+tin\s+dung\b",
            re.IGNORECASE,
        ),
    ),
    (
        "law_56_advisory_ascii",
        re.compile(
            r"\bkhuyen\s+nghi\s+(?:mua|ban|nam\s+giu|tich\s+luy|cho\s+mua|chot\s+loi|cat\s+lo)"
            r"(?:\s*/\s*(?:mua|ban|nam\s+giu|tich\s+luy))?\b"
            r"|\bnen\s+(?:mua(?:\s+vao)?|ban(?:\s+ra)?|nam\s+giu|tich\s+luy|chot\s+loi|cat\s+lo)\b"
            r"|\bcat\s+lo\b|\bchot\s+loi\b|\bgia\s+muc\s+tieu\b|\btu\s+van\s+dau\s+tu\b",
            re.IGNORECASE,
        ),
    ),
    (
        "english_rating_or_advisory",
        re.compile(
            r"\bcredit\s+rating\b|\bissuer\s+rating\b|\bbond\s+rating\b"
            r"|\bstrong\s+(?:buy|sell)\b|\b(?:buy|sell|hold|outperform|underperform)\s+rating\b"
            r"|\btarget\s+price\b|\bprice\s+target\b|\binvestment\s+advice\b"
            r"|\brecommend(?:s|ed|ing)?\s+(?:buying|selling|to\s+buy|to\s+sell)\b",
            re.IGNORECASE,
        ),
    ),
)

_INTERNAL_TOKEN_RE = re.compile(
    r"\b(?:BS|IS|CF)_[A-Z0-9_]+\b"
    r"|\bRF_(?:0[1-9]|10)(?:_[A-Z0-9_]+)?\b"
    r"|\bsnapshot_id\b"
    r"|\bfinintel_[A-Za-z0-9_]+\b"
    r"|\bducklake_[A-Za-z0-9_]+\b"
    r"|\b(?:audit_quarantine|quality_summary|issuer_id|REGIME_FALLBACK)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ComplianceViolation:
    """Single Decree 88/2014 or Law 56/2024 wording violation."""

    rule: str
    matched_text: str
    field_path: str = "$"


@dataclass(frozen=True, slots=True)
class ComplianceCheckResult:
    """Structured compliance and internal-token hygiene evaluation result."""

    passed: bool
    violations: tuple[ComplianceViolation, ...] = ()
    internal_token_leaks: tuple[tuple[str, str], ...] = ()


def normalize_compliance_text(text: str, *, underscore_as_space: bool = False) -> str:
    """Normalize text with NFKC, strip Unicode ``Cf``/invisible chars & Markdown delimiters."""
    if not text:
        return ""
    nfkc = unicodedata.normalize("NFKC", text)
    cleaned = "".join(
        ch
        for ch in nfkc
        if unicodedata.category(ch) != "Cf"
        and (unicodedata.category(ch) != "Cc" or ch in ("\n", "\r", "\t"))
    )
    cleaned = _MARKDOWN_STRIP_RE.sub("", cleaned)
    cleaned = cleaned.replace("_", " " if underscore_as_space else "")
    return _WHITESPACE_RE.sub(" ", cleaned).strip()


def fold_vietnamese_ascii(text: str) -> str:
    """Fold Vietnamese diacritics (including ``đ``/``Đ``) into ASCII-comparable text."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFKC", stripped)


def scan_compliance_text(
    text: str, *, field_path: str = "$"
) -> list[ComplianceViolation]:
    """Scan one text string across accented and ASCII-folded normalized streams."""
    if not text or not text.strip():
        return []
    violations: list[ComplianceViolation] = []
    seen: set[tuple[str, str]] = set()
    modes: tuple[bool, ...] = (False, True) if "_" in text else (False,)
    for underscore_as_space in modes:
        normalized = normalize_compliance_text(
            text, underscore_as_space=underscore_as_space
        )
        if not normalized:
            continue
        folded = fold_vietnamese_ascii(normalized)
        for stream, rules in ((normalized, _ACCENTED_RULES), (folded, _ASCII_RULES)):
            for rule_name, pattern in rules:
                for match in pattern.finditer(stream):
                    key = (rule_name, match.group(0).lower())
                    if key not in seen:
                        seen.add(key)
                        violations.append(
                            ComplianceViolation(
                                rule=rule_name,
                                matched_text=match.group(0),
                                field_path=field_path,
                            )
                        )
    return violations


def scan_compliance_payload(
    payload: object, *, root_path: str = "$"
) -> list[ComplianceViolation]:
    """Recursively scan every string leaf inside a JSON-like nested structure."""
    if isinstance(payload, str):
        return scan_compliance_text(payload, field_path=root_path)
    violations: list[ComplianceViolation] = []
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            violations.extend(
                scan_compliance_payload(value, root_path=f"{root_path}.{key}")
            )
    elif isinstance(payload, Sequence) and not isinstance(payload, (bytes, bytearray)):
        for idx, item in enumerate(payload):
            violations.extend(
                scan_compliance_payload(item, root_path=f"{root_path}[{idx}]")
            )
    return violations


def find_internal_tokens(text: str) -> list[str]:
    """Return all leaked internal FinIntel technical tokens in ``text``."""
    if not text:
        return []
    return [
        match.group(0)
        for match in _INTERNAL_TOKEN_RE.finditer(unicodedata.normalize("NFKC", text))
    ]


def find_internal_tokens_in_payload(
    payload: object, *, root_path: str = "$"
) -> list[tuple[str, str]]:
    """Recursively return ``(field_path, token)`` for every leaked internal token."""
    if isinstance(payload, str):
        return [(root_path, tok) for tok in find_internal_tokens(payload)]
    leaks: list[tuple[str, str]] = []
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            leaks.extend(
                find_internal_tokens_in_payload(value, root_path=f"{root_path}.{key}")
            )
    elif isinstance(payload, Sequence) and not isinstance(payload, (bytes, bytearray)):
        for idx, item in enumerate(payload):
            leaks.extend(
                find_internal_tokens_in_payload(item, root_path=f"{root_path}[{idx}]")
            )
    return leaks


def strip_internal_tokens(text: str) -> str:
    """Remove raw internal ``BS_*``/``IS_*``/``CF_*``/``RF_*``/``snapshot_id``/``finintel_*`` tokens."""
    if not text:
        return ""
    cleaned = _INTERNAL_TOKEN_RE.sub("", unicodedata.normalize("NFKC", text))
    cleaned = _EMPTY_PARENS_RE.sub("", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    return _MULTI_PUNCT_SPACE_RE.sub(r"\1", cleaned).strip()


def sanitize_user_facing_text_vi(text: str, *, fallback: str = "") -> str:
    """Strip internal tokens from user-facing Vietnamese text, returning fallback if empty."""
    cleaned = strip_internal_tokens(text)
    return cleaned if cleaned else fallback


def check_compliance(
    payload: object, *, check_internal_tokens: bool = False
) -> ComplianceCheckResult:
    """Evaluate Decree 88/Law 56 compliance and optional internal-token leakage."""
    violations = tuple(scan_compliance_payload(payload))
    leaks = (
        tuple(find_internal_tokens_in_payload(payload)) if check_internal_tokens else ()
    )
    return ComplianceCheckResult(
        passed=(not violations) and (not leaks),
        violations=violations,
        internal_token_leaks=leaks,
    )


def assert_compliant_text(text: str, *, field_path: str = "$") -> None:
    """Raise ``ContractViolationError`` when ``text`` breaches VN compliance wording."""
    violations = scan_compliance_text(text, field_path=field_path)
    if violations:
        first = violations[0]
        raise ContractViolationError(
            f"Compliance wording violation ({first.rule}) at {first.field_path}: "
            f"{first.matched_text!r}"
        )


__all__ = [
    "ComplianceCheckResult",
    "ComplianceViolation",
    "assert_compliant_text",
    "check_compliance",
    "find_internal_tokens",
    "find_internal_tokens_in_payload",
    "fold_vietnamese_ascii",
    "normalize_compliance_text",
    "sanitize_user_facing_text_vi",
    "scan_compliance_payload",
    "scan_compliance_text",
    "strip_internal_tokens",
]

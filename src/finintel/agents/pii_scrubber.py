"""Hardened local Vietnamese PII scrubber for Law 91/2025/QH15 compliance.

Masks individual personal identifiers (CCCD/CMND/personal MST, passports,
Vietnamese mobile/landline phone numbers, personal email addresses, bank
account numbers, and personal contact/signature footer blocks) locally before
any unstructured disclosure or PDF text crosses into an external LLM prompt.

Verified Sources:
- Law 91/2025/QH15 (Vietnam Personal Data Protection Law — Art. 20 cross-border transfer).
- Circular 86/2024/TT-BTC (12-digit personal tax ID aligned with CCCD).
- Unicode Standard Annex #15 (NFKC normalization & format character category Cf):
  https://unicode.org/reports/tr15/
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# Separator allowed inside obfuscated digit identifiers (space, dot, hyphens/dashes, slash, underscore, parens, NBSP).
_SEP = r"[\s.\-/\u2010-\u2015_\(\)\u00a0]?"

# 1. Anchored CCCD / CMND / personal MST / identity numbers (9, 10, 12, or 10-3 digits).
_ANCHORED_ID_RE = re.compile(
    r"(?i)"
    r"\b("
    r"(?:số\s+)?(?:cccd|cmnd|cmnd/cccd|cccd/cmnd|căn\s+cước(?:\s+công\s+dân)?|"
    r"chứng\s+minh(?:\s+nhân\s+dân)?|số\s+định\s+danh(?:\s+cá\s+nhân)?|"
    r"mst\s+cá\s+nhân|mã\s+số\s+thuế\s+cá\s+nhân)"
    r"(?:\s*(?:số|:|là))?\s*)"
    r"(\d(?:[\s.\-/\u2010-\u2015_\u00a0]?\d){8,12})(?!\d)",
)

# 2. Unanchored 12-digit Vietnamese CCCD / personal MST:
# Starts with a valid VN province code 001..096 (always leading zero, never collides
# with VND financial amounts which do not carry leading zeros).
_UNANCHORED_CCCD_RE = re.compile(
    rf"(?<![\d,.])"
    rf"0{_SEP}(?:0{_SEP}[1-9]|[1-8]{_SEP}\d|9{_SEP}[0-6])"
    rf"(?:{_SEP}\d){{9}}"
    rf"(?!\d)",
)

# 3. Unanchored 9-digit Vietnamese CMND:
# Matches leading-zero 9-digit numbers, hyphen/space-grouped 9-digit IDs, or contiguous
# 9-digit tokens not followed by monetary/share units (avoids corrupting 123.456.789 VND).
_UNANCHORED_CMND_LEADING_ZERO_RE = re.compile(rf"(?<![\d,.])0(?:{_SEP}\d){{8}}(?!\d)")
_UNANCHORED_CMND_GROUPED_RE = re.compile(
    r"(?<![\d,.\-])\d{3}[\s\-]\d{3}[\s\-]\d{3}(?![\d,\-])"
)
_UNANCHORED_CMND_CONTIGUOUS_RE = re.compile(
    r"(?i)(?<![\d,.\-/])\b\d{9}\b"
    r"(?!\s*(?:đồng|vnd|vnđ|usd|tỷ|triệu|nghìn|ngàn|cổ\s+phiếu|cp|%|năm))",
)

# 4. Passports (anchored or Vietnamese standard letter prefix + 7-8 digits).
_ANCHORED_PASSPORT_RE = re.compile(
    r"(?i)\b((?:số\s+)?(?:hộ\s+chiếu|passport)(?:\s*(?:số|no\.?|:))?\s*)"
    r"([A-Z0-9]{6,12})\b"
)
_UNANCHORED_VN_PASSPORT_RE = re.compile(r"\b[BCEMP]\d{7,8}\b")

# 5. Bank accounts (anchored by STK / Số tài khoản / TK: / Tài khoản: / Account No).
_BANK_ACCOUNT_RE = re.compile(
    r"(?i)\b((?:stk|số\s+tài\s+khoản|tài\s+khoản\s+ngân\s+hàng|"
    r"tk\s+ngân\s+hàng|account\s+no\.?)(?:\s*(?:số|:))?\s*"
    r"|(?:tk|tài\s+khoản)\s*:\s*)"
    r"(\d(?:[\s.\-/\u2010-\u2015_\u00a0]?\d){7,19})(?!\d)"
)

# 6. Email addresses.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

# 7. Vietnamese mobile & landline phone numbers (anchored and unanchored).
_ANCHORED_PHONE_RE = re.compile(
    r"(?i)\b((?:sđt|đt|điện\s+thoại|di\s+động|mobile|tel|phone|hotline|fax)"
    r"(?:\s*(?:liên\s+hệ|số|:|\.))?\s*)"
    r"((?:\+84|0084|84|0)(?:[\s.\-/\u2010-\u2015_\(\)\u00a0]?\d){8,10})(?!\d)"
)
_VN_MOBILE_RE = re.compile(
    rf"(?<![\d+])(?:\+84|0084|84|0){_SEP}"
    rf"(?:3{_SEP}[2-9]|5{_SEP}[25689]|7{_SEP}[06-9]|8{_SEP}[1-9]|9{_SEP}[0-46-9])"
    rf"(?:{_SEP}\d){{7}}(?!\d)"
)
_VN_LANDLINE_RE = re.compile(
    rf"(?<![\d+])(?:\+84|0084|0){_SEP}2{_SEP}\d(?:{_SEP}\d){{8}}(?!\d)"
)

# 8. Personal contact / signature footer block triggers near end of disclosure.
_FOOTER_PHRASE = (
    r"(?:"
    r"thông\s+tin\s+liên\s+hệ(?:\s+cá\s+nhân)?|"
    r"người\s+liên\s+hệ|"
    r"người\s+lập\s+biểu|"
    r"người\s+được\s+ủy\s+quyền\s+công\s+bố\s+thông\s+tin|"
    r"chữ\s+ký\s+và\s+họ\s+tên|"
    r"ký,\s*ghi\s+rõ\s+họ\s+tên|"
    r"contact\s+(?:person|details|information)"
    r")\s*[:\-]?"
)
_CONTACT_FOOTER_START_RE = re.compile(rf"(?i)^\s*{_FOOTER_PHRASE}")
_CONTACT_FOOTER_INLINE_RE = re.compile(rf"(?i)\s{{2,}}({_FOOTER_PHRASE}.*)$")

_PERSONAL_FOOTER_SIGNAL_RE = re.compile(
    r"(?i)(?:\[REDACTED_(?:EMAIL|PHONE|ID|BANK_ACCOUNT|PASSPORT)\]|"
    r"điện\s+thoại|sđt|email|thư\s+điện\s+tử|địa\s+chỉ\s+liên\s+hệ|"
    r"ký\s+tên|đã\s+ký|chữ\s+ký|cccd|cmnd|hộ\s+chiếu)"
)


@dataclass(frozen=True, slots=True)
class PiiScrubResult:
    """Result of local Vietnamese PII scrubbing."""

    scrubbed_text: str
    redactions_count: int
    categories: dict[str, int] = field(default_factory=dict)


def _normalize_and_strip_cf(text: str) -> str:
    """Normalize NFKC and strip invisible Unicode format characters (category Cf)."""
    normalized = unicodedata.normalize("NFKC", text)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")


def _strip_contact_footer_blocks(text: str) -> tuple[str, int]:
    """Strip personal signature/contact footer blocks near the end of a page/document."""
    lines = text.splitlines()
    if not lines:
        return text, 0

    output: list[str] = []
    removed_blocks = 0
    idx = 0
    total_lines = len(lines)

    while idx < total_lines:
        line = lines[idx]
        if _CONTACT_FOOTER_START_RE.match(line):
            # Look ahead up to 8 lines to verify this block is a personal contact/signature
            # footer rather than substantive financial body prose.
            window_end = min(total_lines, idx + 8)
            block_lines = lines[idx:window_end]
            block_text = "\n".join(block_lines)
            near_end = idx >= max(0, total_lines - 10)
            if _PERSONAL_FOOTER_SIGNAL_RE.search(block_text) or near_end:
                # Consume contiguous non-empty lines belonging to the footer block.
                end = idx + 1
                blank_run = 0
                while end < total_lines and (end - idx) < 8:
                    cur = lines[end].strip()
                    if not cur:
                        blank_run += 1
                        if blank_run >= 2:
                            break
                    else:
                        blank_run = 0
                        # Stop if a new numbered financial section begins.
                        if re.match(r"^(?:[IVX]+\.|[0-9]+\.\s+[A-ZÀ-Ỹ])", cur):
                            break
                    end += 1
                output.append("[REDACTED_CONTACT_FOOTER]")
                removed_blocks += 1
                idx = end
                continue
        inline_match = _CONTACT_FOOTER_INLINE_RE.search(line)
        if inline_match is not None and (
            _PERSONAL_FOOTER_SIGNAL_RE.search(inline_match.group(1))
            or idx >= max(0, total_lines - 10)
        ):
            prefix = line[: inline_match.start()].rstrip()
            output.append(
                f"{prefix} [REDACTED_CONTACT_FOOTER]"
                if prefix
                else "[REDACTED_CONTACT_FOOTER]"
            )
            removed_blocks += 1
            idx += 1
            continue
        output.append(line)
        idx += 1

    return "\n".join(output), removed_blocks


def scrub_vn_pii(text: str) -> PiiScrubResult:
    """Scrub Vietnamese personal identifiers locally before LLM prompt construction."""
    if not text:
        return PiiScrubResult(scrubbed_text="", redactions_count=0, categories={})

    cleaned = _normalize_and_strip_cf(text)
    counts: dict[str, int] = {}

    def _sub_counted(
        pattern: re.Pattern[str],
        replacement: str,
        category: str,
        current: str,
    ) -> str:
        updated, n = pattern.subn(replacement, current)
        if n > 0:
            counts[category] = counts.get(category, 0) + n
        return updated

    # Order matters: emails & bank accounts & anchored IDs first so digit sequences
    # are tagged with the most specific redaction marker.
    cleaned = _sub_counted(_EMAIL_RE, "[REDACTED_EMAIL]", "email", cleaned)
    cleaned = _sub_counted(
        _BANK_ACCOUNT_RE, r"\1[REDACTED_BANK_ACCOUNT]", "bank_account", cleaned
    )
    cleaned = _sub_counted(_ANCHORED_ID_RE, r"\1[REDACTED_ID]", "id_number", cleaned)
    cleaned = _sub_counted(
        _ANCHORED_PASSPORT_RE, r"\1[REDACTED_PASSPORT]", "passport", cleaned
    )
    cleaned = _sub_counted(_ANCHORED_PHONE_RE, r"\1[REDACTED_PHONE]", "phone", cleaned)
    cleaned = _sub_counted(_UNANCHORED_CCCD_RE, "[REDACTED_ID]", "cccd", cleaned)
    cleaned = _sub_counted(_VN_MOBILE_RE, "[REDACTED_PHONE]", "phone", cleaned)
    cleaned = _sub_counted(_VN_LANDLINE_RE, "[REDACTED_PHONE]", "phone", cleaned)
    cleaned = _sub_counted(
        _UNANCHORED_VN_PASSPORT_RE, "[REDACTED_PASSPORT]", "passport", cleaned
    )
    cleaned = _sub_counted(
        _UNANCHORED_CMND_LEADING_ZERO_RE, "[REDACTED_ID]", "cmnd", cleaned
    )
    cleaned = _sub_counted(
        _UNANCHORED_CMND_GROUPED_RE, "[REDACTED_ID]", "cmnd", cleaned
    )
    cleaned = _sub_counted(
        _UNANCHORED_CMND_CONTIGUOUS_RE, "[REDACTED_ID]", "cmnd", cleaned
    )

    cleaned, footer_blocks = _strip_contact_footer_blocks(cleaned)
    if footer_blocks > 0:
        counts["contact_footer"] = counts.get("contact_footer", 0) + footer_blocks

    total = sum(counts.values())
    return PiiScrubResult(
        scrubbed_text=cleaned,
        redactions_count=total,
        categories=counts,
    )


_SKIP_SCRUB_KEYS: frozenset[str] = frozenset(
    {
        "source_url",
        "url",
        "filing_id",
        "event_id",
        "issuer_id",
        "ticker",
        "snapshot_id",
        "period_end_date",
        "published_at",
        "event_date",
        "effective_available_at",
        "pdf_sha256",
    }
)


def scrub_structured_payload(payload: object) -> object:
    """Recursively scrub Vietnamese PII from unstructured string leaves (e.g., T4/T6)."""
    if isinstance(payload, str):
        return scrub_vn_pii(payload).scrubbed_text
    if isinstance(payload, dict):
        return {
            k: (v if str(k) in _SKIP_SCRUB_KEYS else scrub_structured_payload(v))
            for k, v in payload.items()
        }
    if isinstance(payload, list):
        return [scrub_structured_payload(item) for item in payload]
    if isinstance(payload, tuple):
        return tuple(scrub_structured_payload(item) for item in payload)
    return payload


__all__ = ["PiiScrubResult", "scrub_structured_payload", "scrub_vn_pii"]

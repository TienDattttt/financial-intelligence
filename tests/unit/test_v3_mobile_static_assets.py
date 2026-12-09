"""Unit tests for P0 Task 8 static Universal Links & public Store legal pages."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = REPO_ROOT / "frontend"
PUBLIC_DIR = FRONTEND_DIR / "public"
WELL_KNOWN_DIR = PUBLIC_DIR / ".well-known"

EXPECTED_UNIVERSAL_LINK_PATHS = [
    "/companies/*",
    "/auth/reset-password*",
    "/alerts*",
    "/investigations*",
]

RETIRED_LLM_PHRASES = (
    "gemini",
    "google ai studio",
    "cross_border_llm_rag",
    "llm xuyên biên giới",
    "llm rag",
)


def _load_check_frontend_compliance_text() -> Any:
    script_path = REPO_ROOT / "scripts" / "check_constraints.py"
    spec = importlib.util.spec_from_file_location("check_constraints", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.check_frontend_compliance_text


def test_aasa_is_valid_json_and_strictly_scoped() -> None:
    aasa_path = WELL_KNOWN_DIR / "apple-app-site-association"
    assert aasa_path.is_file(), f"Missing AASA file at {aasa_path}"

    raw_text = aasa_path.read_text(encoding="utf-8")
    data = json.loads(raw_text)

    assert '"/*"' not in raw_text, "AASA must never include global /* wildcard"
    assert "applinks" in data and isinstance(data["applinks"], dict)
    details = data["applinks"].get("details")
    assert isinstance(details, list) and len(details) >= 1

    entry = details[0]
    app_ids: list[str] = []
    if isinstance(entry.get("appID"), str):
        app_ids.append(entry["appID"])
    if isinstance(entry.get("appIDs"), list):
        app_ids.extend(str(item) for item in entry["appIDs"])
    assert any(app_id.endswith(".vn.finintel.mobile") for app_id in app_ids)
    assert any("TEAM_ID_PENDING" in app_id for app_id in app_ids)

    paths = entry.get("paths")
    assert isinstance(paths, list)
    assert paths == EXPECTED_UNIVERSAL_LINK_PATHS
    assert "/*" not in paths

    components = entry.get("components")
    assert isinstance(components, list)
    component_paths = [c.get("/") for c in components if isinstance(c, dict)]
    assert component_paths == EXPECTED_UNIVERSAL_LINK_PATHS
    assert "/*" not in component_paths


def test_assetlinks_is_valid_json_for_vn_finintel_mobile() -> None:
    assetlinks_path = WELL_KNOWN_DIR / "assetlinks.json"
    assert assetlinks_path.is_file(), f"Missing assetlinks.json at {assetlinks_path}"

    data = json.loads(assetlinks_path.read_text(encoding="utf-8"))
    assert isinstance(data, list) and len(data) >= 1

    entry = data[0]
    assert "delegate_permission/common.handle_all_urls" in entry["relation"]
    target = entry["target"]
    assert target["namespace"] == "android_app"
    assert target["package_name"] == "vn.finintel.mobile"
    fingerprints = target["sha256_cert_fingerprints"]
    assert isinstance(fingerprints, list) and len(fingerprints) >= 1
    assert all(isinstance(fp, str) and fp.strip() for fp in fingerprints)


def test_vercel_json_preserves_existing_and_adds_well_known_headers_and_rewrites() -> (
    None
):
    vercel_path = FRONTEND_DIR / "vercel.json"
    assert vercel_path.is_file()

    data = json.loads(vercel_path.read_text(encoding="utf-8"))
    assert data["framework"] == "nextjs"
    assert data["regions"] == ["sin1"]

    headers = data.get("headers", [])
    assert isinstance(headers, list)

    next_static = next(
        (h for h in headers if h.get("source") == "/_next/static/(.*)"), None
    )
    assert next_static is not None, "Must preserve existing /_next/static/(.*) header"

    well_known = next(
        (h for h in headers if h.get("source") == "/.well-known/(.*)"), None
    )
    assert well_known is not None, "Must define /.well-known/(.*) header rule"
    content_type_headers = [
        item
        for item in well_known.get("headers", [])
        if item.get("key", "").lower() == "content-type"
    ]
    assert any(
        item.get("value") == "application/json" for item in content_type_headers
    ), "Must serve /.well-known/(.*) with Content-Type: application/json"

    rewrites = data.get("rewrites", [])
    assert isinstance(rewrites, list)
    rewrite_map = {r.get("source"): r.get("destination") for r in rewrites}
    assert rewrite_map.get("/privacy") == "/privacy.html"
    assert rewrite_map.get("/account-deletion") == "/account-deletion.html"


def test_privacy_html_complies_with_pdpl_and_vn_legal_rules() -> None:
    privacy_path = PUBLIC_DIR / "privacy.html"
    assert privacy_path.is_file(), f"Missing {privacy_path}"

    content = privacy_path.read_text(encoding="utf-8")
    lower = content.lower()

    assert "<!doctype html>" in lower
    assert "<html" in lower and "</html>" in lower
    assert "<title>" in lower

    check_compliance = _load_check_frontend_compliance_text()
    findings = check_compliance("frontend/public/privacy.html", content)
    assert findings == [], f"Compliance violations in privacy.html: {findings}"

    for retired in RETIRED_LLM_PHRASES:
        assert retired not in lower, f"Retired LLM phrasing found: {retired}"

    # Strictly the 2 live ConsentPurposes
    assert "ACCOUNT_CORE" in content
    assert "ALERT_NOTIFICATIONS" in content

    # Core collected fields
    assert "email" in lower
    assert "display_name" in lower
    assert "device_label" in lower

    # Cross-border processors & PDPL export/legal disclaimer
    assert "expo push" in lower
    assert "apns" in lower
    assert "fcm" in lower
    assert "sentry" in lower
    assert "singapore" in lower
    assert "91/2025/qh15" in lower
    assert "/api/v3/auth/me/export" in lower
    assert "88/2014" in lower
    assert "56/2024/qh15" in lower


def test_account_deletion_html_documents_two_step_s24_sla_and_anonymized_retention() -> (
    None
):
    deletion_path = PUBLIC_DIR / "account-deletion.html"
    assert deletion_path.is_file(), f"Missing {deletion_path}"

    content = deletion_path.read_text(encoding="utf-8")
    lower = content.lower()

    assert "<!doctype html>" in lower
    assert "<html" in lower and "</html>" in lower
    assert "<title>" in lower

    check_compliance = _load_check_frontend_compliance_text()
    findings = check_compliance("frontend/public/account-deletion.html", content)
    assert findings == [], f"Compliance violations in account-deletion.html: {findings}"

    for retired in RETIRED_LLM_PHRASES:
        assert retired not in lower, f"Retired LLM phrasing found: {retired}"

    assert "s24" in lower
    assert "xóa tài khoản" in lower
    assert "x-confirm-password" in lower or "mật khẩu" in lower
    assert "15" in content
    assert "user_audit_logs" in content
    assert "365" in content
    assert "hitl_flag_feedback" in content
    assert "91/2025/qh15" in lower

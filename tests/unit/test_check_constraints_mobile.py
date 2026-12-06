"""Unit tests for P0 Task 9: mobile/alerts check_constraints & PDPL Art. 20 TIA."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_check_constraints() -> ModuleType:
    script_path = REPO_ROOT / "scripts" / "check_constraints.py"
    spec = importlib.util.spec_from_file_location("check_constraints", script_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _init_git_repo(repo_dir: Path) -> None:
    for cmd in (
        ["git", "init"],
        ["git", "config", "user.email", "test@finintel.local"],
        ["git", "config", "user.name", "FinIntel Test"],
    ):
        subprocess.run(cmd, cwd=repo_dir, check=True, capture_output=True, text=True)
    readme = repo_dir / "README.md"
    readme.write_text("# temp repo\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", "README.md"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo_dir,
        check=True,
        capture_output=True,
        text=True,
    )


def test_compliance_scan_catches_forbidden_wording_in_mobile_and_alerts(
    tmp_path: Path,
) -> None:
    cc = _load_check_constraints()

    # Constructed via concatenation so this test file never triggers naive scans.
    bad_credit = "Xếp hạng " + "tín " + "nhiệm nội bộ"
    bad_tier = "Bậc " + "tín " + "nhiệm R4"
    bad_advice = "Khuyến " + "nghị " + "mua/bán cổ phiếu"
    bad_partition = "Phân tầng " + "tín " + "nhiệm doanh nghiệp"

    files_with_violations = {
        "mobile/app/(tabs)/index.tsx": f"export const label = '{bad_credit}';\n",
        "mobile/src/screens/demo.tsx": f"export const tier = '{bad_tier}';\n",
        "mobile/tests/sample.test.ts": f"const note = '{bad_advice}';\n",
        "src/finintel/alerts/_expo_push.py": f'TITLE = "{bad_partition}"\n',
    }
    for rel, content in files_with_violations.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    findings = cc.check_frontend_compliance(tmp_path)
    finding_paths = {f.path.split(":")[0] for f in findings}
    assert finding_paths == set(files_with_violations.keys())
    assert all(f.rule == "forbidden-compliance-wording" for f in findings)


def test_compliance_scan_passes_clean_mobile_and_alerts_copy(tmp_path: Path) -> None:
    cc = _load_check_constraints()

    clean_files = {
        "mobile/app/(tabs)/index.tsx": (
            "export const label = 'Nhóm cảnh báo rủi ro tài chính định lượng (R1–R5)';\n"
        ),
        "mobile/src/screens/demo.tsx": (
            "export const note = 'Thông tin tham khảo định lượng, không phải đầu tư.';\n"
        ),
        "mobile/tests/sample.test.ts": "export const ok = true;\n",
        "src/finintel/alerts/_expo_push.py": (
            'TITLE = "Cảnh báo rủi ro định lượng doanh nghiệp niêm yết"\n'
        ),
    }
    for rel, content in clean_files.items():
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    assert cc.check_frontend_compliance(tmp_path) == []


def test_diff_floor_catches_ts_ignore_and_skip_in_mobile(tmp_path: Path) -> None:
    cc = _load_check_constraints()

    ts_ignore_line = "// @" + "ts-ignore"
    skip_line = "it" + ".skip" + "('temporarily disabled', () => {});"

    sup_findings = cc.check_diff_floor(
        [("mobile/app/companies/[ticker]/index.tsx", ts_ignore_line)],
        [],
        [],
    )
    assert any(
        f.rule == "silenced-checker"
        and f.path == "mobile/app/companies/[ticker]/index.tsx"
        for f in sup_findings
    )

    skip_findings = cc.check_diff_floor(
        [("mobile/tests/sample.test.ts", skip_line)],
        [],
        [],
    )
    assert any(
        f.rule == "test-skip-added" and f.path == "mobile/tests/sample.test.ts"
        for f in skip_findings
    )

    del_findings = cc.check_diff_floor([], [], ["mobile/tests/sample.test.ts"])
    assert any(
        f.rule == "test-file-deleted" and f.path == "mobile/tests/sample.test.ts"
        for f in del_findings
    )

    # Full run_checks against a real temporary git repo with mobile untracked files
    _init_git_repo(tmp_path)
    app_file = tmp_path / "mobile/app/companies/[ticker]/index.tsx"
    app_file.parent.mkdir(parents=True, exist_ok=True)
    app_file.write_text(
        f"{ts_ignore_line}\nexport default function Screen() {{}}\n", encoding="utf-8"
    )

    test_file = tmp_path / "mobile/tests/sample.test.ts"
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text(f"{skip_line}\n", encoding="utf-8")

    exit_code, repo_findings = cc.run_checks(tmp_path, explicit_base="HEAD")
    assert exit_code == 1
    rules_by_path = {(f.rule, f.path) for f in repo_findings}
    assert (
        "silenced-checker",
        "mobile/app/companies/[ticker]/index.tsx",
    ) in rules_by_path
    assert ("test-skip-added", "mobile/tests/sample.test.ts") in rules_by_path


def test_module_size_ratchet_enforces_1000_loc_on_mobile_and_exempts_generated(
    tmp_path: Path,
) -> None:
    cc = _load_check_constraints()
    _init_git_repo(tmp_path)

    oversized_app = tmp_path / "mobile/app/oversized.tsx"
    oversized_app.parent.mkdir(parents=True, exist_ok=True)
    oversized_app.write_text(
        "\n".join(f"export const line{i} = {i};" for i in range(1001)) + "\n",
        encoding="utf-8",
    )

    oversized_src = tmp_path / "mobile/src/oversized.ts"
    oversized_src.parent.mkdir(parents=True, exist_ok=True)
    oversized_src.write_text(
        "\n".join(f"export const v{i} = {i};" for i in range(1005)) + "\n",
        encoding="utf-8",
    )

    generated_src = tmp_path / "mobile/src/api.generated.ts"
    generated_src.write_text(
        "\n".join(f"export const g{i} = {i};" for i in range(1500)) + "\n",
        encoding="utf-8",
    )

    ok_src = tmp_path / "mobile/src/ok.ts"
    ok_src.write_text("export const ok = 1;\n", encoding="utf-8")

    findings = cc.check_module_sizes(
        tmp_path,
        "HEAD",
        {
            "mobile/app/oversized.tsx",
            "mobile/src/oversized.ts",
            "mobile/src/api.generated.ts",
            "mobile/src/ok.ts",
        },
    )
    assert {(f.rule, f.path) for f in findings} == {
        ("new-module-too-large", "mobile/app/oversized.tsx"),
        ("new-module-too-large", "mobile/src/oversized.ts"),
    }


def test_vn_regulatory_compliance_tia_documents_mobile_processors_and_retires_llm_rag() -> (
    None
):
    doc_path = REPO_ROOT / "docs" / "compliance" / "VN_REGULATORY_COMPLIANCE.md"
    doc_text = doc_path.read_text(encoding="utf-8")
    lower_full = doc_text.lower()

    for retired_phrase in (
        "gemini",
        "google ai studio",
        "cross_border_llm_rag",
        "llm xuyên biên giới",
        "llm rag",
    ):
        assert retired_phrase not in lower_full, (
            f"Retired LLM phrase still present in VN_REGULATORY_COMPLIANCE.md: {retired_phrase}"
        )

    assert "## 3." in doc_text
    tia_section = doc_text.split("## 3.", maxsplit=1)[1]
    tia_lower = tia_section.lower()

    for required in (
        "tia-finintel-2026-01",
        "điều 20",
        "91/2025/qh15",
        "expo push",
        "apns",
        "fcm",
        "sentry",
        "singapore",
        "account_core",
        "alert_notifications",
    ):
        assert required in tia_lower, f"Missing '{required}' in TIA Section 3"

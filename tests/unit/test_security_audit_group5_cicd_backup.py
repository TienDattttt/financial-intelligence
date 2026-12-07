"""Regression tests for Security Audit Run-1 Group 5 (CI/CD & Backup Hardening).

Covers:
1. ``backup-scripts:pg-superuser-dsn-exposed-in-process-argv``
2. ``cd-vps-vercel:workflow-dispatch-ssh-and-arith-injection``
3. ``cd-workflows:unpinned-remote-tool-execution-with-prod-secrets``
"""

from __future__ import annotations

import base64
import hashlib
import importlib
import re
import subprocess
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest

import scripts.backup_to_r2 as backup_to_r2
import scripts.verify_backup_restore as verify_backup_restore
from finintel.storage.object_store import ObjectStoreConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
ACTION_SHA_RE = re.compile(r"^[^@\s]+@[0-9a-f]{40}$")
YAML_MOD: Any = importlib.import_module("yaml")


def test_split_dsn_password_strips_userinfo_and_query_passwords() -> None:
    split_fn = getattr(backup_to_r2, "split_dsn_password")

    clean_uri, pw = split_fn(
        "postgresql://finintel:s3cr3t%21%2Bpw@db.finintel.internal:5432/finintel_app?sslmode=require"
    )
    assert (
        clean_uri
        == "postgresql://finintel@db.finintel.internal:5432/finintel_app?sslmode=require"
    )
    assert "s3cr3t" not in clean_uri
    assert pw == "s3cr3t!+pw"

    clean_query_uri, q_pw = split_fn(
        "postgres://finintel@db.finintel.internal:5432/ducklake_catalog"
        "?sslmode=require&Password=q_s3cr3t%2699&application_name=backup"
    )
    assert clean_query_uri == (
        "postgres://finintel@db.finintel.internal:5432/ducklake_catalog"
        "?sslmode=require&application_name=backup"
    )
    assert "q_s3cr3t" not in clean_query_uri
    assert "password" not in clean_query_uri.lower()
    assert q_pw == "q_s3cr3t&99"

    clean_no_pw, none_pw = split_fn(
        "postgresql://finintel@127.0.0.1:5432/dagster_state"
    )
    assert clean_no_pw == "postgresql://finintel@127.0.0.1:5432/dagster_state"
    assert none_pw is None


@pytest.mark.parametrize(
    "bad_dsn",
    [
        "host=127.0.0.1 port=5432 user=finintel password=s3cr3t dbname=finintel_app",
        "dbname=postgres password=topsecret",
        "http://finintel:s3cr3t@127.0.0.1:5432/finintel_app",
        "postgresql:///finintel_app",
        "postgresql://finintel:s3cr3t@/finintel_app",
        "postgresql://finintel:s3cr3t@127.0.0.1:5432/finintel_app\nmalicious",
        "",
    ],
)
def test_split_dsn_password_rejects_non_uri_or_malformed_dsn(bad_dsn: str) -> None:
    split_fn = getattr(backup_to_r2, "split_dsn_password")
    with pytest.raises(ValueError):
        split_fn(bad_dsn)


def test_run_pg_dump_and_pg_restore_keep_passwords_out_of_argv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_calls: list[tuple[list[str], dict[str, str]]] = []

    def fake_run(
        cmd: list[str],
        *,
        env: Mapping[str, str] | None = None,
        capture_output: bool = True,
        text: bool = True,
        check: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        _ = (capture_output, text, check)
        captured_calls.append((list(cmd), dict(env or {})))
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    dump_path = tmp_path / "finintel_app.dump"
    dump_path.write_bytes(b"PGDMP")

    secret_userinfo = "Sup3rS3cr3tUserinfoPw!"
    secret_query = "Qu3ryParamS3cr3tPw!"

    backup_to_r2._run_pg_dump(
        f"postgresql://finintel:{secret_userinfo}@127.0.0.1:5432/finintel_app?sslmode=prefer",
        dump_path,
    )
    verify_backup_restore._run_pg_restore(
        dump_path,
        f"postgresql://finintel@127.0.0.1:5432/finintel_app_restore?password={secret_query}",
    )

    assert len(captured_calls) == 2

    dump_cmd, dump_env = captured_calls[0]
    assert dump_cmd[0] == "pg_dump"
    assert (
        "postgresql://finintel@127.0.0.1:5432/finintel_app?sslmode=prefer" in dump_cmd
    )
    assert all(secret_userinfo not in arg for arg in dump_cmd)
    assert dump_env.get("PGPASSWORD") == secret_userinfo

    restore_cmd, restore_env = captured_calls[1]
    assert restore_cmd[0] == "pg_restore"
    assert (
        "--dbname=postgresql://finintel@127.0.0.1:5432/finintel_app_restore"
        in restore_cmd
    )
    assert all(secret_query not in arg for arg in restore_cmd)
    assert all("password=" not in arg.lower() for arg in restore_cmd)
    assert restore_env.get("PGPASSWORD") == secret_query

    with pytest.raises(ValueError):
        backup_to_r2._run_pg_dump("host=127.0.0.1 password=leak", dump_path)
    with pytest.raises(ValueError):
        verify_backup_restore._run_pg_restore(dump_path, "host=127.0.0.1 password=leak")


@pytest.mark.parametrize(
    "bad_cli_dsn",
    [
        "postgresql://finintel:cli_secret_999@127.0.0.1:5432/postgres",
        "postgresql://finintel@127.0.0.1:5432/postgres?password=cli_secret_999",
        "host=127.0.0.1 user=finintel password=cli_secret_999 dbname=postgres",
    ],
)
def test_verify_backup_restore_cli_rejects_password_or_non_uri_admin_dsn(
    bad_cli_dsn: str,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        verify_backup_restore.main(
            ["--backup-dir", str(tmp_path), "--admin-dsn", bad_cli_dsn]
        )
    assert exc_info.value.code != 0
    captured = capsys.readouterr()
    assert "cli_secret_999" not in captured.err
    assert "cli_secret_999" not in captured.out


def test_httpx_sigv4_r2_client_upload_list_paginate_and_delete_without_boto3(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FININTEL_S3_ACCESS_KEY_ID", "AKIA_TEST_R2_KEY")
    monkeypatch.setenv(
        "FININTEL_S3_SECRET_ACCESS_KEY", "SECRET_TEST_R2_VALUE_DO_NOT_LEAK"
    )
    monkeypatch.delenv("FININTEL_S3_SESSION_TOKEN", raising=False)

    cfg = ObjectStoreConfig(
        backend="r2",
        bucket="finintel-prod",
        prefix="finintel/lakehouse",
        endpoint_url="https://acct123456.r2.cloudflarestorage.com",
        region="auto",
        use_ssl=True,
    )

    real_import_module = importlib.import_module
    sentinel_boto3_client = object()

    class _FakeBoto3Module:
        @staticmethod
        def client(service_name: str, **kwargs: Any) -> object:
            assert service_name == "s3"
            assert kwargs["aws_access_key_id"] == "AKIA_TEST_R2_KEY"
            return sentinel_boto3_client

    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name, package=None: (
            _FakeBoto3Module() if name == "boto3" else real_import_module(name, package)
        ),
    )
    assert backup_to_r2._create_r2_client(cfg) is sentinel_boto3_client

    def block_boto3(name: str, package: str | None = None) -> Any:
        if name == "boto3" or name.startswith("boto3."):
            raise ModuleNotFoundError("No module named 'boto3'")
        return real_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", block_boto3)

    seen_requests: list[httpx.Request] = []
    seen_bodies: list[bytes] = []

    def mock_s3_handler(request: httpx.Request) -> httpx.Response:
        body = request.read()
        seen_requests.append(request)
        seen_bodies.append(body)

        auth = request.headers.get("Authorization", "")
        assert auth.startswith(
            "AWS4-HMAC-SHA256 Credential=AKIA_TEST_R2_KEY/20261206/auto/s3/aws4_request, "
        )
        assert "SignedHeaders=" in auth
        sig_match = re.search(r"Signature=([0-9a-f]{64})$", auth)
        assert sig_match is not None
        assert "SECRET_TEST_R2_VALUE_DO_NOT_LEAK" not in str(request.headers)

        if request.method == "PUT":
            expected_sha = hashlib.sha256(body).hexdigest()
            assert request.headers.get("x-amz-content-sha256") == expected_sha
            return httpx.Response(200, headers={"ETag": '"etag-1"'})

        if request.method == "GET" and request.url.params.get("list-type") == "2":
            token = request.url.params.get("continuation-token")
            if token is None:
                xml_page_1 = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    "<IsTruncated>true</IsTruncated>"
                    "<NextContinuationToken>tok-page-2</NextContinuationToken>"
                    "<Contents>"
                    "<Key>finintel/lakehouse/backups/20261101T000000Z/finintel_app.dump</Key>"
                    "<LastModified>2026-11-01T00:00:00.000Z</LastModified>"
                    "<Size>4096</Size>"
                    "</Contents>"
                    "</ListBucketResult>"
                )
                return httpx.Response(200, content=xml_page_1.encode("utf-8"))
            assert token == "tok-page-2"
            xml_page_2 = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                "<IsTruncated>false</IsTruncated>"
                "<Contents>"
                "<Key>finintel/lakehouse/backups/20261102T000000Z/finintel_backup.json</Key>"
                "<LastModified>2026-11-02T01:30:00Z</LastModified>"
                "<Size>512</Size>"
                "</Contents>"
                "</ListBucketResult>"
            )
            return httpx.Response(200, content=xml_page_2.encode("utf-8"))

        if request.method == "POST" and "delete" in request.url.params:
            expected_md5 = base64.b64encode(
                hashlib.md5(body, usedforsecurity=False).digest()
            ).decode("ascii")
            assert request.headers.get("Content-MD5") == expected_md5
            del_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<DeleteResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                "<Deleted><Key>finintel/lakehouse/backups/old/a.dump</Key></Deleted>"
                "</DeleteResult>"
            )
            return httpx.Response(200, content=del_xml.encode("utf-8"))

        return httpx.Response(404)

    fallback_client = backup_to_r2._create_r2_client(cfg)
    client_cls = getattr(backup_to_r2, "_HttpxSigV4R2Client")
    assert isinstance(fallback_client, client_cls)

    fixed_now = datetime(2026, 12, 6, 12, 0, 0, tzinfo=UTC)
    client = client_cls(
        cfg,
        transport=httpx.MockTransport(mock_s3_handler),
        now_fn=lambda: fixed_now,
    )

    sample_file = tmp_path / "ducklake_catalog.dump"
    payload = b"PGDMP-offline-r2-sigv4-payload"
    sample_file.write_bytes(payload)

    client.upload_file(
        str(sample_file),
        "finintel-prod",
        "finintel/lakehouse/backups/20261206T120000Z/ducklake_catalog.dump",
    )
    assert seen_bodies[0] == payload

    pages = list(
        client.get_paginator("list_objects_v2").paginate(
            Bucket="finintel-prod",
            Prefix="finintel/lakehouse/backups/",
        )
    )
    assert len(pages) == 2
    items = [item for page in pages for item in page.get("Contents", [])]
    assert len(items) == 2
    assert items[0]["Size"] == 4096
    assert isinstance(items[0]["LastModified"], datetime)
    assert items[0]["LastModified"].tzinfo is not None

    del_res = client.delete_objects(
        Bucket="finintel-prod",
        Delete={"Objects": [{"Key": "finintel/lakehouse/backups/old/a.dump"}]},
    )
    assert del_res["Errors"] == []
    assert del_res["Deleted"] == [{"Key": "finintel/lakehouse/backups/old/a.dump"}]

    xxe_client = client_cls(
        cfg,
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                content=b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><DeleteResult/>',
            )
        ),
        now_fn=lambda: fixed_now,
    )
    with pytest.raises(ValueError, match="DOCTYPE|ENTITY"):
        xxe_client.delete_objects(
            Bucket="finintel-prod",
            Delete={"Objects": [{"Key": "k"}]},
        )


def _iter_workflow_steps(wf: Mapping[str, Any]) -> list[tuple[str, Mapping[str, Any]]]:
    out: list[tuple[str, Mapping[str, Any]]] = []
    jobs = wf.get("jobs", {})
    if isinstance(jobs, Mapping):
        for job_id, job in jobs.items():
            if isinstance(job, Mapping):
                for step in job.get("steps", []):
                    if isinstance(step, Mapping):
                        out.append((str(job_id), step))
    return out


def test_cd_vps_vercel_workflow_injection_and_supply_chain_hardening() -> None:
    wf_path = REPO_ROOT / ".github" / "workflows" / "cd-vps-vercel.yml"
    raw = wf_path.read_text(encoding="utf-8")
    wf = YAML_MOD.safe_load(raw)
    assert isinstance(wf, dict)

    on_cfg = wf.get("on") or wf.get(True)
    assert isinstance(on_cfg, dict)
    inputs = on_cfg["workflow_dispatch"]["inputs"]
    assert inputs["max_p95_ms"]["type"] == "number"

    jobs = wf["jobs"]
    assert jobs["deploy-vps"].get("environment") == "production"
    assert jobs["deploy-vercel"].get("environment") == "production"

    for _, step in _iter_workflow_steps(wf):
        if "uses" in step:
            assert ACTION_SHA_RE.fullmatch(str(step["uses"])), (
                f"Unpinned GitHub Action in cd-vps-vercel.yml: {step['uses']!r}"
            )

    assert 'eval "cd' not in raw
    assert "npx --yes vercel" not in raw
    assert "pip install" not in raw
    assert "printf -v REMOTE_CMD 'bash -s -- %q %q %q %q'" in raw
    assert "git merge-base --is-ancestor" in raw
    assert 'git checkout --detach "$COMMIT_SHA"' in raw
    assert "trap 'rm -rf .vercel' EXIT" in raw

    vercel_steps = jobs["deploy-vercel"]["steps"]
    install_cli_steps = [
        s
        for s in vercel_steps
        if "vercel cli" in str(s.get("name", "")).lower()
        and "install" in str(s.get("name", "")).lower()
    ]
    assert len(install_cli_steps) == 1
    install_env_dump = str(install_cli_steps[0].get("env", {}))
    assert "secrets." not in install_env_dump
    assert "sha256sum -c -" in str(install_cli_steps[0].get("run", ""))

    verify_steps = [
        s for s in vercel_steps if "Verify live Vercel proxy" in str(s.get("name", ""))
    ]
    assert len(verify_steps) == 1
    verify_run = str(verify_steps[0]["run"])
    guard_pos = verify_run.find("^[0-9]{1,6}$")
    arith_pos = verify_run.find("$(( 10#$MAX_P95_MS + 400 ))")
    assert guard_pos != -1 and arith_pos != -1 and guard_pos < arith_pos


def test_free_etl_fallback_mobile_e2e_and_deploy_vps_supply_chain_hardening() -> None:
    etl_path = REPO_ROOT / ".github" / "workflows" / "free-etl-fallback.yml"
    etl_raw = etl_path.read_text(encoding="utf-8")
    etl_wf = YAML_MOD.safe_load(etl_raw)
    assert isinstance(etl_wf, dict)
    assert "--with boto3" not in etl_raw
    assert "pip install" not in etl_raw
    assert etl_wf["jobs"]["backup-catalog"].get("environment") == "production"
    for _, step in _iter_workflow_steps(etl_wf):
        if "uses" in step:
            assert ACTION_SHA_RE.fullmatch(str(step["uses"]))

    mobile_path = REPO_ROOT / ".github" / "workflows" / "mobile-ci-e2e.yml"
    mobile_raw = mobile_path.read_text(encoding="utf-8")
    mobile_wf = YAML_MOD.safe_load(mobile_raw)
    assert isinstance(mobile_wf, dict)
    assert "reactivecircus/android-emulator-runner" not in mobile_raw
    assert "get.maestro.mobile.dev" not in mobile_raw

    maestro_install_steps: list[Mapping[str, Any]] = []
    for _, step in _iter_workflow_steps(mobile_wf):
        step_name = str(step.get("name", ""))
        step_env = str(step.get("env", {}))
        step_run = str(step.get("run", ""))
        if "Install version-pinned Maestro CLI" in step_name:
            maestro_install_steps.append(step)
            assert "secrets." not in step_env
            assert "sha256sum -c -" in step_run or "shasum -a 256 -c -" in step_run
        if "MAESTRO_TEST_PASSWORD" in step_env or "MAESTRO_TEST_EMAIL" in step_env:
            assert "curl " not in step_run
            assert "sdkmanager" not in step_run

    assert len(maestro_install_steps) == 2

    deploy_sh_path = REPO_ROOT / "scripts" / "deploy_vps.sh"
    deploy_sh = deploy_sh_path.read_text(encoding="utf-8")
    assert "get.docker.com" not in deploy_sh
    assert "| sudo sh" not in deploy_sh
    assert "9DC858229FC7DD38854AE2D88D81803C0EBFCD88" in deploy_sh
    assert "--import-options show-only" in deploy_sh
    assert "signed-by=/etc/apt/keyrings/docker.gpg" in deploy_sh
    assert "^[0-9]{1,6}$" in deploy_sh

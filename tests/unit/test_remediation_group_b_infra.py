"""Unit tests for Group B Docker/Compose/Caddy/Prometheus contracts (B2, B5, B7, B12, C4, C11)."""

from __future__ import annotations

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_b2_dockerfile_multistage_dagster_ml_and_default_slim_serving() -> None:
    """B2: Dockerfile defines 'dagster' stage with --group ml and final 'serving' stage without ml."""
    content = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "AS base" in content
    assert "AS dagster" in content
    assert "AS serving" in content
    # Final stage MUST be 'serving' so default builds (e.g. docker-compose.vps-api.yml) stay slim.
    assert content.rindex("AS serving") > content.rindex("AS dagster")
    dagster_segment = content[
        content.index("AS dagster") : content.rindex("AS serving")
    ]
    assert "--group ml" in dagster_segment
    base_segment = content[: content.index("AS dagster")]
    assert "--group ml" not in base_segment
    # Locked invariants required by existing test_option_b_dagster & test_v3_infra_ha_storage:
    assert "ghcr.io/astral-sh/uv:0.9.30" in content
    assert "dagster.postgres.yaml" in content
    assert "USER finintel" in content


def test_b2_b5_c11_docker_compose_targets_cookie_and_dagster_alert_envs() -> None:
    """B2/B5/C11: docker-compose.yml wires build targets, HTTP cookie flag, and dagster alert delivery envs."""
    compose = yaml.safe_load(
        (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    )
    services = compose["services"]

    assert services["api"]["build"]["target"] == "serving"
    assert services["dagster-daemon"]["build"]["target"] == "dagster"
    assert services["dagster-webserver"]["build"]["target"] == "dagster"

    api_env = services["api"]["environment"]
    assert "FININTEL_COOKIE_SECURE" in api_env
    assert ":-0}" in str(api_env["FININTEL_COOKIE_SECURE"])

    daemon_env = services["dagster-daemon"]["environment"]
    assert "FININTEL_ALERT_DELIVERY_ENABLED" in daemon_env
    assert ":-true}" in str(daemon_env["FININTEL_ALERT_DELIVERY_ENABLED"])
    assert "FININTEL_AGENT_ALERT_ENQUEUE_ENABLED" in daemon_env
    assert "FININTEL_EXPO_ACCESS_TOKEN" in daemon_env


def test_b7_b12_vps_compose_r2_env_parity_and_honest_header_comments() -> None:
    """B7/B12: docker-compose.vps-api.yml documents split-architecture (no fake --profile etl) and gives alert-dispatcher R2 envs."""
    raw = (REPO_ROOT / "docker-compose.vps-api.yml").read_text(encoding="utf-8")
    assert "--profile etl" not in raw

    compose = yaml.safe_load(raw)
    disp_env = compose["services"]["alert-dispatcher"]["environment"]
    for key in (
        "FININTEL_OBJECT_STORE_BACKEND",
        "FININTEL_OBJECT_STORE_BUCKET",
        "FININTEL_OBJECT_STORE_PREFIX",
        "FININTEL_R2_ENDPOINT_URL",
        "FININTEL_S3_REGION",
        "FININTEL_S3_ACCESS_KEY_ID",
        "FININTEL_S3_SECRET_ACCESS_KEY",
    ):
        assert key in disp_env, f"Missing {key} on alert-dispatcher"
    # Per Verified Audit §2.6, alert-dispatcher uses PostgreSQL advisory locks + claims, not Valkey.
    assert "FININTEL_VALKEY_URL" not in disp_env


def test_b12_prometheus_scrapes_api_service_and_c4_caddyfile_rewrites_static_legal_pages() -> (
    None
):
    """B12/C4: Prometheus targets api:8000 and Caddyfile rewrites exact /privacy and /account-deletion."""
    prom = yaml.safe_load(
        (REPO_ROOT / "config" / "prometheus.yml").read_text(encoding="utf-8")
    )
    targets = prom["scrape_configs"][0]["static_configs"][0]["targets"]
    assert targets == ["api:8000"]

    caddy = (REPO_ROOT / "config" / "gateway" / "Caddyfile").read_text(encoding="utf-8")
    assert "rewrite /privacy /privacy.html" in caddy
    assert "rewrite /account-deletion /account-deletion.html" in caddy

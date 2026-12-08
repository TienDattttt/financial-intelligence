#!/usr/bin/env bash
# FinIntel One-Command Singapore VPS Bootstrap & Deploy Script (Ubuntu 22.04/24.04 ARM64 & x86_64)
# Works identically on Oracle Cloud Always Free (Singapore), Google Cloud Trial (asia-southeast1),
# or any Ubuntu VPS.
#
# Usage:
#   chmod +x scripts/deploy_vps.sh
#   ./scripts/deploy_vps.sh --env-file .env.vps [--skip-pull] [--require-market-overlay]

set -euo pipefail

ENV_FILE=".env.vps"
COMPOSE_FILE="docker-compose.vps-api.yml"
SKIP_PULL=0
REQUIRE_MARKET_OVERLAY=0
MAX_P95_MS=500

while [[ $# -gt 0 ]]; do
  case "$1" in
    --env-file)
      ENV_FILE="$2"
      shift 2
      ;;
    --compose-file)
      COMPOSE_FILE="$2"
      shift 2
      ;;
    --skip-pull)
      SKIP_PULL=1
      shift
      ;;
    --require-market-overlay)
      REQUIRE_MARKET_OVERLAY=1
      shift
      ;;
    --max-p95-ms)
      MAX_P95_MS="$2"
      shift 2
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

log() {
  printf '[deploy_vps] %s\n' "$*"
}

if [[ ! "$MAX_P95_MS" =~ ^[0-9]{1,6}$ ]]; then
  echo "ERROR: --max-p95-ms must be a non-negative integer up to 6 digits." >&2
  exit 2
fi

if ! command -v docker >/dev/null 2>&1; then
  log "Docker not found. Installing official Docker Engine + Compose plugin from signed APT repository..."
  sudo apt-get update -y
  sudo apt-get install -y --no-install-recommends ca-certificates curl gnupg
  sudo install -m 0755 -d /etc/apt/keyrings
  TMP_KEY="$(mktemp)"
  trap 'rm -f "$TMP_KEY"' EXIT
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o "$TMP_KEY"
  if [[ -n "${FININTEL_DOCKER_APT_GPG_SHA256:-}" ]]; then
    if [[ ! "$FININTEL_DOCKER_APT_GPG_SHA256" =~ ^[0-9a-fA-F]{64}$ ]]; then
      echo "ERROR: FININTEL_DOCKER_APT_GPG_SHA256 must be a 64-character hex digest." >&2
      exit 1
    fi
    printf '%s  %s\n' "${FININTEL_DOCKER_APT_GPG_SHA256,,}" "$TMP_KEY" | sha256sum -c -
  fi
  EXPECTED_DOCKER_FPR="9DC858229FC7DD38854AE2D88D81803C0EBFCD88"
  GPG_COLON_OUT="$(gpg --batch --with-colons --import-options show-only --import "$TMP_KEY")"
  PUB_COUNT="$(printf '%s\n' "$GPG_COLON_OUT" | awk -F: '$1 == "pub" { c++ } END { print c+0 }')"
  PRIMARY_FPR="$(printf '%s\n' "$GPG_COLON_OUT" | awk -F: '$1 == "pub" { want=1; next } want && $1 == "fpr" { print $10; exit }')"
  if [[ "$PUB_COUNT" -ne 1 ]] || [[ "$PRIMARY_FPR" != "$EXPECTED_DOCKER_FPR" ]]; then
    echo "ERROR: Docker APT GPG key fingerprint verification failed." >&2
    exit 1
  fi
  sudo gpg --batch --yes --dearmor -o /etc/apt/keyrings/docker.gpg "$TMP_KEY"
  sudo chmod a+r /etc/apt/keyrings/docker.gpg
  rm -f "$TMP_KEY"
  trap - EXIT
  ARCH="$(dpkg --print-architecture)"
  CODENAME="$(. /etc/os-release && echo "${VERSION_CODENAME}")"
  if [[ ! "$ARCH" =~ ^[a-z0-9-]+$ ]] || [[ ! "$CODENAME" =~ ^[a-z0-9-]+$ ]]; then
    echo "ERROR: Unable to determine safe Ubuntu architecture/codename for Docker APT repo." >&2
    exit 1
  fi
  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu %s stable\n' \
    "$ARCH" "$CODENAME" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null
  sudo apt-get update -y
  sudo apt-get install -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-compose-plugin
  sudo usermod -aG docker "$USER" || true
fi

if ! docker compose version >/dev/null 2>&1; then
  log "Installing docker-compose-plugin..."
  sudo apt-get update -y
  sudo apt-get install -y docker-compose-plugin
fi

if command -v ufw >/dev/null 2>&1; then
  if sudo ufw status | grep -q "Status: active"; then
    sudo ufw allow 22/tcp >/dev/null || true
    sudo ufw allow 80/tcp >/dev/null || true
    sudo ufw allow 443/tcp >/dev/null || true
    sudo ufw allow 443/udp >/dev/null || true
  fi
fi

if [[ ! -f "$ENV_FILE" ]]; then
  echo "ERROR: $ENV_FILE not found. Copy from docs/runbooks/vps_singapore_deploy.md first." >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

for required_var in FININTEL_PG_PASSWORD FININTEL_AGENT_PG_PASSWORD FININTEL_DUCKLAKE_RO_PASSWORD FININTEL_APP_PUBLIC_URL FININTEL_CORS_ORIGINS; do
  if [[ -z "${!required_var:-}" ]]; then
    echo "ERROR: Required variable $required_var is missing in $ENV_FILE." >&2
    exit 1
  fi
done

if [[ "${FININTEL_AGENT_LLM_PROVIDER:-gemini}" == "gemini" ]] && [[ -z "${GEMINI_API_KEY:-}" ]]; then
  log "WARNING: FININTEL_AGENT_LLM_PROVIDER=gemini but GEMINI_API_KEY is empty; agent-worker will degrade to DETERMINISTIC_ONLY."
fi

DATA_DIR="${FININTEL_HOST_DATA_ROOT:-./data}"
if [[ ! -d "$DATA_DIR" ]]; then
  mkdir -p "$DATA_DIR"
fi
if [[ ! -f "${DATA_DIR}/regulatory_ledger/disclosure_pdf_catalog.parquet" ]]; then
  log "WARNING: ${DATA_DIR}/regulatory_ledger/disclosure_pdf_catalog.parquet not found; PDF T7 extraction will fall back to HTML/abstain."
fi

if [[ "$SKIP_PULL" -eq 0 ]] && [[ -d ".git" ]]; then
  log "Pulling latest main from origin..."
  git pull --ff-only origin main
fi

log "Validating Compose config ($COMPOSE_FILE)..."
docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" config --quiet

log "Building and starting FinIntel Singapore backend stack..."
docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" up -d --build --remove-orphans

log "Waiting for /health/ready on local API..."
BOOT_OK=0
for _ in $(seq 1 36); do
  if docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T api \
    uv run --no-sync python -c "import urllib.request, json; r=json.loads(urllib.request.urlopen('http://127.0.0.1:8000/health/ready', timeout=5).read()); assert r.get('status')=='ready'" >/dev/null 2>&1; then
    BOOT_OK=1
    break
  fi
  sleep 5
done

docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" ps

if [[ "$BOOT_OK" -ne 1 ]]; then
  echo "ERROR: API did not become ready within timeout." >&2
  docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" logs --tail=80 api app-migrate postgres
  exit 1
fi

log "Waiting for agent-worker heartbeat readiness..."
WORKER_OK=0
for _ in $(seq 1 24); do
  if docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T agent-worker \
    /app/.venv/bin/python -c "import os, time; st = os.stat('/tmp/finintel_agent_heartbeat'); raise SystemExit(0 if (time.time() - st.st_mtime) < 90 else 1)" >/dev/null 2>&1; then
    WORKER_OK=1
    break
  fi
  sleep 5
done
if [[ "$WORKER_OK" -ne 1 ]]; then
  echo "ERROR: agent-worker did not become healthy within timeout." >&2
  docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" logs --tail=80 agent-worker app-migrate postgres
  exit 1
fi

log "Verifying Caddy blocks /metrics (403)..."
METRICS_CODE="$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/metrics || echo 000)"
if [[ "$METRICS_CODE" != "403" ]]; then
  log "WARNING: Local Caddy http://127.0.0.1/metrics returned $METRICS_CODE (expected 403 unless HTTPS redirect is active)."
fi

log "Running post-deploy cache pre-warm & latency smoke gate (p95 <= ${MAX_P95_MS}ms)..."
PREWARM_ARGS=(
  --base-url "http://127.0.0.1:8000"
  --max-p95-ms "$MAX_P95_MS"
  --require-cache
)
if [[ "$REQUIRE_MARKET_OVERLAY" -eq 1 ]]; then
  PREWARM_ARGS+=(--require-market-overlay)
fi

docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" exec -T api \
  uv run --no-sync python scripts/prewarm_demo.py "${PREWARM_ARGS[@]}"

log "Deployment verified successfully!"

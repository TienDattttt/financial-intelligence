# FinIntel deployment and catalog backups

The Compose deployment runs Caddy, the API, Dagster, PostgreSQL and Valkey on one host such as an OCI VM. The Next.js frontend can run on Vercel. DuckLake uses local storage by default. Configure R2 separately when the catalog and its data files are intended to use object storage.

## Start on a new or existing host

1. Set `FININTEL_API_DOMAIN`, `FININTEL_PG_USER`, `FININTEL_PG_PASSWORD`, `FININTEL_CORS_ORIGINS`, `FININTEL_APP_PUBLIC_URL`, and `FININTEL_HOST_DATA_ROOT` in the host `.env`. Use a URI-safe database password, such as a generated hex string, because Compose embeds it in database URLs. Keep this file outside version control.
2. Make the data directory writable by UID/GID 10001 for Dagster. Set `FHSC_API_KEY` and optionally `VNSTOCK_FHSC_KEY_CREATED_AT` for online ingestion. For a preloaded environment, point `FININTEL_HOST_DATA_ROOT` at the prepared archive.
3. If using R2, set `FININTEL_OBJECT_STORE_BACKEND=r2`, `FININTEL_OBJECT_STORE_BUCKET`, `FININTEL_OBJECT_STORE_PREFIX`, `FININTEL_R2_ENDPOINT_URL`, `FININTEL_S3_ACCESS_KEY_ID`, and `FININTEL_S3_SECRET_ACCESS_KEY`. The reader and writer use the same prefix. Provision the RAG corpus separately before enabling document investigation. Set `GEMINI_API_KEY` to enable Gemini and set `FININTEL_RESEND_API_KEY` with `FININTEL_EMAIL_FROM` for transactional email.
4. Validate configuration and start the stack.

   ```sh
   docker compose -f docker-compose.free.yml config --quiet
   docker compose -f docker-compose.free.yml up -d --build
   docker compose -f docker-compose.free.yml ps -a
   docker compose -f docker-compose.free.yml logs app-migrate
   curl --fail --silent --show-error https://api.example.com/health/ready
   ```

   `app-migrate` applies all application SQL migrations before the API and daemon start. It is safe to rerun against the same volume. Liveness answers before the first data snapshot is published. Check readiness and `X-Snapshot-ID` on `/api/v1/snapshot/overview` before admitting users. Public `/metrics` is blocked by Caddy.
5. Deploy `frontend/` to Vercel using `FININTEL_API_ORIGIN=https://api.example.com` in the build environment. The Next.js server proxies `/api/*` to that origin. Set `FININTEL_CORS_ORIGINS` to the exact frontend origin when the browser calls the API directly.

## Back up and restore the DuckLake catalog

Manual dispatch of **Free Cloud DuckLake Catalog Backup to R2** defaults to a dry run. Configure GitHub secrets `FININTEL_DUCKLAKE_PG_DSN`, `FININTEL_OBJECT_STORE_BUCKET`, `FININTEL_R2_ENDPOINT_URL`, `FININTEL_S3_ACCESS_KEY_ID`, and `FININTEL_S3_SECRET_ACCESS_KEY` before a live run. If the deployment uses a custom prefix, set the repository variable `FININTEL_OBJECT_STORE_PREFIX` to match it. The runner must be able to reach the catalog PostgreSQL endpoint without publishing the private database to the internet. A self-hosted runner on the private network is one option after updating the workflow's runner label.

The workflow saves one PostgreSQL catalog dump plus a manifest. Schedule ingestion and snapshot publication separately with Dagster. Retain and back up all referenced DuckLake objects, `state.sqlite`, and the other PostgreSQL databases separately. A catalog dump can reference data files that DuckLake maintenance has since deleted, so rehearse restoring the dump together with retained matching data into an isolated environment before promising a recovery window.

```sh
PYTHONPATH=src uv run --no-sync python scripts/backup_to_r2.py --dry-run \
  --bucket finintel-r2-dryrun \
  --endpoint-url https://example-account.r2.cloudflarestorage.com
```

For a host-run backup, install a compatible `pg_dump` and replace the dry-run invocation with `PYTHONPATH=src uv run --no-sync --with boto3==1.40.48 python scripts/backup_to_r2.py` after exporting the deployment values. The catalog backup script keeps the newest dump and its manifest together, prunes older backup sets according to the retention window and uses an 8 GiB budget for those sets. Track usage of live data and backups separately.

Download both `finintel_backup.json` and its `pg_primary.dump` to a trusted restore host. Restore into a separate database with `pg_restore --exit-on-error --no-owner --no-privileges -d "$FININTEL_RESTORE_PG_DSN" pg_primary.dump`. Start an isolated API against the restored catalog and matching data objects, then verify readiness and representative queries against the expected snapshot ID before changing production configuration.

## Separate hosted services

A deployment split across Vercel, Hugging Face, Neon, Upstash and R2 needs explicit service-specific environment and its own Dagster host. The API image starts Granian by default. Apply `config/migrations/app_v3_*.sql` to the application database in numeric order and run the full-stack smoke test before publishing the split deployment. The catalog backup workflow is independent of that deployment.

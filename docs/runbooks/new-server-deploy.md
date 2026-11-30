# New-server deploy

This runbook takes a new server from nothing to serving the platform: server, DNS,
GitHub settings, the environment file, the data, the first deploy and the checks after it.

**Status on 2026-11-29.** Production has been offline since about 2026-10-09, and the old
single-host stack is not coming back (decision D14). The Deploy workflow
(`.github/workflows/deploy.yml`) is disabled (`disabled_manually`) until a new server
exists, and the GitHub `production` environment has no protection rules. Nothing deploys
until step 6 of section 6 re-enables it.

Every procedure here was rehearsed on 2026-11-29 on a development machine: the production
compose file and Caddyfile, and images built exactly as the workflow builds them. Section 9
says what the rehearsal proved and where it differs from a real server.

Placeholders stand for values the owner supplies. None of them belongs in the repository:

| Placeholder | Meaning |
|---|---|
| `<SERVER_HOST>`, `<SERVER_USER>` | the new server's address and SSH user |
| `<APP_HOST>`, `<API_HOST>`, `<JOBS_HOST>` | the admissions SPA, the API and the jobs-ops SPA host names (`APP_HOST`, `API_HOST`, `JOBS_HOST` in the environment file) |
| `<OWNER>/<REPO>` | the GitHub repository |
| `<BACKUP_BUCKET>` | the object-storage bucket for database dumps (`BACKUP_BUCKET`) |

## 1. Server prerequisites

- Ubuntu LTS on x86_64, at least 2 vCPU, 2 GB of memory and 2 GB of swap. The compose
  file's memory limits add up to about 1.9 GB (`deploy/docker-compose.prod.yml`).
- Disk for two generations of images, because the deploy keeps the previous ones for its
  rollback: on the rehearsal machine the backend image is about 1 GB and the frontend image
  about 100 MB. Add the database, one dump in `/tmp` while a backup runs, and the container
  logs. The deploy stops before pulling when the root file system is 85% full
  (`deploy/disk_gate.sh`; `DISK_THRESHOLD`, clamped to 50-95).
- Docker Engine with the Compose v2 plugin. The deploy uses `docker compose up -d --wait`
  when it exists.
- A stable public address, because DNS points at it.
- Inbound: 22 for SSH (ideally from the operator's address only), and 80 and 443 from
  anywhere. Nothing else: Postgres and Redis never get a host port.
- Outbound HTTPS: the container registry (GHCR), Let's Encrypt, object storage (uploads
  and backups), the payment provider's API, the error tracker, and SMTPS on 465.
- A deploy directory, `~/mihas`, which holds the compose file, `disk_gate.sh`, `.env`,
  `backup-db.sh` and the setup scripts.

`deploy/RUNBOOK.md` section 1 has the swap and Docker commands, and section 9 has the host
hardening.

## 2. DNS

- Create A records for `<APP_HOST>`, `<API_HOST>` and `<JOBS_HOST>` that point at the
  server. Lower their TTL a day ahead (`deploy/RUNBOOK.md` section 5).
- Caddy gets its certificates only once DNS points at the server and ports 80 and 443 are
  open. Until then, check the stack with `curl -k --resolve` (`deploy/RUNBOOK.md` section 4).
- `apps/admissions/Caddyfile` serves exactly those three names. A tenant's white-label
  domain (an `active` `InstitutionDomain`) has no site there, so pointing such a domain at
  the server does not serve it. It needs a site block first; that is an owner decision and
  is not covered here.
- Keep the current host names if you can. Other names also need:
  - the `VITE_API_BASE_URL`, `VITE_APP_BASE_URL` and `VITE_SITE_URL` variables;
  - the `connect-src` of both CSP headers in `apps/admissions/Caddyfile`, which name the
    API origin literally;
  - `ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS`, plus `SHARED_PORTAL_HOSTS`,
    `AUTH_COOKIE_DOMAIN`, `FRONTEND_URL` and `HEALTH_CHECK_URL`, whose production defaults
    name the current domain.

## 3. GitHub settings (the owner)

Secrets (Settings → Secrets and variables → Actions). The values come from the owner:

| Secret | What it holds |
|---|---|
| `EC2_HOST` | the new server's address (the name keeps its `EC2_` prefix whatever the provider: the workflow reads it) |
| `EC2_USER` | the SSH user |
| `EC2_SSH_KEY` | that user's private key, the whole PEM |
| `GHCR_PAT` | a token with `read:packages`, which the server uses to pull the images |

`NEON_API_KEY` belongs to another workflow, not to Deploy.

Variables, which are public and baked into the SPA at build time: `VITE_API_BASE_URL` (the
API origin), `VITE_APP_BASE_URL` and `VITE_SITE_URL` (the app origin),
`VITE_GLITCHTIP_DSN` (the production build refuses to run without one),
`VITE_LENCO_PUBLIC_KEY` and `VITE_LENCO_WIDGET_URL`. `DISK_THRESHOLD` is optional. The
workflow also passes `VITE_SIGN_IN_URL`, for which no variable exists, so the build gets
an empty value, as it always has.

The `production` environment has no protection rules now. Add required reviewers to it
if deploys should wait for an approval.

## 4. The environment file

Copy `deploy/.env.prod.example` to `~/mihas/.env`, fill in real values and run
`chmod 600 ~/mihas/.env`. Never commit it, and never print a value from it. The table
lists every name the stack reads:

| Group | Names |
|---|---|
| The server refuses to start without these (`REQUIRED_ENV_VARS`, plus three that `prod.py` requires) | `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `JWT_SIGNING_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `LENCO_API_SECRET_KEY`, `LENCO_PUBLIC_KEY`, `AUDIT_LOG_ENCRYPTION_KEY` (`DATABASE_URL` and `REDIS_URL` come from the compose file, next row) |
| Set by the compose file for `web`, `celery` and `beat` | `DJANGO_SETTINGS_MODULE` (`config.settings.prod`), `DATABASE_URL` (from `POSTGRES_*`), `DB_SSL_REQUIRE`, `REDIS_URL`, `CELERY_BROKER_URL`, `APP_VERSION`. The compose file's value wins over a line in `.env`, so the template's `DJANGO_SETTINGS_MODULE` line changes nothing. `APP_VERSION` works the other way: compose reads it from `.env` (`${APP_VERSION:-dev}`), and the deploy writes the commit's tag there on every run |
| Edge and images | `ADMIN_EMAIL` (the certificate account), `APP_HOST`, `API_HOST`, `JOBS_HOST`, `BACKEND_IMAGE`, `FRONTEND_IMAGE` (the deploy pins both to the commit's 12-character tag) |
| Database container | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` |
| Email | `ZOHO_SMTP_HOST`, `ZOHO_SMTP_PORT` (the backend always uses implicit TLS, so 465), `ZOHO_SMTP_USERNAME` (empty turns SMTP off), `ZOHO_SMTP_PASSWORD`, `ZOHO_FROM_EMAIL`, `RESEND_API_KEY` (the fallback; empty turns it off), `EMAIL_FROM`, `ERROR_ALERT_EMAIL` |
| Payments | `LENCO_API_BASE_URL`, `LENCO_API_SECRET_KEY`, `LENCO_PUBLIC_KEY`; optional: `LENCO_SANDBOX`, `LENCO_WEBHOOK_ALLOWED_IPS`, `LENCO_MTN_PREFIXES`, `LENCO_AIRTEL_PREFIXES`, `PAYMENT_PROVIDER_FEE_PERCENT`, `PAYMENT_PROVIDER_FEE_FIXED`, `PAYMENT_PROVIDER_FEE_CAP`, `PAYMENT_PROVIDER_FEE_BEARER`, `PAYMENT_RECONCILE_MIN_AGE_SECONDS`, `FEE_QUOTE_SIGNING_KEY` (defaults to `SECRET_KEY`), `FEE_QUOTE_TTL_SECONDS`, `FEE_QUOTE_SIGNATURE_VERSION`. Never set `PAYMENT_DEV_BYPASS` |
| Object storage | `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`; optional: `S3_PUBLIC_ENDPOINT_URL` (leave it unset in production), `S3_SIGNED_URL_TTL_SECONDS` (10-3600, default 900) |
| Error tracking and the AI gateway | `GLITCHTIP_DSN` (empty sends nothing), `AI_GATEWAY_API_KEY`, `AI_GATEWAY_BASE_URL`, `AI_MODEL_FAST`, `AI_MODEL_ANALYSIS`, `AI_MODEL_SMART` (jobs-ops only, whose routes are off unless `ENABLE_JOBS_OPS_ROUTES` is on) |
| Health and backups | `HEALTH_CHECK_URL` (the API's `/health/ready/` through the edge), `BACKUP_BUCKET`, `BACKUP_RETAIN_DAYS` |
| Grafana Cloud telemetry (optional, `deploy/docker-compose.grafana-cloud.yml`) | `MONITOR_HOSTNAME`, `GCLOUD_API_KEY`, `GCLOUD_PROM_URL`, `GCLOUD_PROM_USER`, `GCLOUD_LOKI_URL`, `GCLOUD_LOKI_USER` |
| Optional, with production defaults | `NUM_PROXIES` (1: Caddy is the only proxy), `TRUSTED_PROXY_CIDRS` (loopback and private ranges, which include the compose networks), `AUTH_COOKIE_DOMAIN`, `FRONTEND_URL`, `SHARED_PORTAL_HOSTS`, `CORS_ALLOWED_ORIGIN_REGEXES`, `ENABLE_JOBS_OPS_ROUTES` (off), `READ_ONLY_MODE`, `REQUEST_METRIC_SAMPLE_RATE`, `LOG_LEVEL`, `ENVIRONMENT` (the error tracker's environment label), `JTI_REDIS_URL`, `PUBLIC_TRACKING_RATE_LIMITS`, `DOCUMENT_EXTRACT_RATE_LIMITS` and `PAYMENT_HARDENING_RATE_LIMITS` (production forces both on), `WEB_CONCURRENCY` (2 in the image) |
| In the template, not read by production | `CSRF_TRUSTED_ORIGINS`: only the harness and local settings read it. The API's CSRF check is the `X-CSRF-Token` header, and the Django admin is same-origin |

`CORS_ALLOWED_ORIGINS` must list the app and API origins. The template also lists the jobs
origin, as `prod.py`'s default does (added to the template on 2026-11-29). Whether to keep
it is the owner's decision:

- **What listing it grants.** The list applies to every API path, with credentials allowed
  and `X-CSRF-Token` among the exposed headers. The auth cookies (`Domain=.<domain>`,
  `SameSite=None`) go with every request to the API, whichever site sends it. With the jobs
  origin listed, a script on the jobs-ops site can read any API response for the signed-in
  user, take a CSRF token from a response header and make state-changing calls: the same
  reach as the admissions app. The jobs site's CSP allows inline scripts
  (`script-src 'self' 'unsafe-inline'`), so a script injected there would have that reach.
  Without the origin, such a script can still send requests with the cookies, but it cannot
  read the answers or pass the CSRF check.
- **What it is for.** While jobs-ops is frozen (decision D1, `ENABLE_JOBS_OPS_ROUTES` off),
  the jobs-ops site needs only `GET /api/v1/meta/platform/` to show its "Jobs-ops is not
  enabled" page. Without the origin it shows "Could not reach the backend" instead
  (measured in the 2026-11-29 rehearsal).
- Keep the origin, or leave it out until D1 is lifted and accept the error page. Allowing
  the jobs origin on the metadata path only would need a code change.

## 5. The data

The first boot needs a restored database: on an empty one, the backend stops with
`MIGRATION_HISTORY_NOT_EXTENDED` and serves nothing, by design.

**First, keep the old server's dumps.** The old server's `backup-db.sh` put nightly
`mihas-YYYYMMDD-HHMMSS.pgcustom` objects in `<BACKUP_BUCKET>`. They hold what production
wrote until it went offline, and they may be the only copy of what it wrote after its own
copy from Neon. Every run of `backup-db.sh` deletes each top-level `mihas-YYYYMMDD-*` object
whose file-name date is more than `BACKUP_RETAIN_DAYS` (14) days old. The old server stopped
writing around 2026-10-09, so the first backup on the new server (section 6, step 4) would
delete every one of them.

Set up the `r2` profile first: `bash ~/mihas/deploy/configure-r2-profile.sh`. It uses the
storage key (`S3_ACCESS_KEY`, `S3_SECRET_KEY`), so that key needs access to the backup
bucket. Then, before anything runs `backup-db.sh` on the new server, do one of these:

- **Copy them under a prefix** in the same bucket. The prune reads only top-level keys, so
  nothing under `kept/` is ever deleted:

  ```bash
  cd ~/mihas
  # the top-level dumps, one "size name" line each; a failed listing leaves the list empty
  if top="$(aws s3 ls --profile r2 s3://<BACKUP_BUCKET>/)"; then
    dumps="$(printf '%s\n' "$top" | awk '$4 ~ /^mihas-.*\.pgcustom$/ {print $3, $4}' | sort)"
  else
    dumps=""; echo "listing s3://<BACKUP_BUCKET>/ failed: check the bucket name and the r2 profile" >&2
  fi
  echo "top-level dumps found: $(printf '%s' "$dumps" | grep -c .)"
  # copy each one to kept/ (safe to run again)
  printf '%s\n' "$dumps" | while read -r size key; do
    [ -n "$key" ] && aws s3 cp --profile r2 "s3://<BACKUP_BUCKET>/${key}" "s3://<BACKUP_BUCKET>/kept/${key}"
  done
  # "copy confirmed" only when dumps were found and each one is in kept/ under its name, with its size
  missing="$(comm -23 <(printf '%s\n' "$dumps") \
    <(aws s3 ls --profile r2 s3://<BACKUP_BUCKET>/kept/ | awk '$4 != "" {print $3, $4}' | sort))"
  if [ -z "$dumps" ]; then echo "copy NOT confirmed: no top-level dump found" >&2
  elif [ -z "$missing" ]; then echo "copy confirmed"
  else printf 'not in kept/ (size, name):\n%s\n' "$missing"; fi
  ```

  The block confirms nothing when the listing fails (a mistyped bucket name, a profile
  error) or finds no dump. If the old server really left none, there is nothing to keep.
  Copy the dumps one by one, as above: a recursive copy with `--include` filters also
  matches the copies already under `kept/` (aws-cli matches the filters against the
  destination path too), so a second run nests them under `kept/kept/`.

- **Or give the new server its own bucket:** set `BACKUP_BUCKET` in the new `.env` to a
  bucket the old server never used (`configure-r2-profile.sh` creates it when the key is
  allowed to create buckets), and read the old dumps from the old bucket by its name.
  Nothing on the new server prunes the old bucket.

Restore from one of two sources:

1. **A backup of the old server** (preferred, if one exists), from its kept copy (with a
   bucket of its own, the new server reads the dump from the old bucket instead):

   ```bash
   cd ~/mihas
   aws s3 ls --profile r2 s3://<BACKUP_BUCKET>/kept/
   aws s3 cp --profile r2 s3://<BACKUP_BUCKET>/kept/<file> ./restore.pgcustom
   docker compose -f docker-compose.prod.yml --env-file .env up -d postgres
   # wait for the real server: on a new volume the image first runs a socket-only init server
   docker compose -f docker-compose.prod.yml exec -T postgres \
     sh -c 'until pg_isready -q -h localhost -U "$POSTGRES_USER" -d "$POSTGRES_DB"; do sleep 1; done'
   if docker compose -f docker-compose.prod.yml exec -T postgres \
        sh -c 'pg_restore --no-owner --no-privileges --clean --if-exists --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        < restore.pgcustom; then
     shred -u restore.pgcustom && echo "restore ok"
   else
     echo "restore FAILED: restore.pgcustom is kept; read the errors above" >&2
   fi
   ```

   `pg_restore` exits non-zero on any error. With `--single-transaction` it stops at the
   first one and rolls everything back, so a failed restore leaves the database as it was:
   empty, on a new volume. Do not go on to the first boot: fix the cause and run the restore
   again. The copy under `kept/` stays either way.

2. **The Neon copy**, `deploy/RUNBOOK.md` section 3. Its 3c and 3d commands were corrected
   on 2026-11-29: `POSTGRES_USER` and `POSTGRES_DB` live in the container, not in the
   operator's shell, so they are expanded inside the container. Neon is the authoring
   database, not a copy of production: when its schema was captured on 2026-11-21, its
   `migration_history` held 44 script names and none from June 2026 on, and whatever
   production wrote after its own copy from Neon is not in it.

Then run the read-only checks of Spec A task 6.1, before the first boot. Read-only means
SELECT only:

```bash
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
-- documents without a storage key (the size of the legacy read path)
SELECT count(*) FROM application_documents WHERE storage_key IS NULL;
-- persisted presigned URLs
SELECT count(*) FROM application_documents WHERE file_url LIKE '%X-Amz-%';
SELECT count(*) FROM applications WHERE result_slip_url LIKE '%X-Amz-%' OR extra_kyc_url LIKE '%X-Amz-%';
-- legacy-provider URLs: absolute http(s) URLs that are not presigned
SELECT count(*) FROM application_documents WHERE file_url ~* '^https?://' AND file_url NOT LIKE '%X-Amz-%';
-- NULL snapshots with a current document (the repair script fills them; 0 afterwards)
SELECT
  (SELECT count(*) FROM applications a WHERE a.result_slip_url IS NULL AND EXISTS (
     SELECT 1 FROM application_documents d WHERE d.application_id = a.id AND d.document_type = 'result_slip'
       AND d.is_current IS TRUE AND COALESCE(d.verification_status, '') <> 'deleted')) AS result_slip,
  (SELECT count(*) FROM applications a WHERE a.extra_kyc_url IS NULL AND EXISTS (
     SELECT 1 FROM application_documents d WHERE d.application_id = a.id
       AND d.document_type IN ('extra_kyc', 'nrc', 'passport')
       AND d.is_current IS TRUE AND COALESCE(d.verification_status, '') <> 'deleted')) AS identity;
-- user triggers on applications: stop and ask the owner if any trigger other than
-- update_applications_updated_at and set_application_defaults_trigger is listed
SELECT tgname, tgenabled FROM pg_trigger WHERE tgrelid = 'applications'::regclass AND NOT tgisinternal;
-- submitted rows without a tracking code (no script repairs them; a non-zero count needs a decision)
SELECT count(*) FROM applications WHERE status = 'submitted' AND (public_tracking_code IS NULL OR public_tracking_code = '');
-- non-draft rows without all four canonical ids: the canonical-assignment backfill resolves or quarantines them
SELECT count(*) FROM applications
WHERE status <> 'draft' AND num_nonnulls(institution_id, program_id, program_offering_id, intake_id) < 4;
-- partially assigned drafts with payment activity: Continue stops them at the personal step
SELECT count(*) FROM applications a
WHERE a.status = 'draft' AND num_nonnulls(a.institution_id, a.program_id, a.program_offering_id, a.intake_id) BETWEEN 1 AND 3
  AND EXISTS (SELECT 1 FROM payments p WHERE p.application_id = a.id);
SQL
```

`payments` may not exist on a very old copy; the last query then fails and the rest still
run. The rehearsal measured two effects of the first boot on legacy-shaped rows:

- The canonical-assignment backfill (`2026_07_16_02_canonical_assignment_backfill.sql`)
  fills in the canonical ids of a row it can resolve, and quarantines a non-draft row it
  cannot. Both writes fire the `applications` triggers, so the row's `updated_at` moves (an
  issued slip's fingerprint is retired) and a submitted row without a tracking code gets
  one. The query above gives the number of non-draft rows this can touch.
- The Spec A repair script fills NULL snapshots and leaves `updated_at` and the tracking
  code alone.

**Count what Celery beat will act on.** The first deploy starts beat within seconds, and
beat applies every deadline that passed while production was offline: it expires,
completes and rejects rows, and messages the students (section 6, "Celery beat on the
restored data"). Count those rows now, read-only, and again just before the deploy if days
pass. The owner decides what happens to them before step 6 of section 6.

```bash
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
-- queued email: the sweep sends every row in these states, whatever its age
SELECT status, count(*) FROM email_queue WHERE status IN ('pending', 'processing', 'retrying') GROUP BY status;
-- pending payments older than 24 hours: expired without asking the payment provider
SELECT count(*) FROM payments WHERE status = 'pending' AND created_at < now() - interval '24 hours';
-- interviews still scheduled whose time has passed: marked completed
SELECT count(*) FROM application_interviews WHERE status = 'scheduled' AND scheduled_at < now();
-- conditions the student owes, past their deadline: expired; their applications may be rejected
SELECT count(*) AS conditions, count(DISTINCT application_id) AS applications FROM application_conditions
WHERE status IN ('pending', 'changes_required') AND deadline < (now() AT TIME ZONE 'UTC')::date;
-- drafts idle for 30 days or more, by whether they hold all four canonical ids
SELECT num_nonnulls(institution_id, program_id, program_offering_id, intake_id) = 4 AS all_four_ids, count(*)
FROM applications WHERE status = 'draft' AND updated_at < now() - interval '30 days' GROUP BY 1;
-- approved or conditionally approved past the enrollment confirmation deadline: enrollment_expired
SELECT count(*) FROM applications WHERE status IN ('approved', 'conditionally_approved')
  AND enrollment_confirmation_deadline < (now() AT TIME ZONE 'UTC');
-- the waitlist cascade runs only when this setting is "waitlist_cascade"
SELECT value FROM settings WHERE key = 'multi_intake_policy';
SELECT count(*) FROM applications a JOIN intakes i ON i.name = a.intake
WHERE a.status = 'waitlisted' AND i.is_active AND i.end_date < (now() AT TIME ZONE 'UTC')::date;
-- deferred payments: a reminder each
SELECT count(*) FROM applications WHERE payment_status = 'deferred' AND updated_at < now() - interval '3 days';
SQL
```

The draft count is an upper bound. The draft sweep skips a draft without all four
canonical ids, and a draft that a first-boot script writes gets a new `updated_at`, which
puts its expiry 30 days away. The canonical-assignment backfill writes every draft it
completes. So at most the `all_four_ids = t` drafts expire. The waitlist count is an upper
bound too: an application moves only when an active intake starts after its own ended.

## 6. The first deploy

1. Copy `deploy/docker-compose.prod.yml` and `deploy/disk_gate.sh` to `~/mihas` (the workflow
   copies them on every deploy; the first restore needs them earlier), and
   `deploy/backup-db.sh`, `deploy/configure-r2-profile.sh`, `deploy/setup-backup-cron.sh`
   and `deploy/setup-image-prune-cron.sh` as `deploy/RUNBOOK.md` section 6 says.
2. Write `~/mihas/.env` (section 4).
3. Keep the old server's dumps, restore the data and run the read-only checks (section 5).
4. **Take a backup before anything boots on the restored data,** and only once section 5's
   copy is confirmed (or `BACKUP_BUCKET` names a new bucket): this run prunes every
   top-level dump older than `BACKUP_RETAIN_DAYS`. Run `~/mihas/backup-db.sh` (the `r2`
   profile was set up in section 5). It prints `backup ok: <file>`, and a
   `pruned old backup: <file>` line for each old dump it deleted. Confirm the new object
   with `aws s3 ls --profile r2 s3://<BACKUP_BUCKET>/`. This copy is the one to return to.
   The prune deletes it after `BACKUP_RETAIN_DAYS` like any other, so keep a copy as well:
   `aws s3 cp --profile r2 s3://<BACKUP_BUCKET>/<file> s3://<BACKUP_BUCKET>/kept/<file>`.
5. Choose the moment: the deploy in step 6 is the first boot on the restored data, so run
   it before traffic, after the restore and before DNS points at the server, or in a
   maintenance window. The boot applies every script in `backend/scripts/` whose name the
   restored `migration_history` does not hold, among them:
   - the Spec A repair script, `2026_11_02_01_repair_document_snapshot_presence.sql`;
   - `2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql`, a reviewed exception to
     additive-only (`backend/scripts/BASELINE.md` section 5): it rewrites each table it
     alters under an ACCESS EXCLUSIVE lock, in one transaction with a lock timeout;
   - `2026_11_22_02_fk_covering_indexes.sql`, plain `CREATE INDEX IF NOT EXISTS`, which
     blocks writes to each table while its index builds.

   Running before traffic does not hold back Celery beat. Before step 6, the owner decides
   what beat does with the deadlines that passed while production was offline (section 5
   counted them), and the decision is recorded: accept, move the deadlines first, or keep
   beat and outbound email off until decided. "Celery beat on the restored data", after
   this list, says what each task does and when, and how to carry out each choice.
6. Re-enable Deploy and start it (the owner, or with the owner's go-ahead):

   ```bash
   gh workflow enable deploy.yml
   gh workflow run deploy.yml --ref main
   ```

   Enabling it re-arms the automatic trigger: from then on every successful CI run on
   `main` deploys. The `build-and-push` job builds both images and pushes the commit's tag
   and `latest`. The `deploy` job copies the compose file and the disk gate, logs in to
   GHCR, checks the disk, pins the two image tags in `.env`, pulls, and runs
   `docker compose up -d --wait --wait-timeout 240` with a rollback trap.
7. If that run fails:
   - Turn automatic deploys off again with `gh workflow disable deploy.yml`, and investigate
     before anything else (Spec A task 6.2). The job log holds `docker compose ps` and the
     last lines of the service logs, printed by the rollback trap.
   - On a first deploy the rollback trap has nothing to roll back to. It writes the
     template's placeholder image names (`…/OWNER/REPO-backend:latest` and the frontend
     one) back into `.env`, and its own `up` then fails on them
     (`invalid reference format`, because of the upper case) before it changes any
     container. So the failed run's containers are still there, and every `docker compose`
     command that creates a container fails until `.env` names real images again. The trap
     never touches the database (no `down`, no `-v`).
   - If the boot needed longer than the 240-second wait (more data than the rehearsal),
     `web` is still running its boot: a failing health check does not stop it, and `caddy`
     stays created but not started. Follow it with
     `docker compose -f docker-compose.prod.yml logs -f web` until it prints
     `Applied <n> migration(s) successfully.`, the drift check passes and Uvicorn starts.
     Do not start a second `apply_sql_migrations` beside it: the command takes no lock, so
     two runners would apply the same scripts at once. When the boot is done, complete the
     deploy in one of two ways. Run the workflow again (enable it, then
     `gh workflow run deploy.yml --ref main`), which pins its commit's tag again. Or set
     `BACKEND_IMAGE` and `FRONTEND_IMAGE` in `.env` to the failed run's tag (`docker ps`
     shows the backend image of `mihas-web-1`; the frontend image has the same tag) and run
     `docker compose -f docker-compose.prod.yml --env-file .env up -d --wait --wait-timeout 240`.
     The migrations are applied by then, so `web` has nothing left to apply, and `caddy`
     starts once `web` is healthy.
   - If the boot failed with an error instead, `web` exits, restarts
     (`restart: unless-stopped`) and runs the sweep again on every start. Most scripts run
     in one transaction each, so a failed or interrupted one leaves nothing behind. A script
     that contains `CREATE INDEX CONCURRENTLY` runs statement by statement in autocommit
     instead; three of the rehearsal's 38 first-boot scripts do:
     `2026_06_25_01_multi_tenant_fk_index_backfill.sql`,
     `2026_06_25_02_jobs_ops_scaffold_tables.sql` and
     `perf_idx_applications_status_submitted_at.sql`. An interrupted one keeps what it built
     and can leave an invalid index. Its statements are all `IF NOT EXISTS`, so a retry
     converges, possibly over two runs: a run that finds an invalid index drops it and
     fails, and the next run builds it.
8. Run the post-deploy checks (section 7), point DNS at the server if it does not yet
   (`deploy/RUNBOOK.md` section 5), and install the backup and image-prune crons
   (`deploy/RUNBOOK.md` section 6).

### Celery beat on the restored data

`celery` and `beat` wait only for Postgres and Redis to be healthy, so the deploy's `up`
starts them a few seconds in, while `web` is still applying the scripts. They need neither
DNS nor traffic. Beat's schedule (`CELERY_BEAT_SCHEDULE` in
`backend/config/settings/base.py`) starts afresh in every new container: an interval task
first runs one interval after beat starts, and a daily task at its next time of day (UTC).
On data that is weeks old, these tasks act on the backlog that section 5 counted:

| First run | Task | What it does to the restored rows |
|---|---|---|
| 2 minutes after beat starts, then every 2 | `process_pending_emails_task` | sends the queued email (`pending`, `processing` and `retrying` rows), up to 100 a run, whatever its age. A `processing` row may have been sent by the old server after its last dump, and is then sent twice |
| 10 minutes, then every 10 | `poll_pending_payments_task` | marks payments `pending` for more than 24 hours `expired`, 50 a run, without asking the payment provider (it verifies only payments 5 minutes to 24 hours old), and tells each student. No webhook can settle an expired payment afterwards; only a super-admin correction can (`POST /api/v1/payments/{id}/correct/`) |
| 2 hours, then every 2 | `interview_auto_complete_task` | marks every `scheduled` interview whose time has passed `completed`, 500 a run, including interviews that never took place |
| 05:00 daily | `condition_expiry_task` | expires conditions the student owes (`pending`, `changes_required`) whose deadline has passed, 50 a run, and notifies and emails the student. An application whose conditions are then all settled, one of them expired, is `rejected` and the student is told |
| 06:00 daily | `draft_expiry_reminder_task` | expires drafts idle for 30 days, 50 a run, and emails each student that the draft expired "after 30 days of inactivity" |
| 09:00 daily | `enrollment_confirmation_expiry_task` | moves approved and conditionally approved applications past `enrollment_confirmation_deadline` to `enrollment_expired`, 50 a run, releases the seat, tells the student and promotes the next waitlisted application |
| 10:00 daily | `waitlist_cascade_task` | only when the `multi_intake_policy` setting is `waitlist_cascade`: creates a draft in the next intake for each waitlisted application whose intake has ended, and emails the student |
| 11:00 daily | `deferred_payment_reminder_task` | reminds up to 50 students with a deferred payment |

`expired`, `rejected` and `enrollment_expired` have no outbound transition
(`ALLOWED_TRANSITIONS` in `backend/apps/applications/services.py`). The step-4 backup can
bring the rows back (section 8), but not the messages. The other tasks do their usual work:
reminders for deadlines still ahead, the staff SLA reminders at 07:00 and 08:00 (the second
also emails `ERROR_ALERT_EMAIL`), the clean-ups, the intake manager and the broker-outage
sweeps. The uptime check emails `ERROR_ALERT_EMAIL` once while `HEALTH_CHECK_URL` does not
reach the new server, which is the case until DNS points at it, and once more when it does.

Whatever the choice, list the pending payments before the first boot and check each one
with the payment provider. A super admin then corrects any that the provider completed:

```bash
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT id, lenco_reference, created_at FROM payments WHERE status = 'pending' ORDER BY created_at;
SQL
```

The owner's three choices, one of which is recorded before step 6:

- **Accept.** Beat applies the platform's rules to every row counted, in the batches above,
  and the students get the messages.
- **Move the deadlines first.** A reviewed script gives the counted rows new deadlines. Prove
  it on a scratch Postgres restored from the same dump, then apply it after the step-4
  backup and before step 6, while beat is not running yet.
- **Keep beat and outbound email off until decided.** The workflow starts every service,
  beat included, so:
  - Before step 6, leave `ZOHO_SMTP_USERNAME` and `RESEND_API_KEY` empty in `.env`
    (section 4). Nothing is sent, and nothing is held: each message is tried three times
    and then marked `failed`, and no task sends it again. Email is then off for every
    user, so keep traffic away until it is back on.
  - Start step 6 so that its `deploy` job runs between 11:15 and 02:00 UTC, when no daily
    task is due.
  - As soon as the run has ended, whether it succeeded or failed, stop beat on the server
    and disable Deploy again:

    ```bash
    docker compose -f docker-compose.prod.yml stop beat    # on the server, in ~/mihas
    gh workflow disable deploy.yml
    ```

    The `stop` also works after a failed first deploy, when the rollback trap has written
    the placeholder image names into `.env` (step 7). The payment poll first runs 10
    minutes after beat starts, so stop beat before then. Until it is stopped, beat runs
    only the email sweep (with email off, the rows it takes end as `failed`) and the
    5-minute broker-outage sweeps. A stopped beat stays stopped when the server or Docker
    restarts (`restart: unless-stopped`), but every `up` starts it again: the next deploy's,
    the one that completes a failed first deploy (step 7) and the one after a rollback
    (section 8). Stop it again after each, until the owner has decided.
  - Once the owner has decided, put the email settings back in `.env` and run
    `docker compose -f docker-compose.prod.yml --env-file .env up -d`, which recreates the
    services whose settings changed and starts beat. Then re-enable Deploy.

## 7. Post-deploy checks (Spec A task 6)

Task 6.1 (before the deploy) is section 5 (the kept dumps, the restore, the read-only
checks and the beat counts), the backup of section 6, step 4, and the decision of step 5.
After the deploy, from `~/mihas`:

```bash
docker compose -f docker-compose.prod.yml ps                       # web and the data stores healthy
docker compose -f docker-compose.prod.yml logs web | grep -E 'applying:|already applied|No schema drift'
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT migration_name, applied_at FROM migration_history
WHERE migration_name = '2026_11_02_01_repair_document_snapshot_presence.sql';
SQL
curl -fsS https://<API_HOST>/health/live/                          # {"success": true, "data": {"status": "ok"}}
curl -fsS https://<API_HOST>/health/ready/                         # db and redis "ok"
docker compose -f docker-compose.prod.yml exec web python manage.py storage_roundtrip_check --expect-private   # prints OK
docker compose -f docker-compose.prod.yml logs celery beat | grep -E 'ready\.|beat: Starting'
curl -sS -o /dev/null -D - -X OPTIONS https://<API_HOST>/api/v1/applications/ \
  -H 'Origin: https://<APP_HOST>' -H 'Access-Control-Request-Method: POST' | grep -i '^access-control-allow'
```

- Task 6.2: the repair script's `migration_history` row exists, and the NULL-snapshot query
  of section 5 returns 0 and 0. A restart of `web` logs
  `All <n> migrations already applied. Nothing to do.`
- The CORS preflight returns `access-control-allow-origin: https://<APP_HOST>` and
  `access-control-allow-credentials: true`. From an origin that is not listed it returns
  no `access-control-allow-origin` header.
- Rate limits key on each client's own address only while `NUM_PROXIES` matches the proxies
  in front of the API: 1 with Caddy alone; with another proxy in front, 2, and that proxy's
  ranges in `TRUSTED_PROXY_CIDRS`.
- Task 6.3, the journey once against production. The journey-gate specs ran against a
  production-shaped edge in the rehearsal with these variables: `PLAYWRIGHT_BASE_URL` and
  `JOURNEY_GATE_ORIGIN` (the app origin), `JOURNEY_GATE_API_ORIGIN` (the API origin as Node
  reaches it), `HARNESS_HOST_RESOLVER_MAP` (host names mapped to loopback ports),
  `HARNESS_EXTRA_STACK_HOSTS` (the names that map lists), `HARNESS_STORAGE_ORIGIN` and
  `HARNESS_TENANT_ADMIN_PASSWORD`. `HARNESS_REDIS_CONTAINER` clears the rate-limit counters
  between specs, which production must not do. A production run still needs a variant of
  the spec, which does not exist yet:
  - `HARNESS_HOST_RESOLVER_MAP` takes loopback targets only, so the server has to be
    reached through a tunnel (`ssh -L <port>:localhost:443 <SERVER_USER>@<SERVER_HOST>`);
  - the production storage host is outside the stack: the browser's resolver rule refuses
    it and the outside-host gate fails on it;
  - production signs links for 900 seconds, while the spec's steps assume 20. Task 6.3
    replaces those steps with a 16-minute wait before reopening.
- Task 6.4: the manual device checks. Task 6.5: close the spec.

## 8. Rollback

- A bad image: `deploy/RUNBOOK.md` section 7.
- Bad data: go back to the backup taken in step 4 of section 6. Everything written after
  it is lost. Restore it into an emptied database, never over the one the deploy has
  migrated. The first boot adds foreign keys that the backup does not hold, on tables it
  creates and on tables that already existed. `pg_restore --clean` drops only what its
  archive holds, so it cannot drop a table that such a key points at. Over the migrated
  database it fails part-way: it reloads some tables and leaves others as the boot and
  beat left them (measured, section 9). Stop `web`, `celery` and `beat`, then empty the
  database and restore it, from the step-4 copy under `kept/`:

  ```bash
  cd ~/mihas
  docker compose -f docker-compose.prod.yml stop web celery beat
  # the database is emptied only after the step-4 dump has downloaded
  if aws s3 cp --profile r2 s3://<BACKUP_BUCKET>/kept/<file> ./restore.pgcustom &&
     docker compose -f docker-compose.prod.yml exec -T postgres \
       sh -c 'dropdb --if-exists --force -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'; then
    if docker compose -f docker-compose.prod.yml exec -T postgres \
         sh -c 'pg_restore --no-owner --no-privileges --clean --if-exists --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
         < restore.pgcustom; then
      shred -u restore.pgcustom && echo "restore ok"
    else
      echo "restore FAILED: restore.pgcustom is kept; read the errors above" >&2
    fi
  else
    echo "stopped before the restore: the download or emptying the database failed" >&2
  fi
  ```

  A failed restore changes nothing (`--single-transaction`), so the database stays empty
  until a run of the block succeeds. Before `web`, `celery` and `beat` start again, deal
  with the cause. `web`'s next start applies every script that the backup's
  `migration_history` lacks, as the first boot did, and beat acts on the restored deadlines
  again (section 6, "Celery beat on the restored data"). Start them with
  `docker compose -f docker-compose.prod.yml --env-file .env up -d --wait --wait-timeout 240`.
- Stop automatic deploys at any time with `gh workflow disable deploy.yml`.

## 9. Rehearsal record (2026-11-29)

Rehearsed on a development machine in the finish-2026-11-21 run (workstream W5). The
evidence (commands, outputs, logs) is kept with that run, outside the repository.

**What ran:**

- Both images were built from a clean export of the commit, with the workflow's
  Dockerfiles, build contexts and build-argument names, and tagged locally, never pushed.
  The four public URL arguments had the repository variables' values, `VITE_APP_VERSION`
  was the commit's 12-character tag and `VITE_SIGN_IN_URL` was empty, as in the workflow.
  `VITE_GLITCHTIP_DSN` and `VITE_LENCO_PUBLIC_KEY` were synthetic.
- `deploy/docker-compose.prod.yml` ran unchanged under a local override.
- A synthetic stand-in for the Neon dump was built from `backend/scripts/00_full_schema.sql`
  plus synthetic legacy rows.
- `deploy/backup-db.sh` and `deploy/configure-r2-profile.sh` ran unchanged, with a
  temporary home directory for the `aws` profile.

**What it proved:**

1. The server refuses to start, naming the variable, without any of the 13 required names,
   and starts with all of them.
2. An empty database is refused. A Neon-shaped restore, made with section 3 of
   `deploy/RUNBOOK.md`, was migrated by the first boot inside the deploy's 240-second wait:
   38 scripts, the repair script among them. The second boot did nothing.
3. `seed_school_admins` is additive: a grant added after the first run survived the second
   run, and an unchanged membership wrote no audit event. `seed_tenant_document_profiles`
   is idempotent.
4. `/health/live/` and `/health/ready/` answered 200 through the edge, with the certificate
   verified.
5. The Celery worker and beat started; the uptime task ran through the broker and reached
   the API through the edge.
6. Two client addresses behind Caddy had separate rate-limit buckets, and a forged
   `X-Forwarded-For` header did not open a new one.
7. CORS allowed the configured origins with credentials and refused any other origin. The
   CSRF header check refused a missing or forged token and accepted the real one.
8. The four Spec A journey-gate specs passed at 390x844 and 1440x900 in the pinned browser
   image: the 1 Mbit/s uplink, the staff decision and the acceptance letter included.
9. A backup of the stack went to the bucket, the old dump was pruned, and the dump was
   restored into a scratch Postgres 17 with every table's row count equal.

**How it differs from a real server:**

- Caddy used its internal issuer with a throwaway local CA instead of Let's Encrypt, and it
  was published on loopback high ports instead of 80 and 443.
- The browser reached the production host names through a host-resolver map.
- MinIO stood in for R2 (with a private bucket), Mailpit for SMTP (over implicit TLS) and
  the harness Lenco adapter for the payment API and its widget.
- The backend's error-tracker DSN was empty. The frontend build refuses to run without a
  DSN, so it got a synthetic one on a reserved `.invalid` host.
- The images were built with Docker's legacy builder (the machine has no buildx), from the
  machine's copies of the base images.
- The rehearsal `.env` pointed the backend at the stand-ins (`S3_ENDPOINT_URL`,
  `ZOHO_SMTP_HOST` and `ZOHO_SMTP_PORT`, `LENCO_API_BASE_URL`) and set two optional names
  that the template leaves unset: `S3_PUBLIC_ENDPOINT_URL`, a loopback listener, because
  the browser and the containers reached MinIO under different names, and
  `S3_SIGNED_URL_TTL_SECONDS=20`, the journey gate's link lifetime, instead of the default
  900.
- Every container of the stack except Caddy ran on internal networks with no route off the
  machine.
- No real data was used.

**Fixed because of it:**

- The template's `CORS_ALLOWED_ORIGINS` now lists the jobs origin.
- `deploy/RUNBOOK.md` sections 3c and 3d expand the database variables inside the container.
- The journey gate can run against a production-shaped edge, and its one console allowance
  accepts the HTTP/2 form of the line.

**Checked after the review (2026-11-29), on the same machine:**

- The first deploy's failure path, on a scratch compose project shaped like the production
  file (local images, no network). After a boot overran the wait, the trap's `up` failed on
  the template's placeholder names with `invalid reference format`. The running `web`
  container was left as it was, and `caddy` stayed created but not started.
  `docker compose run` failed the same way. Once the boot finished and the real tag was
  pinned again, `up -d --wait` started `caddy` and left `web` as it was.
- Section 5 and section 6, step 4, as written, on the rehearsal's Postgres and MinIO, with
  three dumps named like the old server's nightly ones (2026-09-25 to 2026-10-09):
  - the copy to `kept/` printed `copy confirmed`, and a second run nested nothing;
  - the restore from the kept copy onto a new volume waited for the real server and
    exited 0, and a truncated dump failed and was kept;
  - `backup-db.sh`, unchanged, then pruned the three top-level dumps and left `kept/`
    whole.

  The first version of the copy, a recursive copy with `--include` filters, nested a second
  run under `kept/kept/`, so section 5 copies the dumps one by one.

**Checked after the second review (2026-11-29), on the same machine:**

- Section 5's copy block printed `copy confirmed` for three dumps and nested nothing on a
  second run. It printed `copy NOT confirmed` for a mistyped bucket name, a wrong secret
  key and an empty bucket, and named the dump whose kept copy had been deleted.
- The restore with `--single-transaction`: a Neon-shaped dump restored onto a new volume,
  and a truncated dump failed and left every table's row count as it was.
- Celery beat on a Neon-shaped restore with synthetic rows for every group that section 5
  counts. The counts matched the rows. After the first boot (38 scripts), each task in the
  table of section 6 was run once by hand:
  - the email sweep queued the four `pending`, `processing` and `retrying` rows;
  - the payment poll expired the 30-day-old pending payment and asked the payment stand-in
    nothing;
  - the past interview was marked completed;
  - both overdue conditions expired, and one application was rejected; the other still had
    a condition under review;
  - two drafts expired. The draft that the backfill completed had a new `updated_at` and
    was left, and the draft without canonical ids was skipped;
  - one enrollment expired, one waitlisted application was carried to the next intake, and
    one deferred-payment reminder was sent;
  - nine notifications and nine emails were queued in all. With `ZOHO_SMTP_USERNAME` and
    `RESEND_API_KEY` empty, a queued email ended `failed` after three attempts.
- Section 6's beat commands, on a scratch compose project: `stop beat` stopped only beat,
  also with the placeholder image names in `.env`. A later `up` started it again. After an
  email setting was put back, `up -d` recreated `web` and `beat` and started beat.
- Section 8. Restoring the step-4 backup over the migrated database, as round 2's runbook
  said, failed with 40 errors. Eight tables could not be dropped: `applications`,
  `payments`, `programs`, `canonical_programs`, `institutions`, `intakes`, `profiles` and
  `program_fees`. The result mixed both states. `migration_history` and the conditions were
  back to the backup, while `applications` and `payments` kept what the boot and the tasks
  had written, and the two tables the boot created were still there. The new block restored
  into the emptied database with every table's row count equal to the backup's source, and
  `web`'s next start applied the 38 scripts again. A `--single-transaction` restore over a
  migrated database stopped at its first error and changed nothing.

**Left for the owner:** the tenant white-label domains the Caddyfile does not serve
(section 2), and the CSP that names the API origin literally (section 2). Also:

- What Celery beat does with the deadlines that passed while production was offline
  (section 6, "Celery beat on the restored data").
- Whether `CORS_ALLOWED_ORIGINS` keeps the jobs origin while jobs-ops is frozen (section 4).
- The backfill that moves `updated_at` on the legacy rows it quarantines (section 5).
- The rollback that has nothing to return to on a first deploy (section 6).
- The Django operational admin (`/beanola-admin-panel/`): it needs Django's own tables,
  which a Neon copy does not have, so it cannot sign anyone in.

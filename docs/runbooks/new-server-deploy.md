# New-server deploy

This runbook takes a new server from nothing to serving the platform: server, DNS,
GitHub settings, the environment file, the data, the first boot after the outage and the
checks after it.

**Status on 2026-11-30.** Production has been offline since about 2026-10-09, and the old
single-host stack is not coming back (decision D14). The Deploy workflow
(`.github/workflows/deploy.yml`) is disabled (`disabled_manually`) until a new server
exists, and the GitHub `production` environment has no protection rules. Nothing deploys
until step 6 of section 6 re-enables it.

**The first boot after the outage** follows an order decided on 2026-11-30 under the
owner's full approval: students must not lose deadlines that passed while the platform was
offline, and nothing may expire a payment that may have succeeded. In short: restore,
read-only counts, boot web and the worker only (no beat container, outbound email held),
`outage_recovery` dry run, share its counts with the schools, `--apply`, lift the email
hold, start beat. Section 6 has the commands.

Every procedure here was rehearsed on a development machine with the production compose
file and Caddyfile and images built exactly as the workflow builds them. Section 9 says what
the rehearsal proved and where it differs from a real server.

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
  when it exists. Compose profiles (Compose v2) keep beat off at the first boot.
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
- `apps/admissions/Caddyfile` takes every host name from the environment file (Caddy's
  `{$VAR}`): its three site addresses from `APP_HOST`, `API_HOST` and `JOBS_HOST`, and the
  API origin that both Content-Security-Policy headers allow in `connect-src` from
  `https://{$API_HOST}`. So a host-name change needs no Caddyfile change.
- Tenant white-label domains are out of scope. The Caddyfile serves exactly those three
  sites, so a tenant's domain (an `active` `InstitutionDomain`) pointed at the server is not
  served. Serving one needs a site block and its own certificate, which this runbook does
  not cover.
- Keep the current host names if you can. Other names need, together:
  - `APP_HOST`, `API_HOST` and `JOBS_HOST` in `.env`;
  - `ALLOWED_HOSTS` and `CORS_ALLOWED_ORIGINS`, plus `SHARED_PORTAL_HOSTS`,
    `AUTH_COOKIE_DOMAIN`, `FRONTEND_URL` and `HEALTH_CHECK_URL`, whose production defaults
    name the current domain;
  - the `VITE_API_BASE_URL`, `VITE_APP_BASE_URL` and `VITE_SITE_URL` repository variables,
    which are baked into the SPA, so the next deploy builds them in.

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
an empty value, as it always has. It does not pass `VITE_JOBS_OPS_ENABLED`, so the jobs-ops
site is built with jobs-ops off (section 4).

The `production` environment has no protection rules now. Add required reviewers to it
if deploys should wait for an approval.

## 4. The environment file

Copy `deploy/.env.prod.example` to `~/mihas/.env`, fill in real values and run
`chmod 600 ~/mihas/.env`. Never commit it, and never print a value from it. The table
lists every name the stack reads:

| Group | Names |
|---|---|
| The server refuses to start without these (`REQUIRED_ENV_VARS`, plus three that `prod.py` requires) | `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`, `JWT_SIGNING_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `LENCO_API_SECRET_KEY`, `LENCO_PUBLIC_KEY`, `AUDIT_LOG_ENCRYPTION_KEY` (`DATABASE_URL` and `REDIS_URL` come from the compose file, next row). `AUDIT_LOG_ENCRYPTION_KEY` must be a Fernet key, which no other string of the same length is: generate it with `python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())'`. The server starts with any non-empty value, but with one that is not a Fernet key it logs `Invalid AUDIT_LOG_ENCRYPTION_KEY configuration` on every audited request and stores no encrypted network context (rehearsal, section 9) |
| Set by the compose file for `web`, `celery` and `beat` | `DJANGO_SETTINGS_MODULE` (`config.settings.prod`), `DATABASE_URL` (from `POSTGRES_*`), `DB_SSL_REQUIRE`, `REDIS_URL`, `CELERY_BROKER_URL`, `APP_VERSION`. The compose file's value wins over a line in `.env`, so the template's `DJANGO_SETTINGS_MODULE` line changes nothing. `APP_VERSION` works the other way: compose reads it from `.env` (`${APP_VERSION:-dev}`), and the deploy writes the commit's tag there on every run |
| Edge and images | `ADMIN_EMAIL` (the certificate account), `APP_HOST`, `API_HOST`, `JOBS_HOST` (the Caddyfile's three sites and the CSP's API origin, section 2), `BACKEND_IMAGE`, `FRONTEND_IMAGE` (the deploy pins both to the commit's 12-character tag) |
| Database container | `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` |
| Email | `ZOHO_SMTP_HOST`, `ZOHO_SMTP_PORT` (the backend always uses implicit TLS, so 465), `ZOHO_SMTP_USERNAME` (empty turns SMTP off), `ZOHO_SMTP_PASSWORD`, `ZOHO_FROM_EMAIL`, `RESEND_API_KEY` (the fallback; empty turns it off), `EMAIL_FROM`, `ERROR_ALERT_EMAIL` |
| The first boot after an outage (section 6) | `OUTBOUND_EMAIL_HOLD`: `true` for the first boot, empty from step 10 of section 6 on. While it is on, the platform sends no email and leaves every queued message as it is (`pending` stays `pending`, a retry keeps its count); off by default, and production does not force it. `COMPOSE_PROFILES`: absent for the first boot, so compose creates no beat container; `COMPOSE_PROFILES=beat` from step 11 on, for good, so every deploy recreates beat with the new image |
| Payments | `LENCO_API_BASE_URL`, `LENCO_API_SECRET_KEY`, `LENCO_PUBLIC_KEY`; optional: `LENCO_SANDBOX`, `LENCO_WEBHOOK_ALLOWED_IPS`, `LENCO_MTN_PREFIXES`, `LENCO_AIRTEL_PREFIXES`, `PAYMENT_PROVIDER_FEE_PERCENT`, `PAYMENT_PROVIDER_FEE_FIXED`, `PAYMENT_PROVIDER_FEE_CAP`, `PAYMENT_PROVIDER_FEE_BEARER`, `PAYMENT_RECONCILE_MIN_AGE_SECONDS`, `FEE_QUOTE_SIGNING_KEY` (defaults to `SECRET_KEY`), `FEE_QUOTE_TTL_SECONDS`, `FEE_QUOTE_SIGNATURE_VERSION`. Never set `PAYMENT_DEV_BYPASS` |
| Object storage | `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`; optional: `S3_PUBLIC_ENDPOINT_URL` (leave it unset in production), `S3_SIGNED_URL_TTL_SECONDS` (10-3600, default 900) |
| Error tracking and the AI gateway | `GLITCHTIP_DSN` (empty sends nothing), `AI_GATEWAY_API_KEY`, `AI_GATEWAY_BASE_URL`, `AI_MODEL_FAST`, `AI_MODEL_ANALYSIS`, `AI_MODEL_SMART` (jobs-ops only, whose routes are off unless `ENABLE_JOBS_OPS_ROUTES` is on) |
| Health and backups | `HEALTH_CHECK_URL` (the API's `/health/ready/` through the edge), `BACKUP_BUCKET`, `BACKUP_RETAIN_DAYS` |
| Grafana Cloud telemetry (optional, `deploy/docker-compose.grafana-cloud.yml`) | `MONITOR_HOSTNAME`, `GCLOUD_API_KEY`, `GCLOUD_PROM_URL`, `GCLOUD_PROM_USER`, `GCLOUD_LOKI_URL`, `GCLOUD_LOKI_USER` |
| Optional, with production defaults | `NUM_PROXIES` (1: Caddy is the only proxy), `TRUSTED_PROXY_CIDRS` (loopback and private ranges, which include the compose networks), `AUTH_COOKIE_DOMAIN`, `FRONTEND_URL`, `SHARED_PORTAL_HOSTS`, `CORS_ALLOWED_ORIGIN_REGEXES`, `ENABLE_JOBS_OPS_ROUTES` (off), `READ_ONLY_MODE`, `REQUEST_METRIC_SAMPLE_RATE`, `LOG_LEVEL`, `ENVIRONMENT` (the error tracker's environment label), `JTI_REDIS_URL`, `PUBLIC_TRACKING_RATE_LIMITS`, `DOCUMENT_EXTRACT_RATE_LIMITS` and `PAYMENT_HARDENING_RATE_LIMITS` (production forces both on), `WEB_CONCURRENCY` (2 in the image) |
| In the template, not read by production | `CSRF_TRUSTED_ORIGINS`: only the harness and local settings read it. The API's CSRF check is the `X-CSRF-Token` header, and the Django admin is same-origin |

`CORS_ALLOWED_ORIGINS` lists the app and API origins, and nothing else. The jobs-ops origin
stays out while decision D1 freezes jobs-ops (decided 2026-11-30 under the owner's full
approval, least privilege), and `prod.py`'s default leaves it out too:

- A listed origin can make credentialed calls to every API path and read the answers,
  CSRF token included: the same reach as the admissions app. The auth cookies
  (`Domain=.<domain>`, `SameSite=None`) go with every request to the API, whichever site
  sends it, and the jobs site's CSP allows inline scripts.
- The jobs-ops site needs no API call while it is frozen. Its build has jobs-ops off unless
  `VITE_JOBS_OPS_ENABLED=true` is passed at build time, which the deploy workflow does not
  do, so it shows "Jobs-ops is not enabled" without calling the API and never shows "Could
  not reach the backend". Listing the origin again is part of lifting D1, together with that
  build setting and `ENABLE_JOBS_OPS_ROUTES`.

## 5. The data

The first boot needs a restored database: on an empty one, the backend stops with
`MIGRATION_HISTORY_NOT_EXTENDED` and serves nothing, by design.

**First, keep the old server's dumps.** The old server's `backup-db.sh` put nightly
`mihas-YYYYMMDD-HHMMSS.pgcustom` objects at the top level of `<BACKUP_BUCKET>`. They hold
what production wrote until it went offline, and they may be the only copy of what it wrote
after its own copy from Neon. The new server's `backup-db.sh` writes its dumps under the
bucket's `dumps/` prefix and prunes only its own dumps there
(`dumps/mihas-YYYYMMDD-HHMMSS.pgcustom` older than `BACKUP_RETAIN_DAYS`): it never deletes a
top-level dump, a `kept/` copy or anything else in the bucket. Copy the old dumps aside
anyway, before anything runs `backup-db.sh` on the new server, so they survive a mistaken
prune by hand or an old copy of the script.

Set up the `r2` profile first: `bash ~/mihas/deploy/configure-r2-profile.sh`. It uses the
storage key (`S3_ACCESS_KEY`, `S3_SECRET_KEY`), so that key needs access to the backup
bucket. Then do one of these:

- **Copy them under a prefix** in the same bucket:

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

Restore from one of two sources. This is step 1 of the first-boot order.

1. **A backup of the old server** (preferred, if one exists), from its kept copy (with a
   bucket of its own, the new server reads the dump from the old bucket instead). Run the
   three blocks one at a time: the restore, the counts, and the clean-up, which deletes the
   local copy only after a restore that printed `restore ok`:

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
     echo "restore ok" && date -u +%FT%TZ > restore.ok
   else
     rm -f restore.ok; echo "restore FAILED: restore.pgcustom is kept; read the errors above" >&2
   fi
   ```

   ```bash
   # the tables and the application count, for the record (compare with what you expect)
   docker compose -f docker-compose.prod.yml exec -T postgres \
     sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt" -c "SELECT count(*) FROM applications;"'
   ```

   ```bash
   # only after "restore ok": the bucket keeps kept/<file>, so the local copy can go
   if [ -f restore.ok ]; then shred -u restore.pgcustom && rm -f restore.ok && echo "local copy shredded"
   else echo "local copy KEPT: no successful restore recorded" >&2; fi
   ```

   `pg_restore` exits non-zero on any error. With `--single-transaction` it stops at the
   first one and rolls everything back, so a failed restore leaves the database as it was:
   empty, on a new volume. Do not go on to the first boot: fix the cause and run the restore
   again. The copy under `kept/` stays either way.

2. **The Neon copy**, `deploy/RUNBOOK.md` section 3. Its 3c, 3d and 3e are three blocks: the
   restore, the counts, and the clean-up, which shreds the dump only when the restored
   application count equals the source's. Neon is the authoring database, not a copy of
   production: when its schema was captured on 2026-11-21, its `migration_history` held 44
   script names and none from June 2026 on, and whatever production wrote after its own
   copy from Neon is not in it. On this path only, the first boot also runs
   `2026_06_08_01_multi_tenant_beanola_admissions.sql`, which the old server had already
   applied. Its label-matching `UPDATE applications` fires both `applications` triggers, so
   every row it links gets `updated_at` set to the boot time (an issued slip's fingerprint
   is retired, and the student prepares the slip again) and a submitted row without a
   tracking code gets one (rehearsal, section 9). This is an open item: the script is not
   changed, because editing a script recorded on the old server changes its recorded
   checksum and many tests read it. Count the rows it will write before the first boot:

   ```bash
   docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
   -- rows the June linking script will UPDATE at the first boot (Neon path only), and the
   -- submitted ones among them without a tracking code
   SELECT count(DISTINCT a.id) AS linked,
          count(DISTINCT a.id) FILTER (WHERE a.status = 'submitted'
            AND (a.public_tracking_code IS NULL OR a.public_tracking_code = '')) AS gets_a_tracking_code
   FROM applications a, institutions i, programs p, intakes it
   WHERE (lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution))
     AND lower(p.name) = lower(a.program)
     AND (p.institution_id = i.id OR p.institution_id IS NULL)
     AND lower(it.name) = lower(a.intake);
   SQL
   ```

Then run the read-only checks of Spec A task 6.1, before the first boot. This is step 2 of
the first-boot order. Read-only means SELECT only:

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
-- partially assigned drafts with payment activity: Continue completes their ids when the
-- programme, intake and school are unchanged; one naming another choice stays locked by its payment
SELECT count(*) FROM applications a
WHERE a.status = 'draft' AND num_nonnulls(a.institution_id, a.program_id, a.program_offering_id, a.intake_id) BETWEEN 1 AND 3
  AND EXISTS (SELECT 1 FROM payments p WHERE p.application_id = a.id);
SQL
```

`payments` may not exist on a very old copy; the last query then fails and the rest still
run. Two first-boot scripts write legacy-shaped rows, and neither moves `updated_at` or
adds a tracking code: the canonical-assignment backfill
(`2026_07_16_02_canonical_assignment_backfill.sql`) fills in the canonical ids of a row it
can resolve and quarantines a non-draft row it cannot, and the Spec A repair script fills
NULL snapshots. Both turn the two `applications` triggers off for their writes, and only
their writes (decided 2026-11-30 for the backfill; Spec A task 3.15 for the repair). On the
Neon path, `2026_06_08_01` does move them, as above.

**Count what fell due during the outage**, read-only, for the record. Nothing acts on these
rows yet: the first boot creates no beat container (section 6), and `outage_recovery` repairs
what fell due inside the outage before beat starts. Its dry run (section 6, step 7) gives the
counts the schools get; these are the picture before the boot:

```bash
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
-- queued email (the old server's): outage_recovery marks the stale ones not sent
SELECT status, count(*) FROM email_queue WHERE status IN ('pending', 'processing', 'retrying') GROUP BY status;
-- pending payments older than 24 hours: the expiry sweep asks the provider about each one first
SELECT count(*) FROM payments WHERE status = 'pending' AND created_at < now() - interval '24 hours';
-- interviews still scheduled whose time has passed
SELECT count(*) FROM application_interviews WHERE status = 'scheduled' AND scheduled_at < now();
-- conditions the student owes, past their deadline
SELECT count(*) AS conditions, count(DISTINCT application_id) AS applications FROM application_conditions
WHERE status IN ('pending', 'changes_required') AND deadline < (now() AT TIME ZONE 'UTC')::date;
-- drafts idle for 30 days or more, by whether they hold all four canonical ids
SELECT num_nonnulls(institution_id, program_id, program_offering_id, intake_id) = 4 AS all_four_ids, count(*)
FROM applications WHERE status = 'draft' AND updated_at < now() - interval '30 days' GROUP BY 1;
-- approved or conditionally approved past the enrollment confirmation deadline
SELECT count(*) FROM applications WHERE status IN ('approved', 'conditionally_approved')
  AND enrollment_confirmation_deadline < (now() AT TIME ZONE 'UTC');
-- the waitlist cascade runs only when this setting is "waitlist_cascade"
SELECT value FROM settings WHERE key = 'multi_intake_policy';
SELECT count(*) FROM applications a JOIN intakes i ON i.name = a.intake
WHERE a.status = 'waitlisted' AND i.is_active AND i.end_date < (now() AT TIME ZONE 'UTC')::date;
-- deferred payments: a reminder each once beat runs
SELECT count(*) FROM applications WHERE payment_status = 'deferred' AND updated_at < now() - interval '3 days';
SQL
```

## 6. The first deploy: the first boot after the outage

Steps 3 and 6 to 11 below carry the decided first-boot order (restore, read-only counts,
boot web and the worker only, dry run, share the counts, apply, lift the email hold, start
beat). Run them in this order and do not skip one.

1. Copy `deploy/docker-compose.prod.yml` and `deploy/disk_gate.sh` to `~/mihas` (the workflow
   copies them on every deploy; the first restore needs them earlier), and
   `deploy/backup-db.sh`, `deploy/configure-r2-profile.sh`, `deploy/setup-backup-cron.sh`
   and `deploy/setup-image-prune-cron.sh` as `deploy/RUNBOOK.md` section 6 says.
2. Write `~/mihas/.env` (section 4) with `OUTBOUND_EMAIL_HOLD=true` and **no**
   `COMPOSE_PROFILES` line. Check both:

   ```bash
   cd ~/mihas
   grep -c '^OUTBOUND_EMAIL_HOLD=true$' .env        # 1
   grep -c '^COMPOSE_PROFILES=' .env                # 0
   ```

3. Keep the old server's dumps, restore the data (order step 1) and run the read-only checks
   and counts (order step 2): section 5.
4. **Take a backup before anything boots on the restored data,** and only once section 5's
   copy is confirmed (or `BACKUP_BUCKET` names a new bucket). Run `~/mihas/backup-db.sh` (the
   `r2` profile was set up in section 5). It prints `backup ok: dumps/<file>`. It prunes only
   its own older dumps under `dumps/`, so on a new server it prints no `pruned` line. Confirm
   the new object with `aws s3 ls --profile r2 s3://<BACKUP_BUCKET>/dumps/`. This copy is
   the one to return to (section 8). The prune deletes it after `BACKUP_RETAIN_DAYS` like
   any other of its own dumps, so keep a copy as well:
   `aws s3 cp --profile r2 s3://<BACKUP_BUCKET>/dumps/<file> s3://<BACKUP_BUCKET>/kept/<file>`.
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
6. **Boot web and the worker only** (order step 3): re-enable Deploy and start it (the owner,
   or with the owner's go-ahead):

   ```bash
   gh workflow enable deploy.yml
   gh workflow run deploy.yml --ref main
   ```

   The `build-and-push` job builds both images and pushes the commit's tag and `latest`.
   The `deploy` job copies the compose file and the disk gate, logs in to GHCR, checks the
   disk, pins the two image tags in `.env`, pulls, and runs
   `docker compose up -d --wait --wait-timeout 240` with a rollback trap. That `up` creates
   caddy, web, celery, postgres and redis. It creates **no beat container**: beat carries the
   compose profile `beat` (`deploy/docker-compose.prod.yml`), and `.env` does not turn it on.
   Check it, and check the hold, on the server:

   ```bash
   cd ~/mihas
   docker compose -f docker-compose.prod.yml ps -a --format '{{.Service}} {{.State}}'                 # no beat line
   # with the profile named, compose also lists a beat container the profile hides: still no beat line
   docker compose -f docker-compose.prod.yml --profile beat ps -a --format '{{.Service}} {{.State}}'
   docker compose -f docker-compose.prod.yml exec -T web python manage.py shell -c \
     "from django.conf import settings; print('OUTBOUND_EMAIL_HOLD', settings.OUTBOUND_EMAIL_HOLD)"   # True
   ```

   Enabling Deploy re-arms the automatic trigger: from then on every successful CI run on
   `main` deploys. A deploy during steps 7 to 10 is harmless: it recreates the services whose
   image or settings changed, creates no beat and keeps the hold. If that run fails, see
   "When the first deploy fails" below.
7. **Dry run** (order step 4), inside `web`:

   ```bash
   docker compose -f docker-compose.prod.yml exec -T web python manage.py outage_recovery
   ```

   It writes nothing. It prints the window, the count of each category it repairs or
   reports, and the exact `--apply` command for that window:
   - **outage start**: by default the newest activity before the latest gap of 72 hours or
     more in the activity columns (audit, sign-in, session, email, notification, status
     history, payment and application timestamps), with the column it came from and when
     activity resumed. The new server's own activity, an operator's sign-in or a student's
     registration, is after that gap, so it never moves the start. Check that the start is
     when the old server stopped (around 2026-10-09 on the old server's data; the Neon
     copy's newest activity on that path) and that "activity resumed at" is the new server's
     first activity. If it is not, pass `--outage-start` yourself and run the dry run again;
   - **first boot**: the end of the window, which is the moment `--apply` runs (beat does not
     run before it, so a deadline that falls due between the boot and `--apply` is repaired
     like one that fell due during the outage);
   - **condition and enrolment-confirmation deadlines** that fell due inside the window: moved
     to the first boot plus the grace days (14);
   - **drafts** last active inside the window: their 30-day expiry counts from the first boot;
   - **interviews** whose time passed inside the window: left `scheduled` and never
     auto-completed; staff reschedule them (the status vocabulary has no "needs rescheduling"
     value);
   - **queued emails** the old server queued, older than the stale-email days (7) at the
     first boot: marked not sent with the reason "outage", never sent. Mail queued after the
     outage start is the new server's, held by the hold, and goes out after steps 10 and 11;
   - **pending payments**: only counted. The expiry sweep asks the provider about each one
     before it expires anything (below).

   Choices the command makes, so the counts read right: a condition whose evidence is
   already submitted is not moved (it waits on staff, not the student); a deadline on the
   first boot's own day is not moved (it has not passed yet).
8. **Share the counts with the schools** (order step 5), and agree the grace days if 14 does
   not suit them; a different value goes into the command as `--grace-days`.
9. **Apply** (order step 6): run the command the dry run printed, inside `web`, for example

   ```bash
   docker compose -f docker-compose.prod.yml exec -T web \
     python manage.py outage_recovery --apply --outage-start <the start it printed> --grace-days 14 --stale-email-days 7
   ```

   `--apply` refuses to run without `--outage-start`, so the window it repairs is the one
   whose counts the schools saw. It prints what it changed, records the window in the
   `settings` row `outage_recovery`, and audits every change (ids and dates only). It never
   moves `applications.updated_at` and adds no tracking code: its one `applications` write,
   the enrolment deadline, runs with both triggers off. A second `--apply`, with or without
   the flags, prints "already applied" and changes nothing. Draft expiry and interview
   auto-completion read the recorded window from then on.
10. **Lift the email hold** (order step 7): empty `OUTBOUND_EMAIL_HOLD` in `.env`, then
    recreate `web` and `celery`, which read it only when they start:

    ```bash
    cd ~/mihas
    sed -i 's/^OUTBOUND_EMAIL_HOLD=.*/OUTBOUND_EMAIL_HOLD=/' .env
    docker compose -f docker-compose.prod.yml --env-file .env up -d --wait --wait-timeout 240 web celery
    docker compose -f docker-compose.prod.yml exec -T web python manage.py shell -c \
      "from django.conf import settings; print('OUTBOUND_EMAIL_HOLD', settings.OUTBOUND_EMAIL_HOLD)"   # False
    ```

    Compose recreates both containers because their environment changed (`Recreate` in its
    output). New mail goes out at once. Mail the hold kept queued goes out with the email
    sweep, which beat runs every 2 minutes from step 11 on.
11. **Start beat** (order step 8): add `COMPOSE_PROFILES=beat` to `.env`, and keep it there,
    so that every later deploy recreates beat with the new image:

    ```bash
    cd ~/mihas
    grep -q '^COMPOSE_PROFILES=' .env || echo 'COMPOSE_PROFILES=beat' >> .env
    docker compose -f docker-compose.prod.yml --env-file .env up -d --wait beat
    sleep 15   # beat logs its start a few seconds after the container runs
    docker compose -f docker-compose.prod.yml logs beat | grep -E 'beat: Starting|Sending due task'   # Starting only
    ```

    Beat keeps its schedule in memory (`CELERY_BEAT_SCHEDULER = "celery.beat:Scheduler"`), so
    every start of beat begins fresh, also a `docker compose stop beat` followed by `start`.
    **The trade-off**, after the first start and after any restart: an interval task first
    runs one interval after beat starts, and a daily task at its next time of day (UTC). A
    daily run missed while beat was down is not caught up. That is safe, because each
    lifecycle task processes every overdue row on its next run, and `outage_recovery` has
    moved what fell due during the outage. On its first tick beat sends nothing.
12. Run the post-deploy checks (section 7), point DNS at the server if it does not yet
    (`deploy/RUNBOOK.md` section 5), and install the backup and image-prune crons
    (`deploy/RUNBOOK.md` section 6).

### What beat does once it runs

| First run after beat starts | Task | What it does with the restored rows, after `outage_recovery` |
|---|---|---|
| 2 minutes, then every 2 | `process_pending_emails_task` | sends the queued email that is still `pending`, `processing` or `retrying`, up to 100 a run: the new server's mail held during the hold, and old-server mail younger than the stale-email days. Old mail `outage_recovery` marked not sent stays `failed` |
| 10 minutes, then every 10 | `poll_pending_payments_task` | asks the provider about each payment pending for more than 24 hours, at most 5 a run, rotating through them, before it expires anything: successful becomes `successful`, failed becomes `failed`, an unreachable provider or a collection still pending leaves it `pending` (asked again after an hour), and only Lenco's own "no collection under this reference" answer (HTTP 404 with its documented JSON body) or a payment with no provider reference expires it. A 404 without that body counts as unreachable and logs a warning, which section 7 checks for |
| 2 hours, then every 2 | `interview_auto_complete_task` | marks `completed` a `scheduled` interview whose time has passed, except those scheduled inside the recorded outage window |
| 05:00 daily | `condition_expiry_task` | expires conditions the student owes whose deadline has passed: those `outage_recovery` moved are due again only after the grace days |
| 06:00 daily | `draft_expiry_reminder_task` | expires drafts idle for 30 days, counting the idle time of a draft last active inside the outage from the first boot |
| 09:00 daily | `enrollment_confirmation_expiry_task` | moves approved and conditionally approved applications past `enrollment_confirmation_deadline` to `enrollment_expired`; the moved deadlines are first boot plus the grace days |
| 10:00 daily | `waitlist_cascade_task` | only when the `multi_intake_policy` setting is `waitlist_cascade`: carries waitlisted applications whose intake has ended to the next intake |
| 11:00 daily | `deferred_payment_reminder_task` | reminds up to 50 students with a deferred payment |

A deadline that passed before the outage start was already due when the old server was
running, and is processed the way the old server would have. `expired`, `rejected` and
`enrollment_expired` have no outbound transition (`ALLOWED_TRANSITIONS` in
`backend/apps/applications/services.py`). The other tasks do their usual work: reminders,
the staff SLA reminders at 07:00 and 08:00 (the second also emails `ERROR_ALERT_EMAIL`), the
clean-ups, the intake manager and the broker-outage sweeps. The uptime check emails
`ERROR_ALERT_EMAIL` once while `HEALTH_CHECK_URL` does not reach the new server, which is the
case until DNS points at it, and once more when it does.

### Keeping beat off later, and two traps

To keep beat off again (an incident, a later outage), remove it and take the profile out of
`.env`, in that order:

```bash
cd ~/mihas
docker compose -f docker-compose.prod.yml --env-file .env rm -sf beat
sed -i '/^COMPOSE_PROFILES=/d' .env
```

- An `up` with the profile taken out of `.env` leaves a running beat as it is: compose does
  not stop a service whose profile is no longer active. Remove beat with `rm -sf beat`.
- A `down` without the profile active leaves the beat container in place. Run
  `docker compose -f docker-compose.prod.yml --profile beat down` to take it down with the rest.

`docker compose stop beat` followed by `start beat` is safe: the restarted beat begins with a
fresh schedule and sends nothing on its first tick (section 9).

### When the first deploy fails

- Turn automatic deploys off again with `gh workflow disable deploy.yml`, and investigate
  before anything else (Spec A task 6.2). The job log holds `docker compose ps` and the
  last lines of the service logs, printed by the rollback trap.
- On a first deploy the rollback trap has nothing to roll back to. It writes the
  template's placeholder image names (`…/OWNER/REPO-backend:latest` and the frontend
  one) back into `.env`, and its own `up` then fails on them
  (`invalid reference format`, because of the upper case) before it changes any
  container. So the failed run's containers are still there, and every `docker compose`
  command that creates a container fails until `.env` names real images again. The trap
  never touches the database (no `down`, no `-v`), and it creates no beat (the profile is
  still off).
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
  starts once `web` is healthy. Then go on with step 7.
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

## 7. Post-deploy checks (Spec A task 6)

Task 6.1 (before the deploy) is section 5 (the kept dumps, the restore, the read-only
checks and the counts), the backup of section 6, step 4, and the moment of step 5. After
the deploy, from `~/mihas`:

```bash
docker compose -f docker-compose.prod.yml ps                       # web and the data stores healthy; beat from step 11 on
docker compose -f docker-compose.prod.yml logs web | grep -E 'applying:|already applied|No schema drift'
docker compose -f docker-compose.prod.yml exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT migration_name, applied_at FROM migration_history
WHERE migration_name = '2026_11_02_01_repair_document_snapshot_presence.sql';
SELECT value FROM settings WHERE key = 'outage_recovery';          -- the recorded window, after step 9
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
  `access-control-allow-credentials: true`. From an origin that is not listed, the jobs-ops
  origin included, it returns no `access-control-allow-origin` header.
- `https://<JOBS_HOST>/` shows "Jobs-ops is not enabled" and makes no API request.
- Rate limits key on each client's own address only while `NUM_PROXIES` matches the proxies
  in front of the API: 1 with Caddy alone; with another proxy in front, 2, and that proxy's
  ranges in `TRUSTED_PROXY_CIDRS`.
- **The provider's 404, after beat's first payment poll** (10 minutes after step 11 of
  section 6, and again after a later poll if pending payments remain). The expiry sweep
  expires a stale payment on a 404 only when the 404 carries Lenco's documented JSON body,
  and counts any other 404 as the provider being unreachable. Such a 404 leaves a warning:

  ```bash
  docker compose -f docker-compose.prod.yml logs celery web | grep -F "without Lenco's own error body"   # no line
  ```

  A line means the provider answered 404 for a pending payment's reference without that
  body. Investigate before anything else: check `LENCO_API_BASE_URL` (its API version
  segment included) and ask Lenco what its status endpoint returns for a reference it does
  not hold. Until that is resolved no stale payment expires: each one is asked about again
  every hour, and a student whose payment stays pending is offered no new payment. Before
  2026-11-30 such a payment expired after 24 hours. The warning reaches no error tracker,
  which receives errors only, so this check is the only place it shows.
- **Task 6.3, the journey once against production**, with the production variant of the
  journey spec: `apps/admissions/tests/harness-e2e/journey-gate/student-journey-production.spec.ts`
  and its own config, `apps/admissions/playwright.journey-production.config.ts`. It runs the
  journey gate's steps against the production edge with production's settings: it checks
  the link lifetime the server signs for (`JOURNEY_LINK_LIFETIME_SECONDS`, default 900) and
  waits it out before it reopens a document (about 16 minutes), it reads documents from the
  storage host outside the stack, and it resets no rate-limit counter.

  The link lifetime may be at most 1320 seconds (22 minutes), so the run needs a server
  whose `S3_SIGNED_URL_TTL_SECONDS` is no longer; production's default of 900 is. The
  access token the student receives at registration lasts 30 minutes, nothing renews it
  before the run's step 11, and the run's whole time budget (7 minutes, plus the link
  lifetime, plus a minute) must end inside it. Past it, the notification bell's next poll
  answers 401 and the run fails on that, so the variant refuses a longer lifetime. For the
  same reason, keep the machine that runs it awake for the whole run, for example under
  `systemd-inhibit --what=sleep:idle --mode=block` on a Linux host (on GNOME also
  `gnome-session-inhibit --inhibit=suspend --inhibit=idle`): a suspend during the wait
  outlives the token the same way (rehearsal, section 9).

  First agree with the owner on a dedicated test institution with a programme and an
  intake, a staff account that may approve there, and how the records the run creates are
  cleaned up (Spec A task 6.3). Then, from a checkout of the commit, in the pinned browser
  image the harness uses:

  ```bash
  cd apps/admissions
  export JOURNEY_GATE_ORIGIN=https://<APP_HOST> JOURNEY_GATE_API_ORIGIN=https://<API_HOST>
  export HARNESS_STORAGE_ORIGIN=https://<the storage host the API signs for>   # the R2 endpoint
  # the names the browser may reach, through the system resolver, and that the gates accept
  export HARNESS_HOST_RESOLVER_PASS=<APP_HOST>,<API_HOST>,<storage host>,pay.lenco.co
  export HARNESS_EXTRA_STACK_HOSTS="$HARNESS_HOST_RESOLVER_PASS"
  export JOURNEY_SCHOOL_NAME='<the test institution>' JOURNEY_INTAKE_OPTION='<its intake, as listed>'
  export JOURNEY_PROGRAMME_OPTION='<its programme, as listed>' JOURNEY_APPLICATION_PREFIX=<its number prefix>
  export JOURNEY_STAFF_EMAIL=<the staff account> JOURNEY_STAFF_PASSWORD=<its password, from a mode-600 file>
  ./node_modules/.bin/playwright test -c playwright.journey-production.config.ts
  ```

  The run creates a student account (`gate.journey.<n>@<JOURNEY_EMAIL_DOMAIN>`, default
  `example.com`), its application (submitted with the payment deferred, then approved by
  the staff account), two uploaded documents and the slip and the acceptance letter in
  storage, and the notifications, emails and audit rows those steps write. The console line
  `[journey-production]` names the school and the address domain. The fixtures' gates all
  apply: any console error, failed request, 429 or 5xx, unsigned storage URL or unlisted
  host fails the run. TLS is verified; only a rehearsal behind a throwaway certificate
  authority sets `JOURNEY_IGNORE_HTTPS_ERRORS=1`. Without the pass list, the browser can
  reach a server only through a loopback map (`HARNESS_HOST_RESOLVER_MAP`) and an SSH
  tunnel, and storage outside the stack not at all.
- Task 6.4: the manual device checks. Task 6.5: close the spec.

## 8. Rollback

- A bad image: `deploy/RUNBOOK.md` section 7.
- Bad data: go back to the backup taken in step 4 of section 6. Everything written after
  it is lost, the recorded `outage_recovery` window included. Restore it into an emptied
  database, never over the one the deploy has migrated. The first boot adds foreign keys
  that the backup does not hold, on tables it creates and on tables that already existed.
  `pg_restore --clean` drops only what its archive holds, so it cannot drop a table that
  such a key points at. Over the migrated database it fails part-way: it reloads some
  tables and leaves others as the boot and beat left them (measured, section 9). Stop
  `web`, `celery` and `beat`, then empty the database and restore it, from the step-4 copy
  under `kept/`:

  ```bash
  cd ~/mihas
  docker compose -f docker-compose.prod.yml --profile beat stop web celery beat
  # the database is emptied only after the step-4 dump has downloaded
  if aws s3 cp --profile r2 s3://<BACKUP_BUCKET>/kept/<file> ./restore.pgcustom &&
     docker compose -f docker-compose.prod.yml exec -T postgres \
       sh -c 'dropdb --if-exists --force -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'; then
    if docker compose -f docker-compose.prod.yml exec -T postgres \
         sh -c 'pg_restore --no-owner --no-privileges --clean --if-exists --single-transaction -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
         < restore.pgcustom; then
      echo "restore ok" && date -u +%FT%TZ > restore.ok
    else
      rm -f restore.ok; echo "restore FAILED: restore.pgcustom is kept; read the errors above" >&2
    fi
  else
    echo "stopped before the restore: the download or emptying the database failed" >&2
  fi
  ```

  A failed restore changes nothing (`--single-transaction`), so the database stays empty
  until a run of the block succeeds. Shred the local copy only after `restore ok`, as in
  section 5. Before `web`, `celery` and `beat` start again, deal with the cause. The
  restored data predates the recovery, so run the first boot's order again from section 6,
  step 6: remove beat and the profile (`rm -sf beat`, then delete the `COMPOSE_PROFILES`
  line), set `OUTBOUND_EMAIL_HOLD=true`, then start web and the worker with
  `docker compose -f docker-compose.prod.yml --env-file .env up -d --wait --wait-timeout 240`.
  `web`'s start applies every script that the backup's `migration_history` lacks, as the
  first boot did. Then the dry run, the counts, `--apply`, the hold and beat (steps 7 to 11).
- Stop automatic deploys at any time with `gh workflow disable deploy.yml`.

## 9. Rehearsal record (2026-11-30)

Rehearsed on a development machine in the fixall-2026-11-30 run (workstream F1), on commit
`75016a82b168`, in the first-boot order of section 6. The evidence (commands, outputs, logs)
is kept with that run, outside the repository. This record replaces the one of the first
rehearsal (2026-11-29, workstream W5 of the finish run), which described the code before
the decisions of 2026-11-30. The checks of that rehearsal that still apply to this version
are kept at the end of this section.

**What ran:**

- Both images were built from a clean export of the commit, with the workflow's
  Dockerfiles, build contexts and build-argument names, and tagged locally, never pushed.
  The four public URL arguments had the repository variables' values, `VITE_APP_VERSION`
  was the commit's 12-character tag, `VITE_SIGN_IN_URL` was empty and
  `VITE_JOBS_OPS_ENABLED` was not passed, as in the workflow. `VITE_GLITCHTIP_DSN` and
  `VITE_LENCO_PUBLIC_KEY` were synthetic.
- `deploy/docker-compose.prod.yml` ran unchanged under a local override, started the way
  the workflow starts it (`up -d --wait --wait-timeout 240`, no service named).
- A synthetic stand-in for the Neon dump was built from `backend/scripts/00_full_schema.sql`
  plus synthetic legacy rows and an outage backlog. The "old server" stopped 52 days before
  the rehearsal, on 2026-10-09, and every category `outage_recovery` handles had rows before
  the outage, inside it and after the boot.
- `deploy/RUNBOOK.md` section 3's blocks 3b to 3e and this runbook's blocks of sections 5,
  6 and 7 were taken from the commit and run as written, with the rehearsal's compose
  override added to each compose call.
- `deploy/backup-db.sh` and `deploy/configure-r2-profile.sh` ran unchanged, with a
  temporary home directory for the `aws` profile.
- The machine was kept from sleeping for the whole run (`systemd-inhibit` and
  `gnome-session-inhibit`), and its journal shows no suspend during it.

**What it proved:**

1. The server refuses to start, naming the variable, without any of the 13 required names,
   and starts with all of them.
2. An empty database is refused (`MIGRATION_HISTORY_NOT_EXTENDED`). `deploy/RUNBOOK.md`
   section 3 kept a truncated dump after its failed restore (`dump KEPT`, no table created)
   and shredded the real dump only after a restore with matching application counts (15
   and 15). The first boot applied 38 scripts inside the deploy's wait (healthy after 14
   seconds) and changed no application row's status, `updated_at` or tracking code. The
   second boot logged `All 51 migrations already applied. Nothing to do.`
3. Order step 3: the deploy's `up` created caddy, web, celery, postgres and redis and **no
   beat container**, and `OUTBOUND_EMAIL_HOLD` was on. An email the new server queued then
   (a password reset) stayed pending, and nothing reached the mail server.
4. Order step 4, the dry run: outage start `2026-10-09T18:12:18+00:00`, the stand-in's last
   activity (a sign-in attempt), found as the newest activity before the latest gap of 72
   hours or more. Counts: 2 condition deadlines, 2 enrolment deadlines, 1 draft, 1
   interview, 3 queued emails and 3 pending payments. It wrote nothing and printed the
   `--apply` command for that start.
5. Order step 6: `--apply` without `--outage-start` was refused. The printed command moved
   the 2 condition and 2 enrolment deadlines to the first boot plus 14 days, and marked the
   3 old-server emails not sent with the reason "outage". It did not move the condition
   whose evidence was submitted, the deadline due before the outage or the deadlines due
   after the boot. Every application row kept its status, `updated_at` and tracking code,
   both `applications` triggers were on again, and the record and 8 audit events (no
   personal data) were written. A second `--apply`, and one with no flag, changed nothing.
6. Order steps 7 and 8: emptying the hold and `up -d --wait web celery` recreated both, and
   still no beat container existed. Adding `COMPOSE_PROFILES=beat` and `up -d --wait beat`
   created beat. Beat sent nothing in its first 100 seconds. Its first dispatch was the
   email sweep at about 120 seconds, which sent the held password reset; the outage mail
   stayed unsent.
7. The lifecycle tasks, each sent once through the broker in place of its daily time: the
   condition, enrolment and draft that fell due before the outage expired, and the interview
   before it was completed. The moved deadlines, the draft last active inside the outage and
   the interview inside it were left as they were.
8. The payment poll, 10 minutes after beat started, asked the provider stand-in before it
   expired anything: the payment with no provider reference expired without a call, the
   one the provider answered "no collection" (Lenco's documented 404 body) expired, the one
   the provider did not know stayed pending, and the successful one was not touched.
   Section 7's check for a 404 without Lenco's body found no line.
9. `docker compose stop beat`, 960 seconds stopped (longer than the 600-second payment
   poll and the 900-second uptime check), then `start beat` on the same container: nothing
   was sent in the first 110 seconds, and the first dispatch was the email sweep at about
   120 seconds. Before the fix, the same stop and start sent every overdue task at once
   (W5-R3-1).
10. `seed_school_admins` is additive and `seed_tenant_document_profiles` idempotent.
    `/health/live/` and `/health/ready/` answered 200 through the edge with the certificate
    verified. The worker and beat started, and the uptime task ran through the broker. Two
    client addresses behind Caddy had separate rate-limit buckets.
11. CORS allowed the app and API origins with credentials and refused the jobs-ops origin
    and any other; the CSRF header check refused a missing or forged token. The admissions
    site's CSP, whose API origin comes from `API_HOST`, let every API call of the journeys
    through (a blocked call is a console error, which fails them). The jobs-ops site showed
    "Jobs-ops is not enabled" and made no API request.
12. The four journey-gate specs passed at 390x844 and 1440x900 in the pinned browser image
    (20-second links, 1 Mbit/s uplink, the staff decision and the acceptance letter).
13. Spec A task 6.3's production variant passed once, with the stack switched to
    production's 900-second links and storage served under a name outside the stack: the
    first link was refused after it expired, and View, the slip and the letter worked
    (16.1 minutes; the wait for the first link took 907 seconds).
14. A backup went to `dumps/` in the bucket. The prune deleted only the script's own old
    dump under `dumps/` and left the old server's top-level dump and its `kept/` copy. The
    dump restored into a scratch Postgres 17 with every table's row count equal.

**How it differs from a real server:**

- Caddy used its internal issuer with a throwaway local CA instead of Let's Encrypt, and it
  was published on loopback high ports instead of 80 and 443.
- The browser reached the production host names through a host-resolver map, and the
  production variant reached storage as `storage.rehearsal.invalid` (plain HTTP on a
  loopback port) instead of an R2 host over HTTPS.
- MinIO stood in for R2 (with a private bucket), Mailpit for SMTP (over implicit TLS) and
  the harness Lenco adapter for the payment API and its widget. The adapter answers a
  reference it holds no collection for with Lenco's documented 404 body, so the rehearsal
  cannot show what Lenco's live server answers (section 7 checks for that).
- The backend's error-tracker DSN was empty. The frontend build refuses to run without a
  DSN, so it got a synthetic one on a reserved `.invalid` host.
- The images were built with Docker's legacy builder (the machine has no buildx), from the
  machine's copies of the base images.
- The rehearsal `.env` pointed the backend at the stand-ins (`S3_ENDPOINT_URL`,
  `ZOHO_SMTP_HOST` and `ZOHO_SMTP_PORT`, `LENCO_API_BASE_URL`) and set
  `S3_PUBLIC_ENDPOINT_URL` to a loopback listener, because the browser and the containers
  reached MinIO under different names. The journey gate ran with
  `S3_SIGNED_URL_TTL_SECONDS=20`, the production variant with the default 900.
- The lifecycle tasks were sent by hand once each, instead of waiting for their daily
  times. Between the journey gate and the production variant the rate-limit counters were
  cleared through Redis (a rehearsal step, never part of the spec).
- Every container of the stack except Caddy ran on internal networks with no route off the
  machine. No real data was used.

**Fixed because of it:**

- The env template asked for `AUDIT_LOG_ENCRYPTION_KEY=CHANGE_ME_32+_chars`, and such a
  string is not a Fernet key: production started, but logged `Invalid
  AUDIT_LOG_ENCRYPTION_KEY configuration` on every audited request and stored no encrypted
  network context. The template and section 4 now ask for a Fernet key and give the
  command.
- `queue_email` left `email_queue.created_at` NULL, and the email sweep picks rows by
  `created_at`, so an email held by `OUTBOUND_EMAIL_HOLD` was never sent after the hold
  lifted. `queue_email` now records the time, and `outage_recovery` treats an undated
  queued row as the old server's outage mail.
- Section 6's check for a beat container lists services with the profile named, instead of
  matching container names, and step 11 waits for beat's first log line.
- The production variant's first full run failed: the laptop running the rehearsal
  suspended for four hours during step 8's wait, the student's 30-minute access token
  lapsed, and the notification bell's next poll answered 401, which the harness gate fails
  on. Every step's own check had passed. The same 401 would come without a suspend at a
  link lifetime above about 28 minutes, so the variant now refuses one above 1320 seconds,
  and section 7 says to keep the machine awake. The run recorded above passed with sleep
  inhibited.

**Kept from the 2026-11-29 rehearsal (the commands are unchanged or changed as stated):**

- Section 5's copy block (byte-identical since): it printed `copy confirmed` for three
  dumps named like the old server's nightly ones and nested nothing on a second run. It
  printed `copy NOT confirmed` for a mistyped bucket name, a wrong secret key and an empty
  bucket, and named the dump whose kept copy had been deleted. The first version of the
  copy, a recursive copy with `--include` filters, nested a second run under `kept/kept/`.
- Section 5's restore from a kept copy: onto a new volume it waited for the real server and
  exited 0, and a truncated dump failed and was kept. Since then the local copy is shredded
  in a block of its own, only after a recorded `restore ok`. This rehearsal ran that
  pattern in `deploy/RUNBOOK.md` 3c to 3e (item 2), not in this block.
- The first deploy's failure path, on a scratch compose project shaped like the production
  file (local images, no network). After a boot overran the wait, the trap's `up` failed on
  the template's placeholder names with `invalid reference format`. The running `web`
  container was left as it was, and `caddy` stayed created but not started. Once the boot
  finished and the real tag was pinned again, `up -d --wait` started `caddy` and left `web`
  as it was.
- Section 8. Restoring the step-4 backup over the migrated database failed with 40 errors.
  Eight tables could not be dropped (`applications`, `payments`, `programs`,
  `canonical_programs`, `institutions`, `intakes`, `profiles` and `program_fees`), and the
  result mixed both states. The block of section 8 restored into the emptied database with
  every table's row count equal to the backup's source, and `web`'s next start applied the
  38 scripts again. Since then the block names the beat profile in its `stop` and records
  `restore ok` instead of shredding the local copy itself.
- On a scratch restore whose legacy labels match an institution, programme and intake (F1
  round 1, not this rehearsal's data), the first boot's `2026_06_08_01` linking script
  moved the linked submitted row's `updated_at` to the boot time and gave it a tracking
  code. On this rehearsal's data section 5's count for it was 0 and 0.

**Left for the owner:**

- On the Neon path only, the first boot runs `2026_06_08_01_multi_tenant_beanola_admissions.sql`,
  which moves `updated_at` and adds a tracking code on the rows it links (section 5). It is
  open: count the rows before the boot, and decide before booting on a Neon copy.
- The tenant white-label domains the Caddyfile does not serve (section 2).
- The rollback that has nothing to return to on a first deploy (section 6).
- The Django operational admin (`/beanola-admin-panel/`): it needs Django's own tables,
  which a Neon copy does not have, so it cannot sign anyone in.
- Spec A task 6 itself (6.1 to 6.5) runs against the new server, not against a rehearsal.

# Infrastructure And Database Topology

This is the single most important operational distinction in the repo: **the
database you edit is not the database production runs on.** Read this before any
schema change, migration, data fix, or "run it against the DB" task.

## Two Databases, Two Worlds

| Environment | Where the DB lives | How you reach it | Role |
|-------------|--------------------|------------------|------|
| **Neon (serverless Postgres)** | Neon cloud, `us-east-1` | Neon MCP tools (preferred) or the `DATABASE_URL` in `backend/.env` | The **working / authoring** database. Branch it, edit it, test schema + data here first. |
| **Production (self-hosted)** | Docker Postgres container `mihas-postgres-1` (`postgres:17-alpine`) on the AWS EC2 box (offline since about 2026-10-09; a new server replaces it) | SSH to the EC2 host, then `docker compose` exec into the `postgres` container | The **real production** database. Only receives changes after they are proven on Neon. |

The intended workflow is always **Neon first, production second**:

> Edit and validate the schema/data change on Neon (use a Neon branch for
> anything risky), prove it, then copy/apply it to the production Postgres on
> the EC2 server. Editing Neon and then copying to production is far easier and
> safer than editing production directly.

Never treat the local/Neon `DATABASE_URL` as production, and never hand-edit the
production container's database as the first step.

## Neon (authoring database)

- **Access via the Neon MCP power** (`kiroPowers` → `neon`). Prefer MCP tools
  (`run_sql`, `get_database_tables`, `describe_table_schema`, `create_branch`,
  `prepare_database_migration`) over raw `psql` for Neon work.
- Project: **`mihasApplication`** — project id `wild-bar-37055823`,
  org `org-nameless-field-86879910`, Postgres 17, region `aws-us-east-1`,
  proxy host `c-3.us-east-1.aws.neon.tech`.
- The default branch is the working copy. **For any risky schema or data change,
  create a Neon branch first** (`create_branch`), validate there, then apply to
  the Neon default branch. This mirrors how the multi-tenant migration was
  proven (see `docs/runbooks/multi-tenant-beanola-rollout.md`).
- `backend/.env` `DATABASE_URL` points at the Neon pooler endpoint
  (`ep-dawn-unit-...-pooler.c-3.us-east-1.aws.neon.tech/neondb`). This is the
  **dev/authoring** connection, not production.

### Neon MCP safety rules

- Destructive SQL (`DROP`, `DELETE`, `TRUNCATE`, `UPDATE`/`UPDATE` without a
  `WHERE`) and destructive MCP tools (`delete_project`, `delete_branch`,
  `reset_from_parent`, `complete_database_migration`) are **never run
  autonomously** — always confirm with the user and prefer testing on a
  temporary branch first.
- When operating on a temporary/dev branch, always pass that branch id
  explicitly and tell the user which branch you are using.

## Production (self-hosted EC2 stack)

- **Status (2026-11-29):** this EC2 stack has been offline since about 2026-10-09
  and is not coming back (decision D14). A new server replaces it, set up with
  `docs/runbooks/new-server-deploy.md`. The host, SSH and container details below
  describe the old box.
- **Host:** `ec2-13-244-37-190.af-south-1.compute.amazonaws.com`
  (AWS EC2 t3.small, Ubuntu, `af-south-1`).
- **SSH:** `ssh -i /home/cosmas/Downloads/mihasapplication2026.pem ubuntu@ec2-13-244-37-190.af-south-1.compute.amazonaws.com`
  (key lives in `/home/cosmas/Downloads/`, not in the repo).
- **Stack:** single-host Docker Compose in `/home/ubuntu/mihas`, defined by
  `deploy/docker-compose.prod.yml` in this repo. Containers: `mihas-caddy-1`
  (edge, the only service with published ports 80/443), `mihas-web-1` (backend),
  `mihas-beat-1` (Celery beat), `mihas-celery-1` (Celery worker),
  `mihas-redis-1`, `mihas-postgres-1` (the production DB).
  `beat` is behind the compose profile `beat`: compose creates it only while the
  server's `.env` holds `COMPOSE_PROFILES=beat`. A new server's first boot after the
  outage runs without it, with `OUTBOUND_EMAIL_HOLD=true`, until
  `manage.py outage_recovery --apply` has run (fixall F1.3, decided 2026-11-30;
  `docs/runbooks/new-server-deploy.md`, section 6).
- **Production DB:** runs **inside Docker** as `mihas-postgres-1`. The backend
  connects over the compose network as `postgresql://mihas:<pw>@postgres:5432/mihas`.
  Postgres is **not** published on the host (nothing listens on the host's
  `5432`) — reach it only via `docker compose exec postgres ...` on the box.
- Production is **not Neon, not Koyeb, not Vercel** — the platform migrated to
  this self-hosted stack. The backend image runs `apply_sql_migrations` on boot.
- Both jobs of `.github/workflows/deploy.yml` (`build-and-push` and `deploy`) run
  in the GitHub `production` environment (student-journey-repair task 2.7). That
  environment has no protection rules: the owner removed its approval rule
  (decision of 2026-11-20). Instead the Deploy workflow is disabled
  (`disabled_manually`) until the new server exists. Re-enabling it is a step of
  `docs/runbooks/new-server-deploy.md`, and from then on every green CI run on
  `main` deploys again.

### Logging in to the production EC2 box

The production box is reached over SSH with the `.pem` key that lives in
`/home/cosmas/Downloads/` (never in the repo, never committed):

```bash
# 1) Ensure the key is private, then connect
chmod 600 /home/cosmas/Downloads/mihasapplication2026.pem
ssh -i /home/cosmas/Downloads/mihasapplication2026.pem \
  ubuntu@ec2-13-244-37-190.af-south-1.compute.amazonaws.com
# On the box, the stack lives in ~/mihas
cd ~/mihas
docker compose -f docker-compose.prod.yml ps    # container health
```

Notes:
- The hostname resolves to internal `ip-172-31-8-104` once inside the VPC.
- `$POSTGRES_USER` / `$POSTGRES_DB` are **not** set in the interactive host
  shell — they live in the container env. Run psql/Django *inside* the
  container (examples below) so those vars expand, or a bare `psql -U root`
  fails with `role "root" does not exist`.

**Read-only verification (safe to run anytime)** — confirm which migrations are
applied and the tenant invariants hold:

```bash
# Which migrations are recorded (e.g. confirm the 2026_06_08 tenant scripts)
docker compose -f docker-compose.prod.yml exec -T postgres bash -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -c \
   "SELECT migration_name FROM migration_history ORDER BY 1;"'

# Tenant data sanity (canonical_programs non-zero, no dup hostnames/slugs, etc.)
docker compose -f docker-compose.prod.yml exec -T postgres bash -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -x -c \
   "SELECT (SELECT count(*) FROM canonical_programs) canonical_programs,
           (SELECT count(*) FROM institutions WHERE is_active) institutions_active,
           (SELECT count(*) FROM user_institution_memberships WHERE is_active) memberships;"'
```

**Operator-gated writes (backup-first, confirm before running).** Apply pending
additive migrations and seed per-school admins inside the `web` container:

```bash
# Migrations (the boot sweep also runs this; manual run lets you watch output)
docker compose -f docker-compose.prod.yml exec web python manage.py apply_sql_migrations --dry-run
docker compose -f docker-compose.prod.yml exec web python manage.py apply_sql_migrations

# Seed one institution-admin per active school (idempotent; password via flag/env,
# never hardcoded — bcrypt-hashed by the platform's own hasher):
docker compose -f docker-compose.prod.yml exec web \
  python manage.py seed_school_admins \
    --admin MIHAS=admin@mihas.edu.zm --admin KATC=admin@katc.edu.zm \
    --password "$SCHOOL_ADMIN_PASSWORD"
```

`seed_school_admins` is additive: it ensures the admin holds `review` (the
default `--permissions`) on each school and removes nothing, so grants an
operator added in the admin UI survive a re-run. `AccessGrant` rows are never
touched. Pass `--replace` to make the membership hold exactly the
`--permissions` list, or `--read-only` to grant none (both can remove
permissions, so treat them as operator-confirmed). Every membership change is
audited with ids and permission names only; `--dry-run` reports without writing.

Per the Hard Rules below, **production writes are operator steps**: take a backup
first (`./deploy/backup-db.sh`), prove the change on Neon, and never author a
schema/data change on production as the first step. Never echo or commit secret
values (DB passwords, the admin password, the `.pem`).

### Reaching the production DB (on the box)

```bash
cd ~/mihas
# psql shell into the production DB (the variables expand inside the container)
docker compose -f docker-compose.prod.yml exec postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
# row sanity check
docker compose -f docker-compose.prod.yml exec -T postgres \
  sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "\dt" -c "SELECT count(*) FROM applications;"'
```

## Copying Neon → Production

The authoritative procedure is **`deploy/RUNBOOK.md` §3 (Migrate the database:
Neon → local Postgres)**, plus `deploy/backup-db.sh`. In outline, run from the
box during a short maintenance window:

1. `pg_dump` from Neon in custom format into a local `neon-dump.pgcustom`.
2. Bring up only the `postgres` container.
3. `pg_restore --clean --if-exists --single-transaction` the dump into `mihas-postgres-1`,
   with `$POSTGRES_USER` and `$POSTGRES_DB` expanded inside the container.
4. Verify row counts (`\dt`, `SELECT count(*) FROM applications;`) against the source.
5. Only after the restore printed `restore ok` and the counts match:
   `shred -u neon-dump.pgcustom` — never leave a DB dump on disk. A failed restore keeps it.

Do not invent a different copy path; follow the RUNBOOK so the dump format,
flags, and cleanup stay consistent.

## Hard Rules

- **Author on Neon, then copy to production.** Never make production the first
  place a schema/data change lands.
- **Production schema changes ship as additive SQL scripts** under
  `backend/scripts/` (the `managed = False` convention from `tech.md`), applied
  by `apply_sql_migrations` — never as ad-hoc destructive edits.
- **Never run destructive SQL or destructive Neon MCP tools autonomously.**
  Confirm with the user; prefer a Neon branch.
- **Never commit real connection strings, the `.pem` key, or DB dumps.**
  `.env`/`.env.local` are gitignored and may hold real credentials locally; the
  SSH key stays in `/home/cosmas/Downloads/`.
- **Proxy trust:** Caddy is the single trusted proxy (`NUM_PROXIES=1`). The backend honours `X-Forwarded-For` only from a peer inside `TRUSTED_PROXY_CIDRS` (default loopback and private ranges, which covers the compose network). A second proxy in front (for example Cloudflare) needs `NUM_PROXIES=2` and that proxy's ranges added to `TRUSTED_PROXY_CIDRS`.
- **Never expose the production Postgres on a public port.** It stays on the
  internal compose network behind Caddy.
- Treat any production DB write as **high-risk** per the safety guardrails:
  back up first (`deploy/backup-db.sh`), prove on Neon, then apply.

## Related Docs

- `docs/runbooks/new-server-deploy.md` — the new server from nothing to serving: prerequisites, every env var, GitHub secrets, DNS, data, first deploy, re-enabling Deploy, post-deploy checks.
- `deploy/RUNBOOK.md` — full managed→self-hosted migration + DB restore.
- `deploy/docker-compose.prod.yml` — the production stack definition.
- `deploy/backup-db.sh` — production DB backup (pg_dump from the container).
- `docs/runbooks/multi-tenant-beanola-rollout.md` — Neon-branch-first migration proof.
- `docs/runbooks/multi-tenant-operations.md` — tenant/domain/document operations plus deploy rollback, disk cleanup, and service health.
- `docs/runbooks/database-backup-restore.md` — backup/restore procedures.
- `docs/schema-ownership.md` — table-level ownership map.

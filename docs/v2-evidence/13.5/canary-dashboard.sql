-- ===========================================================================
-- Task 13.5 - CANARY DASHBOARD, READ-ONLY
-- ===========================================================================
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 13.5
-- Requirements: R17, R18.5-R18.7
--
-- WHAT THIS FILE IS FOR
-- The bullet names nine signals to monitor during a canary. Five of them
-- already have an instrument in this release and are REUSED here rather than
-- rewritten; four have none, and those four are what this file adds. The last
-- statement is a single-row EXPORT so a canary window can be recorded as one
-- CSV line per sample.
--
-- Every statement is a SELECT. Safe on the production Postgres at any time; no
-- DDL, no DML, no locks beyond ordinary read snapshots.
--
--   Production (EC2 box, read-only):
--     cd ~/mihas && docker compose -f docker-compose.prod.yml exec -T postgres \
--       bash -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--       < docs/v2-evidence/13.5/canary-dashboard.sql
--
-- THE NINE SIGNALS AND WHERE EACH ONE LIVES
-- -----------------------------------------------------------------------------
--  # signal                 instrument                                    here?
--  1 authority denials      S1 below                                       NEW
--  2 schema drift           manage.py check_schema_drift  (boot gate)      reuse
--                           manage.py schema_manifest --verify            reuse
--                           raw/width-drift-probe.py  (the width class     NEW
--                             the boot gate documents as out of scope)
--                           13.5 preflight.sql gate 20                     NEW
--  3 assignment mismatches  13.2 invariants.sql gates 1, 2                 reuse
--                           13.4 invariants.sql gate 14                    reuse
--  4 autosave               S4 below                                       NEW
--  5 payment                13.2 gates 3, 8 · 13.4 gate 15                 reuse
--  6 jobs                   S6 below  +  redis-cli llen celery             NEW
--  7 tenant cache/domain    13.2 gate 7 · 13.4 gate 17                     reuse
--                           + GET /api/v1/catalog/context/ (smoke script)  reuse
--  8 documents              13.2 gate 6 · 13.4 gate 16                     reuse
--  9 communications         13.4 gates 18, 19                              reuse
-- -----------------------------------------------------------------------------
-- So a full canary sample is FOUR files, in this order:
--   docs/v2-evidence/13.2/invariants.sql   gates 1-9
--   docs/v2-evidence/13.4/invariants.sql   gates 10-19
--   docs/v2-evidence/13.5/canary-dashboard.sql   S1, S4, S6, + the export
--   docs/v2-evidence/13.5/preflight.sql    gates 20-25  (also a go/no-go)
--
-- THE WINDOW
-- Every rate below is measured over the trailing interval in :window (default
-- 1 hour). Override per sample:
--   psql ... -v window="'15 minutes'" -f canary-dashboard.sql
-- ===========================================================================

\pset pager off
\if :{?window}
\else
  \set window '''1 hour'''
\endif

\echo '== Canary window =='
SELECT :window::interval AS window, now() AS sampled_at, current_database() AS database;

-- ---------------------------------------------------------------------------
-- S1 - AUTHORITY DENIALS
--
-- TenantAuditService writes `auth.denied` (a missing capability, from
-- apps/catalog/permissions.py) and `scope.denied` (a masked out-of-scope
-- lookup) into audit_logs with retention_category='security'. Both are
-- EXPECTED in small numbers: a denial is the platform working. What a canary
-- watches for is a STEP CHANGE, because that means V2 resolved a capability
-- differently from V1 and a real staff member is now locked out of their own
-- tenant.
--
-- HONEST LIMIT, stated because it changes how this signal is read:
-- `_emit_auth_denied` passes no institution_id, so an `auth.denied` row
-- carries `changes->>'actor_role'`, `required_capability`, `resource_type` and
-- `request_id` but NOT a target tenant. This signal therefore cannot be scoped
-- to the canary tenant. It is a platform-wide rate, and the discriminator is
-- the ACTOR ROLE: a denial against role 'admin' or 'reviewer' is a scoped
-- operator being refused and is the one worth paging on; a denial against
-- 'student' or a null actor is ordinary traffic hitting a closed door.
--
-- HEALTHY   : admin_or_reviewer_denials = 0 over the window.
-- ROLLBACK  : admin_or_reviewer_denials > 0 for two consecutive samples, or
--             any single sample above 5. A scoped operator denied twice is a
--             capability regression, not a probe.
-- WATCH     : student_or_anon_denials rising with no deploy correlation is
--             probing, not a regression - route it to security review, not to
--             a rollback.
-- ---------------------------------------------------------------------------
\echo '== S1: authority denials (NEW) =='
SELECT
  'S1 authority denials' AS signal,
  count(*)                                                              AS denials_total,
  count(*) FILTER (WHERE action = 'auth.denied')                         AS auth_denied,
  count(*) FILTER (WHERE action = 'scope.denied')                        AS scope_denied,
  count(*) FILTER (WHERE changes ->> 'actor_role' IN ('admin', 'reviewer'))
                                                                        AS admin_or_reviewer_denials,
  count(*) FILTER (WHERE changes ->> 'actor_role' NOT IN ('admin', 'reviewer')
                      OR changes ->> 'actor_role' IS NULL)              AS student_or_anon_denials,
  count(DISTINCT actor_id)                                              AS distinct_actors,
  CASE
    WHEN count(*) FILTER (WHERE changes ->> 'actor_role' IN ('admin', 'reviewer')) = 0
      THEN 'PASS'
    WHEN count(*) FILTER (WHERE changes ->> 'actor_role' IN ('admin', 'reviewer')) > 5
      THEN 'ROLLBACK - a scoped operator is being refused their own tenant'
    ELSE 'WATCH - re-sample; two consecutive non-zero samples trip rollback'
  END AS verdict
FROM audit_logs
WHERE action IN ('auth.denied', 'scope.denied')
  AND created_at > now() - :window::interval;

\echo '-- which capability, which role, so a regression is identifiable --'
SELECT
  changes ->> 'actor_role'                AS actor_role,
  action,
  changes ->> 'required_capability'       AS required_capability,
  changes ->> 'resource_type'             AS resource_type,
  count(*)                                AS denials,
  max(created_at)                          AS most_recent
FROM audit_logs
WHERE action IN ('auth.denied', 'scope.denied')
  AND created_at > now() - :window::interval
GROUP BY 1, 2, 3, 4
ORDER BY denials DESC, actor_role NULLS LAST
LIMIT 25;

-- ---------------------------------------------------------------------------
-- S4 - AUTOSAVE
--
-- "Never remove admissions auto-save behavior without a replacement" is a hard
-- product constraint: students apply on unstable connections. The DB-side
-- question is narrow but real - ARE AUTOSAVE WRITES LANDING? A draft whose
-- updated_at never moves past created_at was created and then never
-- successfully saved again, which is what a broken autosave looks like from
-- the database.
--
-- HONEST LIMIT, and it is the important one:
-- GATE-13.2-03 (a stale tab's reload reverting another device's newer write)
-- is NOT observable here. A lost update leaves a row that looks perfectly
-- legitimate - correct shape, plausible timestamp, wrong content. No SQL can
-- see it after the fact. The canary control for GATE-13.2-03 is the two-tab
-- operator probe in post-deploy-smoke.sh step 8, which reproduces the exact
-- finding in about sixty seconds, plus keeping the canary cohort small enough
-- that a report is actionable.
--
-- HEALTHY   : drafts_touched_in_window > 0 whenever students are active, and
--             never_saved_after_create = 0 among drafts older than 5 minutes.
-- ROLLBACK  : never_saved_after_create > 0 among drafts older than 5 minutes,
--             i.e. a student opened a draft and no autosave ever succeeded.
-- ---------------------------------------------------------------------------
\echo '== S4: autosave write liveness (NEW) =='
SELECT
  'S4 autosave' AS signal,
  count(*) FILTER (WHERE status = 'draft')                              AS drafts_total,
  count(*) FILTER (WHERE status = 'draft'
                     AND updated_at > now() - :window::interval)        AS drafts_touched_in_window,
  count(*) FILTER (WHERE status = 'draft'
                     AND created_at < now() - interval '5 minutes'
                     AND updated_at <= created_at + interval '2 seconds')
                                                                        AS never_saved_after_create,
  count(*) FILTER (WHERE status = 'draft'
                     AND updated_at > created_at + interval '2 seconds') AS saved_at_least_once,
  max(updated_at) FILTER (WHERE status = 'draft')                        AS most_recent_draft_write,
  CASE WHEN count(*) FILTER (WHERE status = 'draft'
                               AND created_at < now() - interval '5 minutes'
                               AND updated_at <= created_at + interval '2 seconds') = 0
       THEN 'PASS'
       ELSE 'ROLLBACK - a draft exists that no autosave ever persisted' END AS verdict
FROM applications;

-- ---------------------------------------------------------------------------
-- S6 - JOBS
--
-- Three separate questions an operator conflates at their peril:
--   (a) is the BROKER draining?           -> redis-cli llen celery (NOT SQL)
--   (b) is the durable OUTBOX draining?   -> below
--   (c) is BEAT dispatching its sweeps?   -> below, by proxy
--
-- (a) is not answerable in SQL at all. The harness's `broker_queue_depth` is
-- literally `LLEN celery` on Redis (harness/adapters/adapter_server.py
-- `_redis_total_llen`), so the production equivalent is one command:
--
--     docker compose -f docker-compose.prod.yml exec redis redis-cli llen celery
--
-- (c) is measured by proxy, and the proxies are labelled as proxies. The
-- authoritative check is the beat container's own log. The four sweeps 13.4 §7
-- exercised leave these traces:
--     poll_pending_payments_task            -> payments pending > 24h drops to 0
--     reconcile_document_storage_task       -> 13.4 gate 16
--     sweep_pending_domain_verifications_task -> institution_domains.last_checked_at
--     process_pending_emails_task           -> 13.4 gate 18
-- Only the domain sweep stamps a timestamp a query can read directly, so it is
-- the one proxy with real resolution.
--
-- HEALTHY   : outbox_failed = 0; outbox_pending_over_15m = 0.
-- ROLLBACK  : outbox_failed > 0 (a committed promise the platform cannot keep),
--             or outbox_pending_over_15m rising across two samples (nothing is
--             consuming the ledger).
-- ---------------------------------------------------------------------------
\echo '== S6: durable job ledger + beat liveness proxies (NEW) =='
SELECT
  'S6 jobs' AS signal,
  (SELECT count(*) FROM outbox_events WHERE status = 'pending')          AS outbox_pending,
  (SELECT count(*) FROM outbox_events WHERE status = 'failed')           AS outbox_failed,
  (SELECT count(*) FROM outbox_events
    WHERE status = 'pending' AND created_at < now() - interval '15 minutes')
                                                                        AS outbox_pending_over_15m,
  (SELECT count(*) FROM outbox_events
    WHERE created_at > now() - :window::interval)                        AS outbox_created_in_window,
  (SELECT coalesce(max(retry_count), 0) FROM outbox_events)              AS worst_retry_count,
  CASE
    WHEN (SELECT count(*) FROM outbox_events WHERE status = 'failed') > 0
      THEN 'ROLLBACK - a committed outbox event has failed terminally'
    WHEN (SELECT count(*) FROM outbox_events
           WHERE status = 'pending' AND created_at < now() - interval '15 minutes') > 0
      THEN 'WATCH - re-sample; a rising backlog means nothing is consuming it'
    ELSE 'PASS' END AS verdict;

\echo '-- beat-sweep liveness PROXIES (the beat container log is authoritative) --'
SELECT
  'S6 beat proxies' AS signal,
  (SELECT max(last_checked_at) FROM institution_domains)                 AS domain_sweep_last_checked,
  (SELECT count(*) FROM institution_domains
    WHERE status = 'pending_dns' AND last_checked_at IS NULL
      AND created_at < now() - interval '1 hour')                        AS domain_backlog_over_1h,
  (SELECT count(*) FROM payments
    WHERE lower(coalesce(status, '')) = 'pending'
      AND created_at < now() - interval '24 hours')                      AS payment_sweep_overdue,
  (SELECT count(*) FROM email_queue
    WHERE status = 'processing' AND created_at < now() - interval '1 hour')
                                                                        AS email_sweep_wedged,
  CASE WHEN (SELECT count(*) FROM institution_domains
              WHERE status = 'pending_dns' AND last_checked_at IS NULL
                AND created_at < now() - interval '1 hour') = 0
        AND (SELECT count(*) FROM payments
              WHERE lower(coalesce(status, '')) = 'pending'
                AND created_at < now() - interval '24 hours') = 0
        AND (SELECT count(*) FROM email_queue
              WHERE status = 'processing' AND created_at < now() - interval '1 hour') = 0
       THEN 'PASS - no sweep is visibly behind'
       ELSE 'ROLLBACK - at least one beat sweep is not running' END AS verdict;

-- ---------------------------------------------------------------------------
-- THE EXPORT - one row per sample, for the canary window record
--
-- Nine columns, one per named signal, plus the window and the fingerprint.
-- Signals whose instrument lives elsewhere carry the value that file's gate
-- reports, recomputed here so the export is self-contained; the gate file
-- remains the place the reasoning lives.
--
-- To append a CSV sample from the box:
--   docker compose -f docker-compose.prod.yml exec -T postgres bash -lc \
--     'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" --csv -t -c "<the SELECT below>"' \
--     >> canary-export.csv
-- ---------------------------------------------------------------------------
\echo '== EXPORT: one row, all nine signals =='
SELECT
  now()                                                                  AS sampled_at,
  :window::interval                                                      AS window,
  -- 1 authority denials
  (SELECT count(*) FROM audit_logs
    WHERE action IN ('auth.denied', 'scope.denied')
      AND changes ->> 'actor_role' IN ('admin', 'reviewer')
      AND created_at > now() - :window::interval)                        AS s1_operator_denials,
  -- 2 schema drift (the DB-observable half; the boot gate is the other half)
  (SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND NOT convalidated)
                                                                         AS s2_not_valid_fks,
  (SELECT count(*) FROM migration_history
    WHERE checksum IS NULL OR length(checksum) <> 64)                    AS s2_bad_checksums,
  -- 3 assignment mismatches
  (SELECT count(*) FROM applications a
    JOIN programs p ON p.id = a.program_offering_id
    WHERE a.institution_id IS NOT NULL
      AND p.institution_id IS DISTINCT FROM a.institution_id)            AS s3_mis_bound_applications,
  -- 4 autosave
  (SELECT count(*) FROM applications
    WHERE status = 'draft' AND created_at < now() - interval '5 minutes'
      AND updated_at <= created_at + interval '2 seconds')               AS s4_drafts_never_saved,
  -- 5 payment
  (SELECT count(*) FROM payments
    WHERE lower(coalesce(status, '')) = 'pending'
      AND created_at < now() - interval '24 hours')                      AS s5_payments_pending_over_24h,
  (SELECT count(*) FROM (
      SELECT application_id FROM payments
      WHERE status IN ('pending', 'processing')
      GROUP BY application_id HAVING count(*) > 1) d)                    AS s5_double_open_collections,
  -- 6 jobs
  (SELECT count(*) FROM outbox_events WHERE status = 'failed')           AS s6_outbox_failed,
  (SELECT count(*) FROM outbox_events
    WHERE status = 'pending' AND created_at < now() - interval '15 minutes')
                                                                         AS s6_outbox_stale,
  -- 7 tenant cache/domain
  (SELECT count(*) FROM (
      SELECT lower(hostname) FROM institution_domains
      WHERE status = 'active' AND is_active
      GROUP BY lower(hostname) HAVING count(*) > 1) d)                   AS s7_hostname_collisions,
  (SELECT count(*) FROM institution_domains
    WHERE status = 'pending_dns' AND last_checked_at IS NULL
      AND created_at < now() - interval '1 hour')                        AS s7_domain_backlog,
  -- 8 documents
  (SELECT count(*) FROM document_upload_stages
    WHERE state = 'staged' AND created_at < now() - interval '15 minutes')
                                                                         AS s8_stale_staged,
  (SELECT count(*) FROM document_upload_stages WHERE state = 'orphaned') AS s8_orphaned_queue,
  -- 9 communications
  (SELECT count(*) FROM email_queue
    WHERE status = 'processing' AND created_at < now() - interval '1 hour')
                                                                         AS s9_email_wedged,
  (SELECT count(*) FROM email_queue WHERE status = 'failed')             AS s9_email_failed,
  (SELECT count(*) FROM communication_templates
    WHERE institution_id IS NULL
      AND (subject_template ILIKE '%MIHAS%' OR subject_template ILIKE '%KATC%'
           OR body_template ILIKE '%MIHAS%' OR body_template ILIKE '%KATC%'))
                                                                         AS s9_legacy_branded_fallbacks,
  -- fingerprint
  current_database()                                                     AS database,
  (SELECT count(*) FROM migration_history)                               AS migrations_recorded;

-- ===========================================================================
-- End. Three new signals (S1, S4, S6) plus a nine-column export. The other six
-- signals are answered by 13.2's gates 1-9 and 13.4's gates 10-19 - run those
-- files, do not re-implement them.
-- ===========================================================================

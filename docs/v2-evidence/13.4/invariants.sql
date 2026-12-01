-- ===========================================================================
-- Task 13.4 - migration / restore invariants, READ-ONLY
-- ===========================================================================
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 13.4
-- Requirements: R15, R17, R18.3-R18.7
--
-- WHAT THIS FILE IS FOR
-- This is the gate set an operator runs AFTER a migration or a restore, before
-- letting traffic back in. It is safe to run against Neon or against the
-- production Postgres: every statement is a SELECT, there is no DDL, no DML,
-- and no locking beyond a catalogue read.
--
--   psql "$DSN" -f docs/v2-evidence/13.4/invariants.sql
--
-- WHAT THIS FILE DELIBERATELY DOES NOT CONTAIN
-- The nine data-integrity gates in docs/v2-evidence/13.2/invariants.sql are
-- REUSED, not restated. Run that file first; this one adds only the gates that
-- are about the MIGRATION and the RESTORE rather than about the data:
--
--   reused from 13.2  gate 3  payments: orphans + payer identity
--   reused from 13.2  gate 5  capacity: counter drift + over-capacity
--   reused from 13.2  gate 6  waitlist: contiguous positions
--   reused from 13.2  gate 7  documents: orphans + uploader identity
--   reused from 13.2  gate 8  domains: one active row per hostname
--   reused from 13.2  gate 9  payments pending > 24h + outbox failures
--   reused from 12.3          legacy-cohort contraction counts
--
-- Gates below are numbered from 10 so the two files compose without collision.
-- Every gate prints a row; a gate is CLEAN when its verdict column says PASS.
-- ===========================================================================

\pset pager off
\timing on

-- ---------------------------------------------------------------------------
-- Gate 10 - migration ledger integrity
-- Every recorded migration must carry a FULL sha256. The runner writes 64 hex
-- chars; a shorter value can never match on a later --verify, so it is a
-- permanently-unmatchable row rather than a cosmetic problem.
-- 13.1 found exactly two such rows on the Neon authoring branch
-- (schema_cleanup_device_session_default.sql, schema_cleanup_drop_stale_columns.sql).
-- GATE: checksum_wrong_length = 0 AND checksum_null = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate10 migration ledger integrity'                                  AS gate,
  count(*)                                                             AS rows_total,
  count(*) FILTER (WHERE checksum IS NULL)                             AS checksum_null,
  count(*) FILTER (WHERE checksum IS NOT NULL AND length(checksum) <> 64) AS checksum_wrong_length,
  CASE WHEN count(*) FILTER (WHERE checksum IS NULL) = 0
        AND count(*) FILTER (WHERE checksum IS NOT NULL AND length(checksum) <> 64) = 0
       THEN 'PASS' ELSE 'FAIL - a row here can never satisfy --verify' END AS verdict
FROM migration_history;

-- The offending rows, so the operator does not have to go looking.
SELECT 'gate10 detail' AS gate, migration_name, length(checksum) AS checksum_length
FROM migration_history
WHERE checksum IS NULL OR length(checksum) <> 64
ORDER BY migration_name;

-- ---------------------------------------------------------------------------
-- Gate 11 - no permanently-unvalidated foreign keys
-- An expand/validate pair leaves NOT VALID only between the two halves. A FK
-- that is still NOT VALID after the sweep has finished means some _validate.sql
-- does not exist, and while that is true `schema_manifest --verify` can never
-- return ok - so a REAL future violation is indistinguishable from the
-- permanent one. That was GATE-13.1-01 (nine FKs on the three July tenant
-- tables); 2026_08_12_01_tenant_new_table_fk_validate.sql closes it.
-- GATE: not_valid_fks = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate11 unvalidated foreign keys' AS gate,
  count(*)                          AS not_valid_fks,
  CASE WHEN count(*) = 0 THEN 'PASS'
       ELSE 'FAIL - --verify cannot return ok while this is non-zero' END AS verdict
FROM pg_constraint
WHERE contype = 'f' AND NOT convalidated;

SELECT 'gate11 detail' AS gate,
       conrelid::regclass::text AS table_name,
       conname,
       pg_get_constraintdef(oid) AS definition
FROM pg_constraint
WHERE contype = 'f' AND NOT convalidated
ORDER BY 2, 3;

-- ---------------------------------------------------------------------------
-- Gate 12 - the restore is complete, not merely successful
-- pg_restore exits 0 on a partial restore in more situations than an operator
-- expects. The cheap structural check is that the tables the application
-- cannot start without are present AND the expanded columns exist. This is the
-- same question check_schema_drift answers at boot; running it as SQL means an
-- operator can answer it BEFORE starting the app.
-- GATE: missing_core_tables = 0.
-- ---------------------------------------------------------------------------
WITH required(t) AS (
  VALUES ('applications'), ('payments'), ('profiles'), ('institutions'),
         ('programs'), ('intakes'), ('program_intakes'), ('application_documents'),
         ('migration_history'), ('audit_logs'), ('outbox_events'),
         ('canonical_programs'), ('institution_domains'),
         ('user_institution_memberships'), ('access_grants')
)
SELECT
  'gate12 restore completeness' AS gate,
  (SELECT count(*) FROM information_schema.tables
    WHERE table_schema = 'public' AND table_type = 'BASE TABLE')      AS base_tables,
  count(*) FILTER (WHERE c.table_name IS NULL)                         AS missing_core_tables,
  string_agg(r.t, ', ') FILTER (WHERE c.table_name IS NULL)            AS missing_list,
  CASE WHEN count(*) FILTER (WHERE c.table_name IS NULL) = 0
       THEN 'PASS' ELSE 'FAIL - do not start the app on this database' END AS verdict
FROM required r
LEFT JOIN information_schema.tables c
       ON c.table_schema = 'public' AND c.table_name = r.t;

-- ---------------------------------------------------------------------------
-- Gate 13 - the expanded columns the running code selects actually exist
-- This is the exact failure mode a restore-from-backup hits: the DATA is
-- intact, the SCHEMA is one migration behind, and every request 500s because
-- Django emits SELECT ..., <missing_col>. Measured on the restored snapshot in
-- clause 7: five missing columns on `applications` and two missing tables.
-- GATE: missing_expanded_columns = 0.
-- ---------------------------------------------------------------------------
WITH expected(tbl, col) AS (
  VALUES ('applications', 'institution_id'),
         ('applications', 'program_id'),
         ('applications', 'program_offering_id'),
         ('applications', 'intake_id'),
         ('applications', 'assignment_quarantined'),
         ('applications', 'assignment_version'),
         ('applications', 'configuration_version'),
         ('applications', 'requirements_snapshot'),
         ('applications', 'eligibility_snapshot'),
         ('applications', 'draft_name'),
         ('payments', 'application_quarantined')
)
SELECT
  'gate13 expanded columns present' AS gate,
  count(*) FILTER (WHERE c.column_name IS NULL) AS missing_expanded_columns,
  string_agg(e.tbl || '.' || e.col, ', ') FILTER (WHERE c.column_name IS NULL) AS missing_list,
  CASE WHEN count(*) FILTER (WHERE c.column_name IS NULL) = 0
       THEN 'PASS'
       ELSE 'FAIL - run apply_sql_migrations before serving traffic' END AS verdict
FROM expected e
LEFT JOIN information_schema.columns c
       ON c.table_schema = 'public' AND c.table_name = e.tbl AND c.column_name = e.col;

-- ---------------------------------------------------------------------------
-- Gate 14 - the canonical-assignment CHECK is present and its exemption is
-- not load-bearing forever
-- chk_applications_canonical_assignment exempts a non-draft row from the four
-- canonical ids ONLY while assignment_quarantined = true. Quarantined rows are
-- an operator queue, not a resting state: a non-zero count is the DATA-03 /
-- task 3.2 cohort still waiting for assignment.
-- GATE: check_present = true. quarantined_rows is CONTEXT, not a failure.
-- ---------------------------------------------------------------------------
-- The counts are issued through query_to_xml so that this gate REPORTS on a
-- pre-expand database instead of aborting on it. Referencing
-- applications.assignment_quarantined directly makes the whole statement
-- unparseable when the expand has not run - which is precisely the database an
-- operator is holding after a restore-from-backup, i.e. the moment they most
-- need the gate to answer. query_to_xml's argument is a string, so the inner
-- SQL is only parsed when the CASE actually reaches it. Still read-only.
WITH expanded AS (
  SELECT count(*) = 4 AS ready
  FROM information_schema.columns
  WHERE table_schema = 'public' AND table_name = 'applications'
    AND column_name IN ('assignment_quarantined', 'institution_id',
                        'program_id', 'program_offering_id')
), counted AS (
  SELECT
    e.ready,
    CASE WHEN e.ready THEN (xpath('/row/c/text()', query_to_xml(
      'SELECT count(*) AS c FROM applications WHERE assignment_quarantined',
      false, true, '')))[1]::text::bigint END AS quarantined_rows,
    CASE WHEN e.ready THEN (xpath('/row/c/text()', query_to_xml(
      'SELECT count(*) AS c FROM applications WHERE status <> ''draft''
         AND NOT assignment_quarantined
         AND (institution_id IS NULL OR program_id IS NULL
              OR program_offering_id IS NULL OR intake_id IS NULL)',
      false, true, '')))[1]::text::bigint END AS unquarantined_violators
  FROM expanded e
)
SELECT
  'gate14 canonical assignment guard' AS gate,
  EXISTS (SELECT 1 FROM pg_constraint
           WHERE conname = 'chk_applications_canonical_assignment')     AS check_present,
  c.quarantined_rows,
  c.unquarantined_violators,
  CASE
    WHEN NOT c.ready
      THEN 'N/A - expand has not run on this database (see gate 13)'
    WHEN EXISTS (SELECT 1 FROM pg_constraint
                  WHERE conname = 'chk_applications_canonical_assignment')
     AND c.unquarantined_violators = 0
      THEN 'PASS'
    ELSE 'FAIL' END AS verdict
FROM counted c;

-- ---------------------------------------------------------------------------
-- Gate 15 - one open payment collection per application
-- uq_payments_one_active_per_application is what stops a reconciliation sweep
-- or a retrying student from opening a second collection against the same
-- application. Confirmed live on the expanded schema in clause 6.
-- GATE: index_present = true AND applications_with_multiple_open = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate15 one open collection per application' AS gate,
  EXISTS (SELECT 1 FROM pg_indexes
           WHERE indexname = 'uq_payments_one_active_per_application')  AS index_present,
  (SELECT count(*) FROM (
      SELECT application_id
      FROM payments
      WHERE status IN ('pending', 'processing')
      GROUP BY application_id
      HAVING count(*) > 1
   ) d)                                                                 AS applications_with_multiple_open,
  CASE WHEN (SELECT count(*) FROM (
               SELECT application_id FROM payments
               WHERE status IN ('pending', 'processing')
               GROUP BY application_id HAVING count(*) > 1) d) = 0
       THEN 'PASS' ELSE 'FAIL - double-charge exposure' END AS verdict;

-- ---------------------------------------------------------------------------
-- Gate 16 - document evidence has no silently-dropped stages
-- The 7.3 sweeper is allowed to leave `compensation_pending` (it will retry)
-- and `orphaned` (it wants an operator). What it must never do is leave a
-- `staged` row older than its own cutoff, because that is an object nobody
-- owns. 15 min is DOCUMENT_STAGE_RECONCILE_AFTER_SECONDS.
-- GATE: stale_staged = 0. orphaned is the OPERATOR QUEUE, reported not failed.
-- ---------------------------------------------------------------------------
SELECT
  'gate16 document stage reconciliation' AS gate,
  count(*) FILTER (WHERE state = 'staged'
                     AND created_at < now() - interval '15 minutes')    AS stale_staged,
  count(*) FILTER (WHERE state = 'compensation_pending')                AS compensation_pending,
  count(*) FILTER (WHERE state = 'orphaned')                            AS orphaned_operator_queue,
  CASE WHEN count(*) FILTER (WHERE state = 'staged'
                               AND created_at < now() - interval '15 minutes') = 0
       THEN 'PASS' ELSE 'FAIL - run reconcile_document_storage_task' END AS verdict
FROM document_upload_stages;

-- ---------------------------------------------------------------------------
-- Gate 17 - the domain verification backlog is being drained
-- A pending_dns row with last_checked_at IS NULL is a committed verification
-- job whose dispatch never ran (broker down when it was created). The 4.4
-- sweep exists to re-dispatch exactly those. A row older than an hour with a
-- NULL last_checked_at means the sweep is not running at all.
-- GATE: never_checked_over_1h = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate17 domain verification backlog' AS gate,
  count(*) FILTER (WHERE status = 'pending_dns')                        AS pending_dns,
  count(*) FILTER (WHERE status = 'pending_dns' AND last_checked_at IS NULL) AS never_checked,
  count(*) FILTER (WHERE status = 'pending_dns' AND last_checked_at IS NULL
                     AND created_at < now() - interval '1 hour')        AS never_checked_over_1h,
  CASE WHEN count(*) FILTER (WHERE status = 'pending_dns' AND last_checked_at IS NULL
                               AND created_at < now() - interval '1 hour') = 0
       THEN 'PASS'
       ELSE 'FAIL - sweep_pending_domain_verifications_task is not running' END AS verdict
FROM institution_domains;

-- ---------------------------------------------------------------------------
-- Gate 18 - the communication queue is not wedged
-- `processing` is a claim, not a resting state: EMAIL_PROCESSING_RECLAIM_AGE is
-- 10 minutes, after which process_pending_emails_task reclaims the row to
-- `retrying`. A row stuck in `processing` for an hour means no sweep is running.
-- GATE: wedged_processing = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate18 communication queue liveness' AS gate,
  count(*) FILTER (WHERE status = 'pending')                            AS pending,
  count(*) FILTER (WHERE status = 'retrying')                           AS retrying,
  count(*) FILTER (WHERE status = 'processing'
                     AND created_at < now() - interval '1 hour')        AS wedged_processing,
  count(*) FILTER (WHERE status = 'failed')                             AS failed,
  CASE WHEN count(*) FILTER (WHERE status = 'processing'
                               AND created_at < now() - interval '1 hour') = 0
       THEN 'PASS'
       ELSE 'FAIL - process_pending_emails_task is not running' END AS verdict
FROM email_queue;

-- ---------------------------------------------------------------------------
-- Gate 19 - the platform-wide communication fallback is not a tenant's brand
-- Beanola owns the platform; MIHAS and KATC are example tenants. A template row
-- with institution_id IS NULL is the fallback EVERY tenant gets, so it must
-- carry neutral platform branding. GATE-13.4-01: on a fresh-from-empty build
-- all 19 rows seeded by 2026_05_19_seed_communication_templates.sql are
-- legacy-branded AND institution_id IS NULL, and clause 6 saw one reach a real
-- queued email. This gate is the drift guard for that.
-- GATE: legacy_branded_fallbacks = 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate19 neutral communication fallback' AS gate,
  count(*)                                                              AS templates_total,
  count(*) FILTER (WHERE institution_id IS NULL)                        AS platform_fallbacks,
  count(*) FILTER (WHERE institution_id IS NULL
                     AND (subject_template ILIKE '%MIHAS%'
                          OR subject_template ILIKE '%KATC%'
                          OR body_template ILIKE '%MIHAS%'
                          OR body_template ILIKE '%KATC%'))             AS legacy_branded_fallbacks,
  CASE WHEN count(*) FILTER (WHERE institution_id IS NULL
                               AND (subject_template ILIKE '%MIHAS%'
                                    OR subject_template ILIKE '%KATC%'
                                    OR body_template ILIKE '%MIHAS%'
                                    OR body_template ILIKE '%KATC%')) = 0
       THEN 'PASS'
       ELSE 'FAIL - GATE-13.4-01: a tenant brand is the platform default' END AS verdict
FROM communication_templates;

\timing off
-- ===========================================================================
-- End. Ten gates (10-19), all read-only. Run 13.2's nine data gates alongside;
-- neither file repeats the other.
-- ===========================================================================

-- Task 13.4 - characterise the "production-like" snapshot. READ-ONLY.
--
-- Production cannot be copied from here, so the snapshot used for the
-- migration-from-snapshot rehearsal is an APPROXIMATION. This file measures the
-- things that decide whether the approximation is worth anything: the row
-- volumes the migrations actually touch, the legacy cohorts task 12.3 measured
-- (the reason the contraction is blocked), the quarantined rows task 3.2 left
-- behind, and the migration_history state including task 13.1's two
-- truncated-checksum rows.
--
-- It SELECTs only. Safe to run on the Neon default branch or on production.

\echo '== S1. scale: what the migrations have to move through =='
SELECT
  (SELECT count(*) FROM information_schema.tables
    WHERE table_schema = 'public' AND table_type = 'BASE TABLE') AS base_tables,
  (SELECT count(*) FROM applications)                            AS applications,
  (SELECT count(*) FROM payments)                                AS payments,
  (SELECT count(*) FROM profiles)                                AS profiles,
  (SELECT count(*) FROM application_documents)                   AS application_documents,
  (SELECT count(*) FROM institutions)                            AS institutions,
  (SELECT count(*) FROM migration_history)                       AS migration_history_rows;

\echo ''
\echo '== S2. task 3.2 cohort: applications with no canonical assignment =='
\echo '   (12.3 gate 4 measured 33 of these; they are why the contraction has an'
\echo '    empty comparison domain, and they are what assignment_quarantined exists for)'
SELECT count(*) AS applications_total,
       count(*) FILTER (WHERE institution_id IS NULL
                          OR program_id IS NULL
                          OR program_offering_id IS NULL
                          OR intake_id IS NULL)      AS missing_any_canonical_id,
       count(*) FILTER (WHERE status <> 'draft'
                          AND (institution_id IS NULL
                            OR program_id IS NULL
                            OR program_offering_id IS NULL
                            OR intake_id IS NULL))   AS non_draft_missing_canonical_id
  FROM applications;

\echo ''
\echo '== S3. task 12.3 legacy cohort: non-null values in the 7 contraction candidates =='
\echo '   (12.3 gate 2 measured 92 across these columns; a non-zero count is what'
\echo '    keeps the contract migration refusing to run)'
SELECT
  count(*) FILTER (WHERE payment_method IS NOT NULL)      AS payment_method,
  count(*) FILTER (WHERE payer_name IS NOT NULL)          AS payer_name,
  count(*) FILTER (WHERE payer_phone IS NOT NULL)         AS payer_phone,
  count(*) FILTER (WHERE amount IS NOT NULL)              AS amount,
  count(*) FILTER (WHERE paid_at IS NOT NULL)             AS paid_at,
  count(*) FILTER (WHERE momo_ref IS NOT NULL)            AS momo_ref,
  count(*) FILTER (WHERE pop_url IS NOT NULL)             AS pop_url,
  count(*) FILTER (WHERE payment_verified_at IS NOT NULL) AS payment_verified_at_BLOCKED,
  count(*) FILTER (WHERE payment_verified_by IS NOT NULL) AS payment_verified_by_BLOCKED
  FROM applications;

\echo ''
\echo '== S4. task 3.5 cohort: payments with no application relationship =='
SELECT count(*) AS payments_total,
       count(*) FILTER (WHERE application_id IS NULL) AS payments_without_application
  FROM payments;

\echo ''
\echo '== S5. migration_history: how far the snapshot has been migrated =='
SELECT count(*) AS rows_total,
       count(*) FILTER (WHERE checksum IS NULL)          AS checksum_null,
       count(*) FILTER (WHERE length(checksum) = 64)     AS checksum_full_sha256,
       count(*) FILTER (WHERE length(checksum) <> 64
                          AND checksum IS NOT NULL)      AS checksum_wrong_length
  FROM migration_history;

\echo ''
\echo '== S6. GATE-13.1-04 (data lane): the two truncated-checksum rows =='
\echo '   the runner writes a full 64-char sha256, so these two can never match'
SELECT migration_name, length(checksum) AS checksum_length
  FROM migration_history
 WHERE checksum IS NOT NULL AND length(checksum) <> 64
 ORDER BY 1;

\echo ''
\echo '== S7. NOT VALID foreign keys present in the snapshot =='
SELECT count(*) AS not_valid_fks FROM pg_constraint
 WHERE contype = 'f' AND convalidated = false;

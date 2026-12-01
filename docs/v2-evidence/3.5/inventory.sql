-- Task 3.5 — READ-ONLY preflight/inventory for canonical payments + document
-- versions. Safe to run anytime on any environment (Neon default, Neon branch,
-- production self-hosted Postgres). No mutation. Lives under docs/ so the
-- apply_sql_migrations boot sweep never touches it.
--
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 3.5
-- Requirements: R11.7-R11.8, R15.5-R15.6, R15.9 ; Findings: DATA-11, STU-19
--
-- The operator runs Blocks A-F on production (read-only) during the deployment
-- window BEFORE applying the forward scripts. If Block A shows orphan payments,
-- the backfill recovers or quarantines them; any that remain un-quarantined make
-- the VALIDATE in 2026_07_19_03 fail closed (R15.3) — investigate before retry.

-- ---------------------------------------------------------------------------
-- Block A — Payment orphan / duplicate inventory (zero-orphan gate, R15.9).
-- ---------------------------------------------------------------------------
SELECT
    (SELECT count(*) FROM payments)                                            AS total_payments,
    (SELECT count(*) FROM payments WHERE application_id IS NULL)               AS null_application_orphans,
    (SELECT count(*) FROM payments p WHERE p.application_id IS NOT NULL
        AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.id = p.application_id)) AS dangling_application_fk,
    (SELECT count(*) FROM (
        SELECT transaction_reference FROM payments
        WHERE transaction_reference IS NOT NULL AND transaction_reference <> ''
        GROUP BY transaction_reference HAVING count(*) > 1) t)                 AS dup_txn_ref_groups,
    (SELECT count(*) FROM payments WHERE application_id IS NULL AND metadata ? 'application_id')
                                                                               AS orphans_recoverable_from_metadata;

-- ---------------------------------------------------------------------------
-- Block B — Payments FK ON DELETE action (expect SET NULL pre-3.5, CASCADE after).
-- ---------------------------------------------------------------------------
SELECT conname, convalidated, pg_get_constraintdef(oid) AS def
FROM pg_constraint
WHERE conrelid = 'payments'::regclass AND contype = 'f'
ORDER BY conname;

-- ---------------------------------------------------------------------------
-- Block C — Payment-projection mismatch baseline (why the deprecated application
--           payment columns MUST stay until task 12.3; R15.6/R15.9). NOT a task
--           3.5 gate — informational, tracked to zero by task 12.3.
-- ---------------------------------------------------------------------------
WITH ap AS (
    SELECT a.id, a.payment_status AS ps,
        EXISTS(SELECT 1 FROM payments p WHERE p.application_id = a.id) AS has_pay,
        EXISTS(SELECT 1 FROM payments p WHERE p.application_id = a.id
               AND p.status IN ('successful','force_approved')) AS has_verified_pay
    FROM applications a
)
SELECT
    count(*)                                                                              AS total_apps,
    count(*) FILTER (WHERE ps IN ('verified','paid','successful','force_approved') AND NOT has_pay)
                                                                                          AS reverse_orphans_verified_no_paymentrow,
    count(*) FILTER (WHERE has_verified_pay
                     AND (ps IS NULL OR ps NOT IN ('verified','paid','successful','force_approved')))
                                                                                          AS verified_payment_but_status_not_verified
FROM ap;

-- ---------------------------------------------------------------------------
-- Block D — Deprecated application payment column usage (preservation audit).
--           These columns are NOT touched by task 3.5.
-- ---------------------------------------------------------------------------
SELECT
    count(*) FILTER (WHERE payer_name IS NOT NULL)          AS c_payer_name,
    count(*) FILTER (WHERE payer_phone IS NOT NULL)         AS c_payer_phone,
    count(*) FILTER (WHERE momo_ref IS NOT NULL)            AS c_momo_ref,
    count(*) FILTER (WHERE pop_url IS NOT NULL)             AS c_pop_url,
    count(*) FILTER (WHERE paid_at IS NOT NULL)             AS c_paid_at,
    count(*) FILTER (WHERE payment_verified_at IS NOT NULL) AS c_payment_verified_at,
    count(*) FILTER (WHERE payment_status IS NOT NULL)      AS c_payment_status
FROM applications;

-- ---------------------------------------------------------------------------
-- Block E — Document duplicate inventory (one-current backfill target, R11.8).
-- ---------------------------------------------------------------------------
SELECT
    (SELECT count(*) FROM application_documents)                               AS total_docs,
    (SELECT count(*) FROM (
        SELECT application_id, document_type FROM application_documents
        GROUP BY application_id, document_type HAVING count(*) > 1) t)         AS dup_app_doctype_groups,
    (SELECT count(*) FROM application_documents WHERE application_id IS NULL)   AS docs_null_app;

SELECT document_type,
       count(*)      AS groups,
       sum(n)        AS total_rows_in_dups,
       sum(n - 1)    AS rows_to_supersede
FROM (
    SELECT application_id, document_type, count(*) AS n
    FROM application_documents
    GROUP BY application_id, document_type HAVING count(*) > 1
) g
GROUP BY document_type
ORDER BY groups DESC;

-- ---------------------------------------------------------------------------
-- Block F — Post-apply gate: after the forward scripts, every group has exactly
--           one current version and no un-quarantined orphan payment remains.
--           Both counts MUST be 0 (R11.8 + R15.9). Run AFTER 2026_07_19_03.
-- ---------------------------------------------------------------------------
SELECT
    (SELECT count(*) FROM (
        SELECT application_id, document_type FROM application_documents
        WHERE is_current GROUP BY application_id, document_type HAVING count(*) > 1) t)
                                                                               AS groups_with_multiple_current,
    (SELECT count(*) FROM payments
        WHERE application_id IS NULL AND application_quarantined = false)       AS unquarantined_orphan_payments;

-- Reversible inverse of 2026_11_22_02_fk_covering_indexes.sql (Spec B task 6.5).
-- Operator-run only (rollback files are excluded from the boot sweep). Like the
-- forward script it cannot run inside a transaction; apply it with autocommit.
-- Drops the five indexes in reverse creation order, then removes the ledger row
-- so the runner would re-apply the forward script.
DROP INDEX CONCURRENTLY IF EXISTS idx_tenant_staff_invitations_invited_by_id;
DROP INDEX CONCURRENTLY IF EXISTS idx_tenant_onboarding_created_by_id;
DROP INDEX CONCURRENTLY IF EXISTS idx_payment_fee_quotes_program_offering_id;
DROP INDEX CONCURRENTLY IF EXISTS idx_payment_fee_quotes_fee_schedule_id;
DROP INDEX CONCURRENTLY IF EXISTS idx_document_upload_stages_document_id;
DELETE FROM migration_history
WHERE migration_name = '2026_11_22_02_fk_covering_indexes.sql';

-- Spec B (platform-simplification-and-polish) task 6.5: a finding of the real
-- schema. Add a btree index on each of the five foreign-key columns that have
-- none, so the FK_Index_Invariant holds (every FK column leads some valid btree
-- index; production-schema-reconciliation R5.1).
--
-- Spec:     .kiro/specs/platform-simplification-and-polish/ task 6.5; design
--           section 7 point 7; Requirement 7.1
-- Evidence: `python manage.py check_schema_drift --check-fk-indexes` on the
--           baseline plus the scripts printed these five MISSING_FK_INDEX lines,
--           and tests/property/test_schema_reconciliation_invariants.py
--           ::test_fk_index_invariant_holds and three tests in
--           tests/unit/test_check_schema_drift_success_line.py failed on them.
--           The model-built test database hid them: tests/conftest.py created an
--           idx_<table>_<column> index for every FK column itself.
--
-- The five columns come from scripts whose tables Neon already held before the
-- scripts ran (CREATE TABLE IF NOT EXISTS skipped them), so the scripts' own
-- indexes were never the only source; see backend/scripts/BASELINE.md.
--
-- Additive and idempotent: CREATE INDEX IF NOT EXISTS. Plain, not CONCURRENTLY
-- (decided 2026-11-21 under the owner's full approval): the four tables are
-- small, so the runner applies this file in its one transaction together with
-- the migration_history row, and a failure leaves no half-built index behind.
-- A plain build blocks writes to each table while it runs; at the new server's
-- first boot it runs before traffic. `lock_timeout` makes the script give up
-- after 10 seconds instead of waiting behind another session. Names follow
-- idx_<table>_<column>, the convention of 2026_05_22_fk_index_backfill.sql,
-- 2026_06_25_01_multi_tenant_fk_index_backfill.sql and
-- 2026_07_20_01_tenant_onboarding.sql.
SET LOCAL lock_timeout = '10s';

CREATE INDEX IF NOT EXISTS idx_document_upload_stages_document_id
    ON document_upload_stages (document_id);
CREATE INDEX IF NOT EXISTS idx_payment_fee_quotes_fee_schedule_id
    ON payment_fee_quotes (fee_schedule_id);
CREATE INDEX IF NOT EXISTS idx_payment_fee_quotes_program_offering_id
    ON payment_fee_quotes (program_offering_id);
CREATE INDEX IF NOT EXISTS idx_tenant_onboarding_created_by_id
    ON tenant_onboarding (created_by_id);
CREATE INDEX IF NOT EXISTS idx_tenant_staff_invitations_invited_by_id
    ON tenant_staff_invitations (invited_by_id);

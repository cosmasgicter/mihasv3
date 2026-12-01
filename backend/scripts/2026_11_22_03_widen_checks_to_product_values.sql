-- Spec B (platform-simplification-and-polish) task 6.5: a finding of the real
-- schema. Two CHECK constraints in the Neon capture each refuse one value:
-- application_interviews.mode refuses 'virtual', which the product writes, and
-- program_fees.fee_type refuses 'late_application', which the late-submission
-- gate reads but no write path sends ('late_application' is reserved: fee-types
-- option B, decided 2026-11-29; header corrected by fixall F3.8). Each is
-- widened by exactly that value; nothing is narrowed and no row is changed.
-- Idempotent: a constraint that already allows the value is left alone, and a
-- database without the constraint is left alone.
--
-- Spec:     .kiro/specs/platform-simplification-and-polish/ task 6.5; design
--           section 7 point 7; Requirement 7.1
-- Evidence: backend/scripts/BASELINE.md section 5
--
-- 1. application_interviews.mode
--    The capture allows ('in_person', 'online', 'phone'). The product schedules
--    'virtual' interviews: apps/applications/interview_service.py VALID_MODES is
--    {'virtual', 'phone', 'in_person'}, and the admissions frontend offers and
--    labels 'virtual'. On this schema every virtual interview failed with
--    application_interviews_mode_check (tests/integration/test_student_journey_e2e.py,
--    tests/unit/test_review_workspace_9_4.py). 'online' stays allowed, because
--    rows written before the product used 'virtual' may hold it.
--
-- 2. program_fees.fee_type
--    The capture allows ('application', 'tuition'). The late-submission gate in
--    apps/applications/services.py reads the offering's fee_type
--    'late_application' row (product.md: late applications "may require a late
--    fee"). On this schema that row could not exist, so the gate could never run
--    (tests/unit/test_cross_tenant_capacity_canonical_id.py::TestLateFeeOffering).
--    The admin fee API still offers only 'application' and 'tuition'
--    (apps/documents/fee_admin_views.py FEE_TYPES); this script changes no API.
--
-- The new definitions keep the capture's own form (= ANY (ARRAY[...])), so a
-- schema manifest of a widened database differs from the capture only by the
-- added value.
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('application_interviews')
          AND conname = 'application_interviews_mode_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%''virtual''%'
    ) THEN
        ALTER TABLE application_interviews DROP CONSTRAINT application_interviews_mode_check;
        ALTER TABLE application_interviews ADD CONSTRAINT application_interviews_mode_check
            CHECK (mode = ANY (ARRAY['in_person'::text, 'online'::text, 'phone'::text, 'virtual'::text]));
    END IF;

    IF EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conrelid = to_regclass('program_fees')
          AND conname = 'program_fees_fee_type_check'
          AND pg_get_constraintdef(oid) NOT LIKE '%''late_application''%'
    ) THEN
        ALTER TABLE program_fees DROP CONSTRAINT program_fees_fee_type_check;
        ALTER TABLE program_fees ADD CONSTRAINT program_fees_fee_type_check
            CHECK ((fee_type)::text = ANY (ARRAY[
                ('application'::character varying)::text,
                ('tuition'::character varying)::text,
                ('late_application'::character varying)::text
            ]));
    END IF;
END $$;

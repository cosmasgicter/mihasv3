-- Task 3.3 — catalog/fee/grant/template/waitlist/capacity integrity constraints
-- READ-ONLY preflight / inventory probe.
--
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 3.3
-- Requirements: R5.6, R6.7, R7.4-R7.7, R15.5
-- Findings: TEN-08, DATA-02, DATA-03, DATA-05, DATA-06
--
-- This file is the duplicate/violation preflight the two forward scripts
-- (backend/scripts/2026_07_17_01_integrity_constraints_expand.sql and
--  backend/scripts/2026_07_17_02_communication_template_unique_switch.sql)
-- reference before any unique/scope/check constraint is added and before the
-- legacy global UNIQUE(template_key) is dropped. It lives under docs/, so it is
-- NOT swept by apply_sql_migrations.
--
-- Every statement is a pure SELECT (no mutation). Run it READ-ONLY against the
-- Neon default branch first (Neon-first per infrastructure.md); a non-zero
-- count on P1..P7 blocks the corresponding constraint until the offending rows
-- are remediated. P8 simply confirms the legacy global unique still exists so
-- script 02's DROP is meaningful.
--
-- Recorded results (Neon default branch br-floral-scene-aha2ybfd, read-only,
-- 2026-07 candidate commit bae29a28d) are in stage1-preflight.md: every P1..P7
-- returned 0 and P8 returned 1.

-- ---------------------------------------------------------------------------
-- Block A — violation counts (each MUST be 0 before the matching constraint;
-- GROUP BY treats NULL as equal, matching NULLS NOT DISTINCT semantics).
-- ---------------------------------------------------------------------------
WITH
-- P1: duplicate (program_id, intake_id) links -> uq_program_intakes_program_intake
p1 AS (
    SELECT count(*) c FROM (
        SELECT program_id, intake_id FROM program_intakes
        GROUP BY program_id, intake_id HAVING count(*) > 1
    ) x
),
-- P2: >1 active fee per (program_id, fee_type, residency) -> uq_program_fees_one_active
p2 AS (
    SELECT count(*) c FROM (
        SELECT program_id, fee_type, residency_category FROM program_fees
        WHERE is_active
        GROUP BY program_id, fee_type, residency_category HAVING count(*) > 1
    ) x
),
-- P3: access-grant scope/target integrity -> chk_access_grants_scope_target
--     + uq_access_grants_active_{institution,program,application}
p3_scope_out_of_set AS (
    SELECT count(*) c FROM access_grants
    WHERE scope_type NOT IN ('institution', 'program_offering', 'application')
),
p3_scope_target_mismatch AS (
    SELECT count(*) c FROM access_grants
    WHERE NOT (
        (scope_type = 'institution' AND institution_id IS NOT NULL)
        OR (scope_type = 'program_offering' AND program_id IS NOT NULL)
        OR (scope_type = 'application' AND application_id IS NOT NULL)
    )
),
p3_dup_institution AS (
    SELECT count(*) c FROM (
        SELECT user_id, institution_id FROM access_grants
        WHERE is_active AND scope_type = 'institution'
        GROUP BY user_id, institution_id HAVING count(*) > 1
    ) x
),
p3_dup_program AS (
    SELECT count(*) c FROM (
        SELECT user_id, program_id FROM access_grants
        WHERE is_active AND scope_type = 'program_offering'
        GROUP BY user_id, program_id HAVING count(*) > 1
    ) x
),
p3_dup_application AS (
    SELECT count(*) c FROM (
        SELECT user_id, application_id FROM access_grants
        WHERE is_active AND scope_type = 'application'
        GROUP BY user_id, application_id HAVING count(*) > 1
    ) x
),
-- P4: duplicate document-profile scope+version -> uq_doc_profiles_scope_version
p4 AS (
    SELECT count(*) c FROM (
        SELECT institution_id, document_type, program_id, canonical_program_id, intake_id, version
        FROM institution_document_profiles
        GROUP BY 1, 2, 3, 4, 5, 6 HAVING count(*) > 1
    ) x
),
-- P5: negative capacity/enrollment counters -> chk_*_capacity/enrollment_nonneg
p5 AS (
    SELECT count(*) c FROM (
        SELECT 1 FROM program_intakes WHERE max_capacity < 0 OR current_enrollment < 0
        UNION ALL
        SELECT 1 FROM intakes WHERE max_capacity < 0 OR current_enrollment < 0
    ) x
),
-- P6: communication-template tenant uniqueness -> uq_comm_templates_key_inst_version
--     + uq_comm_templates_one_active (both NULLS NOT DISTINCT)
p6_key_inst_version AS (
    SELECT count(*) c FROM (
        SELECT template_key, institution_id, version FROM communication_templates
        GROUP BY template_key, institution_id, version HAVING count(*) > 1
    ) x
),
p6_active_key_inst AS (
    SELECT count(*) c FROM (
        SELECT template_key, institution_id FROM communication_templates
        WHERE is_active
        GROUP BY template_key, institution_id HAVING count(*) > 1
    ) x
),
-- P7: duplicate canonical waitlist position -> uq_applications_waitlist_position
--     (partial: canonical ids present; legacy string-only rows are unconstrained)
p7 AS (
    SELECT count(*) c FROM (
        SELECT program_offering_id, intake_id, waitlist_position FROM applications
        WHERE waitlist_position IS NOT NULL
          AND program_offering_id IS NOT NULL
          AND intake_id IS NOT NULL
        GROUP BY program_offering_id, intake_id, waitlist_position HAVING count(*) > 1
    ) x
),
-- P8: legacy global UNIQUE(template_key) still present (script 02 drops it).
p8 AS (
    SELECT count(*) c FROM pg_constraint
    WHERE conname = 'communication_templates_template_key_key'
)
SELECT 'P1_dup_program_intake_pairs'                 AS check_id, (SELECT c FROM p1)  AS violations
UNION ALL SELECT 'P2_dup_active_fees',                          (SELECT c FROM p2)
UNION ALL SELECT 'P3_scope_type_out_of_set',                   (SELECT c FROM p3_scope_out_of_set)
UNION ALL SELECT 'P3_scope_target_mismatch',                   (SELECT c FROM p3_scope_target_mismatch)
UNION ALL SELECT 'P3_dup_active_institution_grant',            (SELECT c FROM p3_dup_institution)
UNION ALL SELECT 'P3_dup_active_program_grant',                (SELECT c FROM p3_dup_program)
UNION ALL SELECT 'P3_dup_active_application_grant',            (SELECT c FROM p3_dup_application)
UNION ALL SELECT 'P4_dup_doc_profile_versions',                (SELECT c FROM p4)
UNION ALL SELECT 'P5_negative_capacity_counters',              (SELECT c FROM p5)
UNION ALL SELECT 'P6_dup_template_key_inst_version',           (SELECT c FROM p6_key_inst_version)
UNION ALL SELECT 'P6_dup_active_template_key_inst',            (SELECT c FROM p6_active_key_inst)
UNION ALL SELECT 'P7_dup_canonical_waitlist_position',         (SELECT c FROM p7)
UNION ALL SELECT 'P8_legacy_global_template_key_unique_exists',(SELECT c FROM p8);

-- ---------------------------------------------------------------------------
-- Block B — row totals the preflight covered (context for the counts above).
-- ---------------------------------------------------------------------------
SELECT 'program_intakes'                AS tbl, count(*) AS rows FROM program_intakes
UNION ALL SELECT 'intakes',                       count(*) FROM intakes
UNION ALL SELECT 'program_fees',                  count(*) FROM program_fees
UNION ALL SELECT 'program_fees_active',           count(*) FROM program_fees WHERE is_active
UNION ALL SELECT 'access_grants',                 count(*) FROM access_grants
UNION ALL SELECT 'institution_document_profiles', count(*) FROM institution_document_profiles
UNION ALL SELECT 'communication_templates',       count(*) FROM communication_templates
UNION ALL SELECT 'applications',                  count(*) FROM applications
UNION ALL SELECT 'applications_with_waitlist_pos',count(*) FROM applications WHERE waitlist_position IS NOT NULL
ORDER BY 1;

-- ---------------------------------------------------------------------------
-- Block C — post-apply introspection (run against a DB that has the expand
-- script applied, e.g. the Neon rehearsal branch or CI Postgres). Proves each
-- named object exists with the intended predicate/definition.
-- ---------------------------------------------------------------------------
SELECT 'index' AS kind, i.indexname AS name, i.indexdef AS definition
FROM pg_indexes i
WHERE i.indexname IN (
    'uq_program_intakes_program_intake', 'uq_program_fees_one_active',
    'uq_access_grants_active_institution', 'uq_access_grants_active_program',
    'uq_access_grants_active_application', 'uq_doc_profiles_scope_version',
    'uq_comm_templates_key_inst_version', 'uq_comm_templates_one_active',
    'uq_applications_waitlist_position'
)
UNION ALL
SELECT 'check' AS kind, c.conname AS name, pg_get_constraintdef(c.oid) AS definition
FROM pg_constraint c
WHERE c.conname IN (
    'chk_program_intakes_capacity_nonneg', 'chk_program_intakes_enrollment_nonneg',
    'chk_intakes_capacity_nonneg', 'chk_intakes_enrollment_nonneg',
    'chk_access_grants_scope_target'
)
UNION ALL
SELECT 'pair_unique' AS kind, c.conname, pg_get_constraintdef(c.oid)
FROM pg_constraint c
WHERE c.conrelid = 'program_intakes'::regclass AND c.contype = 'u'
ORDER BY kind, name;

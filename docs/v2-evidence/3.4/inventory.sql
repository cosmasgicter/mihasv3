-- Task 3.4 — validate every tenant foreign key: READ-ONLY preflight + post-apply
-- introspection.
--
-- Spec:         .kiro/specs/admissions-v2-canonical-rebuild/ task 3.4
-- Requirements: R15.3-R15.4, R18.7 | Findings: DATA-07
-- Design:       15.1 (schema verifier: unvalidated FKs are failures),
--               15.2 step 6 (switch + enforce validated constraints online),
--               19 risk "Constraint creation blocks production" (NOT VALID then
--               VALIDATE, bounded locks).
--
-- SAFE TO RUN ANYTIME: every statement is SELECT-only. This file lives under
-- docs/ (NOT backend/scripts/), so apply_sql_migrations never sweeps it. Run it
-- against any environment (Neon default branch, Neon rehearsal branch,
-- self-hosted production read-only) to prove the tenant-FK validation state.
--
-- The forward migration that actually validates is
-- backend/scripts/2026_07_18_01_tenant_fk_validate.sql. Task 3.2's
-- 2026_07_16_03_canonical_assignment_validate.sql owns the 4 applications
-- canonical FKs; this task owns the other 24 tenant FKs.

-- ===========================================================================
-- BLOCK A — any NOT VALID foreign key anywhere (release-gate signal).
-- Expect ZERO after 2026_07_18_01 (and 2026_07_16_03) have been applied.
-- A non-empty result is the R15.4 blocker ("a remaining NOT VALID tenant
-- constraint SHALL block V2").
-- ===========================================================================
SELECT con.conrelid::regclass::text AS table_name,
       con.conname                  AS constraint_name,
       con.convalidated             AS validated,
       pg_get_constraintdef(con.oid) AS definition
FROM pg_constraint con
JOIN pg_class rel     ON rel.oid = con.conrelid
JOIN pg_namespace n   ON n.oid = rel.relnamespace
WHERE con.contype = 'f'
  AND con.convalidated = false
  AND n.nspname = current_schema()
ORDER BY 1, 2;

-- ===========================================================================
-- BLOCK B — presence + validation state of the 24 June-named tenant FKs this
-- task owns. On a DB built by apply_sql_migrations (self-hosted production),
-- these exist and must all be validated=true after the migration. On a
-- Django-built DB (Neon authoring branch) they are absent and the equivalent
-- FKs exist validated under Django-generated names — either way, zero remain
-- NOT VALID.
-- ===========================================================================
WITH expected(name) AS (VALUES
    ('programs_canonical_program_id_fk'),
    ('institution_assets_institution_id_fk'),
    ('institution_assets_created_by_id_fk'),
    ('institution_templates_institution_id_fk'),
    ('institution_templates_created_by_id_fk'),
    ('required_documents_institution_id_fk'),
    ('required_documents_program_id_fk'),
    ('required_documents_canonical_program_id_fk'),
    ('institution_domains_institution_id_fk'),
    ('institution_domains_created_by_id_fk'),
    ('institution_domains_approved_by_id_fk'),
    ('memberships_user_id_fk'),
    ('memberships_institution_id_fk'),
    ('memberships_created_by_id_fk'),
    ('access_grants_user_id_fk'),
    ('access_grants_institution_id_fk'),
    ('access_grants_program_id_fk'),
    ('access_grants_application_id_fk'),
    ('access_grants_created_by_id_fk'),
    ('fk_doc_profiles_institution'),
    ('fk_doc_profiles_program'),
    ('fk_doc_profiles_canonical_program'),
    ('fk_doc_profiles_intake'),
    ('fk_comm_templates_institution')
)
SELECT e.name                          AS expected_fk,
       (con.conname IS NOT NULL)       AS present,
       con.convalidated                AS validated,
       con.conrelid::regclass::text    AS table_name
FROM expected e
LEFT JOIN pg_constraint con
       ON con.conname = e.name AND con.contype = 'f'
ORDER BY present DESC, e.name;

-- ===========================================================================
-- BLOCK C — ORPHAN PREFLIGHT (R15.4 "validated after an orphan remediation
-- preflight"). For each of the 24 tenant FK relationships, count child rows
-- whose non-null FK column has no matching parent. Any non-zero count must be
-- deterministically repaired or quarantined into the task-3.2 exception ledger
-- (canonical_assignment_exceptions) BEFORE validating; VALIDATE fails closed on
-- an orphan (aborts the transaction) rather than marking a broken constraint
-- valid. Expect ALL ZERO.
-- ===========================================================================
SELECT fk, orphans FROM (
  SELECT 1 ord, 'programs.canonical_program_id->canonical_programs' fk, count(*) orphans FROM programs c WHERE c.canonical_program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM canonical_programs p WHERE p.id=c.canonical_program_id)
  UNION ALL SELECT 2, 'institution_assets.institution_id->institutions', count(*) FROM institution_assets c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 3, 'institution_assets.created_by_id->profiles', count(*) FROM institution_assets c WHERE c.created_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.created_by_id)
  UNION ALL SELECT 4, 'institution_document_templates.institution_id->institutions', count(*) FROM institution_document_templates c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 5, 'institution_document_templates.created_by_id->profiles', count(*) FROM institution_document_templates c WHERE c.created_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.created_by_id)
  UNION ALL SELECT 6, 'institution_required_documents.institution_id->institutions', count(*) FROM institution_required_documents c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 7, 'institution_required_documents.program_id->programs', count(*) FROM institution_required_documents c WHERE c.program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.id=c.program_id)
  UNION ALL SELECT 8, 'institution_required_documents.canonical_program_id->canonical_programs', count(*) FROM institution_required_documents c WHERE c.canonical_program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM canonical_programs p WHERE p.id=c.canonical_program_id)
  UNION ALL SELECT 9, 'institution_domains.institution_id->institutions', count(*) FROM institution_domains c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 10, 'institution_domains.created_by_id->profiles', count(*) FROM institution_domains c WHERE c.created_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.created_by_id)
  UNION ALL SELECT 11, 'institution_domains.approved_by_id->profiles', count(*) FROM institution_domains c WHERE c.approved_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.approved_by_id)
  UNION ALL SELECT 12, 'user_institution_memberships.user_id->profiles', count(*) FROM user_institution_memberships c WHERE c.user_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.user_id)
  UNION ALL SELECT 13, 'user_institution_memberships.institution_id->institutions', count(*) FROM user_institution_memberships c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 14, 'user_institution_memberships.created_by_id->profiles', count(*) FROM user_institution_memberships c WHERE c.created_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.created_by_id)
  UNION ALL SELECT 15, 'access_grants.user_id->profiles', count(*) FROM access_grants c WHERE c.user_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.user_id)
  UNION ALL SELECT 16, 'access_grants.institution_id->institutions', count(*) FROM access_grants c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 17, 'access_grants.program_id->programs', count(*) FROM access_grants c WHERE c.program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.id=c.program_id)
  UNION ALL SELECT 18, 'access_grants.application_id->applications', count(*) FROM access_grants c WHERE c.application_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM applications p WHERE p.id=c.application_id)
  UNION ALL SELECT 19, 'access_grants.created_by_id->profiles', count(*) FROM access_grants c WHERE c.created_by_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM profiles p WHERE p.id=c.created_by_id)
  UNION ALL SELECT 20, 'institution_document_profiles.institution_id->institutions', count(*) FROM institution_document_profiles c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
  UNION ALL SELECT 21, 'institution_document_profiles.program_id->programs', count(*) FROM institution_document_profiles c WHERE c.program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.id=c.program_id)
  UNION ALL SELECT 22, 'institution_document_profiles.canonical_program_id->canonical_programs', count(*) FROM institution_document_profiles c WHERE c.canonical_program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM canonical_programs p WHERE p.id=c.canonical_program_id)
  UNION ALL SELECT 23, 'institution_document_profiles.intake_id->intakes', count(*) FROM institution_document_profiles c WHERE c.intake_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM intakes p WHERE p.id=c.intake_id)
  UNION ALL SELECT 24, 'communication_templates.institution_id->institutions', count(*) FROM communication_templates c WHERE c.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions p WHERE p.id=c.institution_id)
) q ORDER BY ord;

-- ===========================================================================
-- BLOCK D — tenant-table row counts (context for the orphan result).
-- ===========================================================================
SELECT 'programs' t, count(*) n FROM programs
UNION ALL SELECT 'applications', count(*) FROM applications
UNION ALL SELECT 'institution_assets', count(*) FROM institution_assets
UNION ALL SELECT 'institution_document_templates', count(*) FROM institution_document_templates
UNION ALL SELECT 'institution_required_documents', count(*) FROM institution_required_documents
UNION ALL SELECT 'institution_domains', count(*) FROM institution_domains
UNION ALL SELECT 'user_institution_memberships', count(*) FROM user_institution_memberships
UNION ALL SELECT 'access_grants', count(*) FROM access_grants
UNION ALL SELECT 'institution_document_profiles', count(*) FROM institution_document_profiles
UNION ALL SELECT 'communication_templates', count(*) FROM communication_templates
UNION ALL SELECT 'canonical_programs', count(*) FROM canonical_programs
UNION ALL SELECT 'institutions', count(*) FROM institutions
UNION ALL SELECT 'intakes', count(*) FROM intakes
UNION ALL SELECT 'profiles', count(*) FROM profiles
ORDER BY t;

-- ===========================================================================
-- BLOCK E — summary gate: count of NOT VALID tenant FKs across ALL tenant
-- tables (June-named or Django-named). This is the single number the task-3.1
-- verifier turns into unvalidated_foreign_key failures. MUST be 0 for release.
-- ===========================================================================
SELECT count(*) AS not_valid_tenant_fks
FROM pg_constraint con
JOIN pg_class rel   ON rel.oid = con.conrelid
JOIN pg_namespace n ON n.oid = rel.relnamespace
WHERE con.contype = 'f'
  AND con.convalidated = false
  AND n.nspname = current_schema()
  AND rel.relname IN (
      'programs','applications','institution_assets','institution_document_templates',
      'institution_required_documents','institution_domains','user_institution_memberships',
      'access_grants','institution_document_profiles','communication_templates'
  );

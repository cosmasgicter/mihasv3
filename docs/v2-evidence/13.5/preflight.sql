-- ===========================================================================
-- Task 13.5 - CANARY PRE-FLIGHT (go/no-go), READ-ONLY
-- ===========================================================================
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 13.5
-- Requirements: R17, R18.5-R18.7
--
-- WHAT THIS FILE IS FOR
-- The questions that must be answered BEFORE a canary is authorised, on the
-- database the canary will actually run against. Every statement is a SELECT:
-- no DDL, no DML, no locks beyond a catalogue/heap read. Safe on the
-- production Postgres at any time.
--
--   Production (EC2 box):
--     cd ~/mihas && docker compose -f docker-compose.prod.yml exec -T postgres \
--       bash -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--       < docs/v2-evidence/13.5/preflight.sql
--   Neon (authoring / rehearsal branch, read-only):
--     psql "$DSN" -f docs/v2-evidence/13.5/preflight.sql
--
-- WHAT THIS FILE DELIBERATELY DOES NOT CONTAIN
-- The nineteen gates already written for this release are REUSED, not
-- restated. Run them alongside, in this order:
--
--   docs/v2-evidence/13.2/invariants.sql   gates 1-9   (data integrity, isolation)
--   docs/v2-evidence/13.4/invariants.sql   gates 10-19 (migration, restore)
--   docs/v2-evidence/12.3/invariants.sql   gates 0-4   (legacy-column cohort)
--   THIS FILE                              gates 20-25 (canary go/no-go only)
--
-- Gates below are numbered from 20 so all four files compose without
-- collision. Each gate prints its own verdict column.
-- ===========================================================================

\pset pager off

-- ---------------------------------------------------------------------------
-- Gate 20 - snapshot-column ceilings: the drift class the boot gate SKIPS
--
-- `manage.py check_schema_drift` states, in its own docstring, under "What it
-- does NOT check (intentionally)":
--
--     * Type compatibility (VARCHAR vs TEXT etc.): not a 500 risk in
--       practice - Postgres auto-coerces most compatible types.
--
-- That holds for a column WIDER than the model. It is false for a column
-- NARROWER than the model: Django sends the full value and Postgres raises
-- `DataError: value too long for type character varying(N)`, which surfaces as
-- an unhandled HTTP 500. The column exists, so the boot gate passes.
--
-- GATE-13.3-13 is one instance of this (applications.intake). Measured on the
-- restored production-lineage snapshot v2_snap_13_4, there are THREE, all on
-- `applications`, all varchar(50) against a source column of varchar(255):
-- intake, program, institution. On the fresh-from-empty release schema there
-- are none - so this is inherited history, not a defect in the scripts.
--
-- This gate reports both halves:
--   (a) the snapshot column's width against its canonical source column, and
--   (b) whether any row ALREADY in the catalogue exceeds that width - i.e.
--       whether the 500 is latent or already reachable by a real student.
--
-- GATE: rows_exceeding_ceiling = 0 on every line, AND (for a database the V2
-- code will serve) snapshot_width >= 100 for intake / 255 for program and
-- institution. A non-zero `rows_exceeding_ceiling` is a BLOCKING no-go: every
-- application create against that catalogue row 500s.
-- ---------------------------------------------------------------------------
WITH widths AS (
  SELECT table_name, column_name, character_maximum_length AS w
  FROM information_schema.columns
  WHERE table_schema = current_schema()
    AND (table_name, column_name) IN (
      ('applications','intake'), ('applications','program'),
      ('applications','institution'),
      ('intakes','name'), ('programs','name'), ('institutions','name')
    )
), pairs AS (
  SELECT 'applications.intake'      AS snapshot_column,
         'intakes.name'             AS source_column,
         (SELECT w FROM widths WHERE table_name='applications' AND column_name='intake')      AS snapshot_width,
         (SELECT w FROM widths WHERE table_name='intakes'      AND column_name='name')        AS source_width,
         (SELECT count(*) FROM intakes
           WHERE length(name) > (SELECT w FROM widths WHERE table_name='applications' AND column_name='intake')) AS rows_exceeding_ceiling,
         (SELECT coalesce(max(length(name)), 0) FROM intakes)                                 AS longest_source_value
  UNION ALL
  SELECT 'applications.program', 'programs.name',
         (SELECT w FROM widths WHERE table_name='applications' AND column_name='program'),
         (SELECT w FROM widths WHERE table_name='programs' AND column_name='name'),
         (SELECT count(*) FROM programs
           WHERE length(name) > (SELECT w FROM widths WHERE table_name='applications' AND column_name='program')),
         (SELECT coalesce(max(length(name)), 0) FROM programs)
  UNION ALL
  SELECT 'applications.institution', 'institutions.name',
         (SELECT w FROM widths WHERE table_name='applications' AND column_name='institution'),
         (SELECT w FROM widths WHERE table_name='institutions' AND column_name='name'),
         (SELECT count(*) FROM institutions
           WHERE length(name) > (SELECT w FROM widths WHERE table_name='applications' AND column_name='institution')),
         (SELECT coalesce(max(length(name)), 0) FROM institutions)
)
SELECT
  'gate20 snapshot column ceiling' AS gate,
  snapshot_column, source_column, snapshot_width, source_width,
  longest_source_value, rows_exceeding_ceiling,
  CASE
    WHEN rows_exceeding_ceiling > 0
      THEN 'FAIL - every application create against those rows returns HTTP 500'
    WHEN snapshot_width < source_width
      THEN 'WARN - latent: a legal name longer than the ceiling will 500 (GATE-13.3-13)'
    ELSE 'PASS' END AS verdict
FROM pairs
ORDER BY snapshot_column;

-- The offending catalogue rows, so the operator can shorten a name rather than
-- hunt for it. Names only - no applicant data.
SELECT 'gate20 detail: intakes' AS gate, id, length(name) AS name_length, left(name, 60) || '...' AS name_head
FROM intakes
WHERE length(name) > (SELECT character_maximum_length FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name='applications' AND column_name='intake')
ORDER BY length(name) DESC;

SELECT 'gate20 detail: programs' AS gate, id, length(name) AS name_length, left(name, 60) || '...' AS name_head
FROM programs
WHERE length(name) > (SELECT character_maximum_length FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name='applications' AND column_name='program')
ORDER BY length(name) DESC;

SELECT 'gate20 detail: institutions' AS gate, id, length(name) AS name_length, left(name, 60) || '...' AS name_head
FROM institutions
WHERE length(name) > (SELECT character_maximum_length FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name='applications' AND column_name='institution')
ORDER BY length(name) DESC;

-- ---------------------------------------------------------------------------
-- Gate 21 - is GATE-13.2-01 live on this database, or dormant?
--
-- The staff application read resolves the intake by DISPLAY NAME, so it
-- publishes the other tenant's capacity when two tenants share an intake name
-- (13.2 §3.6). The defect is in the code either way; whether it LEAKS depends
-- entirely on the data. This gate is the discriminator, and it is the reason
-- the finding can be monitored through a canary rather than blocking it.
--
-- GATE: colliding_intake_names = 0 AND colliding_offering_names = 0 means the
-- leak is DORMANT on this database - the wrong row cannot be selected because
-- there is no second row with that name. Non-zero is a BLOCKING no-go while
-- the fix is unshipped.
-- ---------------------------------------------------------------------------
SELECT
  'gate21 name-collision exposure' AS gate,
  (SELECT count(*) FROM (
      SELECT i.name FROM intakes i
      JOIN program_intakes pi ON pi.intake_id = i.id
      JOIN programs p ON p.id = pi.program_id
      WHERE p.institution_id IS NOT NULL
      GROUP BY i.name HAVING count(DISTINCT p.institution_id) > 1) d)   AS colliding_intake_names,
  (SELECT count(*) FROM (
      SELECT p.name FROM programs p
      WHERE p.institution_id IS NOT NULL
      GROUP BY p.name HAVING count(DISTINCT p.institution_id) > 1) d)   AS colliding_offering_names,
  (SELECT count(*) FROM institutions WHERE is_active)                    AS active_institutions,
  CASE WHEN (SELECT count(*) FROM (
               SELECT i.name FROM intakes i
               JOIN program_intakes pi ON pi.intake_id = i.id
               JOIN programs p ON p.id = pi.program_id
               WHERE p.institution_id IS NOT NULL
               GROUP BY i.name HAVING count(DISTINCT p.institution_id) > 1) d) = 0
        AND (SELECT count(*) FROM (
               SELECT p.name FROM programs p
               WHERE p.institution_id IS NOT NULL
               GROUP BY p.name HAVING count(DISTINCT p.institution_id) > 1) d) = 0
       THEN 'PASS - GATE-13.2-01 is dormant here (no shared name to cross to)'
       ELSE 'FAIL - GATE-13.2-01 is LIVE: a staff read can publish the other tenant''s capacity'
  END AS verdict;

-- ---------------------------------------------------------------------------
-- Gate 22 - GATE-13.4-02: can this database be brought forward at all?
--
-- 13.4 §8.3: a restored production-lineage snapshot fails the boot gate, and
-- the documented remedy (`apply_sql_migrations`) fails at 2026_06_08_01
-- because `canonical_programs.id` has no default and the script's INSERT
-- supplies none. Two independent facts decide whether that deadlock applies to
-- THIS database, and both are catalogue reads.
--
-- GATE: id_default_present = true, OR june_migration_recorded = true (the
-- script has already run, so it will not be attempted again). Both false is
-- the deadlock: the sweep will fail here.
-- ---------------------------------------------------------------------------
SELECT
  'gate22 forward-migration prerequisite' AS gate,
  EXISTS (SELECT 1 FROM information_schema.columns
           WHERE table_schema = current_schema()
             AND table_name = 'canonical_programs'
             AND column_default IS NOT NULL
             AND column_name = 'id')                                    AS id_default_present,
  (SELECT count(*) FROM canonical_programs)                             AS canonical_program_rows,
  EXISTS (SELECT 1 FROM migration_history
           WHERE migration_name LIKE '2026_06_08_01%')                  AS june_migration_recorded,
  (SELECT count(*) FROM migration_history)                              AS migrations_recorded,
  CASE
    WHEN EXISTS (SELECT 1 FROM migration_history
                  WHERE migration_name LIKE '2026_06_08_01%')
      THEN 'PASS - the June script is already recorded; the sweep will not retry it'
    WHEN EXISTS (SELECT 1 FROM information_schema.columns
                  WHERE table_schema = current_schema()
                    AND table_name = 'canonical_programs'
                    AND column_default IS NOT NULL AND column_name = 'id')
      THEN 'PASS - canonical_programs.id can generate a value'
    ELSE 'FAIL - GATE-13.4-02: apply_sql_migrations will abort at 2026_06_08_01 here'
  END AS verdict;

-- ---------------------------------------------------------------------------
-- Gate 23 - what a host-scoped canary would actually resolve
--
-- `InstitutionContextService.resolve` binds a tenant ONLY when exactly one
-- InstitutionDomain with status='active', is_active=true, on an active
-- institution matches the request host. Everything else is the Neutral
-- Beanola context. This gate is the inventory: which hostnames resolve a
-- tenant today, and which are configured but will not.
--
-- This is CONTEXT, not a verdict - it is how the canary tenant is chosen.
-- Read it together with §2 of the README: the production edge (Caddy) serves
-- exactly three fixed hostnames, so a hostname listed here still does not
-- reach the platform unless Caddy has a site block for it.
-- ---------------------------------------------------------------------------
SELECT
  'gate23 resolvable host inventory' AS gate,
  count(*)                                                              AS domain_rows,
  count(*) FILTER (WHERE d.status = 'active' AND d.is_active)            AS marked_active,
  count(*) FILTER (WHERE d.status = 'active' AND d.is_active
                     AND i.is_active)                                   AS resolves_a_tenant,
  count(*) FILTER (WHERE d.status <> 'active')                           AS not_yet_active,
  count(DISTINCT d.institution_id)                                       AS institutions_with_a_domain
FROM institution_domains d
LEFT JOIN institutions i ON i.id = d.institution_id;

SELECT 'gate23 detail' AS gate,
       lower(d.hostname) AS hostname, i.code AS institution_code,
       d.status, d.is_active, i.is_active AS institution_active,
       CASE WHEN d.status = 'active' AND d.is_active AND i.is_active
            THEN 'resolves this tenant'
            ELSE 'neutral Beanola context' END AS resolution
FROM institution_domains d
LEFT JOIN institutions i ON i.id = d.institution_id
ORDER BY hostname;

-- ---------------------------------------------------------------------------
-- Gate 24 - the real canary lever: which tenant can receive a new application
--
-- On a single-Compose-project single host there is no traffic split; code and
-- schema are deployed for everyone at once (README §2). The only blast-radius
-- lever the platform actually has is TENANT ACTIVATION: which institution's
-- offerings have an open intake that will accept a new application.
--
-- This gate is what "canary tenant" means operationally, and what
-- "broaden activation" means afterwards.
--
-- CONTEXT, not a verdict. A canary is well-formed when exactly ONE
-- institution has open_intakes > 0.
-- ---------------------------------------------------------------------------
SELECT
  'gate24 open-intake exposure by tenant' AS gate,
  coalesce(i.code, '(no institution)')                                  AS institution_code,
  i.is_active                                                            AS institution_active,
  count(DISTINCT p.id)                                                   AS offerings,
  count(DISTINCT pi.intake_id) FILTER (
    WHERE ik.is_active AND (ik.application_deadline IS NULL
                            OR ik.application_deadline >= current_date))  AS open_intakes,
  count(DISTINCT a.id) FILTER (WHERE a.status = 'draft')                 AS drafts_in_flight,
  count(DISTINCT a.id) FILTER (WHERE a.status <> 'draft')                AS submitted_or_beyond
FROM programs p
LEFT JOIN institutions i    ON i.id = p.institution_id
LEFT JOIN program_intakes pi ON pi.program_id = p.id
LEFT JOIN intakes ik        ON ik.id = pi.intake_id
LEFT JOIN applications a    ON a.program_offering_id = p.id
GROUP BY i.code, i.is_active
ORDER BY institution_code;

-- ---------------------------------------------------------------------------
-- Gate 25 - deployment fingerprint, so a pre-flight result can be attributed
-- ---------------------------------------------------------------------------
SELECT
  'gate25 fingerprint' AS gate,
  current_database()                                                    AS database,
  current_setting('server_version')                                     AS server_version,
  (SELECT count(*) FROM information_schema.tables
    WHERE table_schema = current_schema() AND table_type = 'BASE TABLE') AS base_tables,
  (SELECT count(*) FROM migration_history)                              AS migrations_recorded,
  (SELECT count(*) FROM institutions)                                   AS institutions,
  (SELECT count(*) FROM applications)                                   AS applications,
  (SELECT count(*) FROM payments)                                       AS payments,
  now()                                                                 AS measured_at;

-- ===========================================================================
-- End. Six gates (20-25), all read-only. Run 13.2's 1-9, 13.4's 10-19 and
-- 12.3's 0-4 alongside; no file repeats another.
-- ===========================================================================

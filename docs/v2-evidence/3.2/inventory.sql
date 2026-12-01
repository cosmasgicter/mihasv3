-- Admissions V2 — task 3.2 canonical assignment inventory / invariant SQL.
--
-- READ-ONLY. This file is evidence + a reusable probe; it is NOT swept by
-- apply_sql_migrations (it lives under docs/, not backend/scripts/). Run each
-- labelled block against the authoring DB (Neon branch) or a local rehearsal DB
-- to capture the before/after invariant counts.
--
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 3.2
-- Requirements: R7.1-R7.2, R15.3-R15.7 | Findings: DATA-01/02/07/10, STU-01
--
--   psql "$DSN" -f docs/v2-evidence/3.2/inventory.sql

\echo == I1: null canonical-id counts (per column + any + non-draft) ==
SELECT
    (SELECT count(*) FROM applications) AS total_apps,
    count(*) FILTER (WHERE institution_id IS NULL)      AS null_institution_id,
    count(*) FILTER (WHERE program_id IS NULL)          AS null_canonical_program_id,
    count(*) FILTER (WHERE program_offering_id IS NULL) AS null_offering_id,
    count(*) FILTER (WHERE intake_id IS NULL)           AS null_intake_id,
    count(*) FILTER (WHERE institution_id IS NULL OR program_id IS NULL
                        OR program_offering_id IS NULL OR intake_id IS NULL) AS missing_any_canonical,
    count(*) FILTER (WHERE status <> 'draft'
                        AND (institution_id IS NULL OR program_id IS NULL
                             OR program_offering_id IS NULL OR intake_id IS NULL)) AS nondraft_missing_any
FROM applications;

\echo == I2: dangling canonical FKs (non-null id with no target row) ==
SELECT
    count(*) FILTER (WHERE institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions i WHERE i.id = a.institution_id)) AS dangling_institution,
    count(*) FILTER (WHERE program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM canonical_programs c WHERE c.id = a.program_id)) AS dangling_canonical,
    count(*) FILTER (WHERE program_offering_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.id = a.program_offering_id)) AS dangling_offering,
    count(*) FILTER (WHERE intake_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM intakes t WHERE t.id = a.intake_id)) AS dangling_intake
FROM applications a;

\echo == I3: snapshot mismatches (display string vs referenced canonical row) ==
SELECT
    count(*) FILTER (WHERE a.institution_id IS NOT NULL AND i.id IS NOT NULL
                        AND lower(a.institution) <> lower(i.name) AND lower(a.institution) <> lower(i.code)) AS institution_snapshot_mismatch,
    count(*) FILTER (WHERE a.program_offering_id IS NOT NULL AND p.id IS NOT NULL
                        AND lower(a.program) <> lower(p.name)) AS offering_snapshot_mismatch,
    count(*) FILTER (WHERE a.intake_id IS NOT NULL AND t.id IS NOT NULL
                        AND lower(a.intake) <> lower(t.name)) AS intake_snapshot_mismatch
FROM applications a
LEFT JOIN institutions i ON i.id = a.institution_id
LEFT JOIN programs p     ON p.id = a.program_offering_id
LEFT JOIN intakes t      ON t.id = a.intake_id;

\echo == I4: deterministic resolution classification (uniquely resolvable / no match / ambiguous) ==
WITH res AS (
    SELECT a.id,
        (SELECT count(*) FROM institutions i
           WHERE lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution)) AS inst_c,
        (SELECT count(*) FROM programs p JOIN institutions i ON p.institution_id = i.id
           WHERE (lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution))
             AND lower(p.name) = lower(a.program)) AS off_c,
        (SELECT count(*) FROM programs p JOIN institutions i ON p.institution_id = i.id
           WHERE (lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution))
             AND lower(p.name) = lower(a.program) AND p.canonical_program_id IS NOT NULL) AS off_canon_c,
        (SELECT count(*) FROM intakes t WHERE lower(t.name) = lower(a.intake)) AS int_c
    FROM applications a
)
SELECT count(*) AS total,
       count(*) FILTER (WHERE inst_c = 1 AND off_c = 1 AND int_c = 1 AND off_canon_c = 1) AS uniquely_resolvable,
       count(*) FILTER (WHERE off_c = 1 AND int_c = 1 AND off_canon_c = 0)               AS offering_missing_canonical,
       count(*) FILTER (WHERE off_c = 0 OR int_c = 0)                                    AS no_match,
       count(*) FILTER (WHERE off_c > 1 OR int_c > 1 OR inst_c > 1)                      AS ambiguous
FROM res;

\echo == I5: same-name cross-tenant collisions (structural cause of ambiguity) ==
SELECT
    (SELECT count(*) FROM (SELECT lower(name) n FROM institutions GROUP BY lower(name) HAVING count(*) > 1) x) AS institution_name_collisions,
    (SELECT count(*) FROM (SELECT lower(p.name) n FROM programs p GROUP BY lower(p.name) HAVING count(DISTINCT p.institution_id) > 1) x) AS offering_name_cross_tenant_collisions,
    (SELECT count(*) FROM (SELECT lower(name) n FROM intakes GROUP BY lower(name) HAVING count(*) > 1) x) AS intake_name_collisions;

\echo == I5b: legacy display-string distribution + per-tuple candidate counts (bounded sample) ==
-- Tiny GROUP BY sample (LIMIT 25) — never a full row dump. Documents the concrete
-- legacy (institution, program, intake) strings and, per tuple, how many
-- institution / offering / intake rows each resolves to under the deterministic
-- resolver. Reading the candidate columns:
--   * offering_candidates > 1 OR intake_candidates > 1  => structural ambiguity
--     (row is quarantined 'ambiguous_*', never force-resolved);
--   * offering_candidates = 0 OR intake_candidates = 0  => no match
--     (quarantined 'no_*_match');
--   * offering_with_canonical = 0                        => resolvable to an
--     offering, but that offering has no canonical_program_id yet, so the row is
--     quarantined 'offering_missing_canonical' (fix is task 5.1 catalog seeding).
SELECT a.institution, a.program, a.intake, count(*) AS n,
       (SELECT count(*) FROM institutions i
          WHERE lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution)) AS inst_candidates,
       (SELECT count(*) FROM programs p JOIN institutions i ON p.institution_id = i.id
          WHERE (lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution))
            AND lower(p.name) = lower(a.program)) AS offering_candidates,
       (SELECT count(*) FROM programs p JOIN institutions i ON p.institution_id = i.id
          WHERE (lower(i.name) = lower(a.institution) OR lower(i.code) = lower(a.institution))
            AND lower(p.name) = lower(a.program) AND p.canonical_program_id IS NOT NULL) AS offering_with_canonical,
       (SELECT count(*) FROM intakes t WHERE lower(t.name) = lower(a.intake)) AS intake_candidates
FROM applications a
GROUP BY a.institution, a.program, a.intake
ORDER BY n DESC
LIMIT 25;

\echo == I6: canonical catalog state (dependency for canonical_program_id backfill) ==
SELECT
    (SELECT count(*) FROM canonical_programs) AS canonical_programs,
    (SELECT count(*) FROM programs) AS offerings,
    (SELECT count(*) FROM programs WHERE canonical_program_id IS NULL) AS offerings_without_canonical,
    (SELECT count(*) FROM institutions) AS institutions,
    (SELECT count(*) FROM intakes) AS intakes;

\echo == I7: exception ledger summary (only meaningful AFTER expand+backfill) ==
SELECT reason_code, count(*) AS n, count(*) FILTER (WHERE resolved) AS resolved
FROM canonical_assignment_exceptions
GROUP BY reason_code ORDER BY reason_code;

\echo == I8: POST-STATE GATE — every count below MUST be 0 ==
SELECT
    (SELECT count(*) FROM applications
       WHERE status <> 'draft' AND assignment_quarantined = false
         AND (institution_id IS NULL OR program_id IS NULL
              OR program_offering_id IS NULL OR intake_id IS NULL)) AS nondraft_nonquarantined_missing,
    (SELECT count(*) FROM applications a
       WHERE (a.institution_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM institutions i WHERE i.id = a.institution_id))
          OR (a.program_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM canonical_programs c WHERE c.id = a.program_id))
          OR (a.program_offering_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM programs p WHERE p.id = a.program_offering_id))
          OR (a.intake_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM intakes t WHERE t.id = a.intake_id))) AS dangling,
    (SELECT count(*) FROM applications a
       WHERE a.assignment_quarantined = true
         AND NOT EXISTS (SELECT 1 FROM canonical_assignment_exceptions e
                         WHERE e.application_id = a.id AND e.resolved = false)) AS quarantined_without_ledger;

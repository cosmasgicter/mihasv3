-- Two-tenant isolation invariants — READ-ONLY.
--
-- Spec: .kiro/specs/admissions-v2-canonical-rebuild/ task 13.2
-- Requirements: R18 (R18.4 in particular — "the gate SHALL assert there are no
--   ... orphan records, cross-tenant leaks, canonical/snapshot mismatches, or
--   unprocessed outbox/payment/domain/document events").
-- Steering: .kiro/steering/enterprise-tenancy.md — scope before lookup, masked
--   404, fail-closed domain resolution, canonical IDs are the sole authority.
-- Shape follows: docs/v2-evidence/12.3/invariants.sql (read-only SQL, the gate
--   stated per query). Prior art for the queries: 3.2 / 3.3 / 5.3.
--
-- WHAT THIS FILE IS
-- -----------------
-- The database half of task 13.2's evidence. The browser matrices prove the API
-- refuses a cross-tenant read; this proves the *stored rows* were never wrong in
-- the first place. It is the stronger half, because an endpoint that filters
-- correctly over mis-bound rows still looks green.
--
-- It SELECTs only: no ALTER, no UPDATE, no DELETE, no DROP. Safe on any
-- deployment at any time; it takes no locks beyond ordinary read snapshots.
--
-- THE CONDITION IT IS RUN UNDER
-- -----------------------------
-- Task 13.2's matrices deliberately give both tenants an offering with the SAME
-- `programs.name` and several intakes with the SAME `intakes.name`. That is the
-- only condition under which a lookup keyed on a display snapshot can silently
-- return the other tenant's row, so Gate 2 and Gate 7 below are only meaningful
-- while it holds. Gate 0 measures the collision so a reader can tell whether the
-- rest of the file was answered under it.
--
-- HOW TO RUN
-- ----------
--   Harness (task 0.4 stack):
--     docker compose -f harness/docker-compose.harness.yml exec -T postgres \
--       psql -U harness -d harness -f - < docs/v2-evidence/13.2/invariants.sql
--   Neon (authoring, read-only):
--     psql "$DATABASE_URL" -f docs/v2-evidence/13.2/invariants.sql
--   Production (EC2 box, read-only):
--     docker compose -f docker-compose.prod.yml exec -T postgres \
--       bash -lc 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
--       < docs/v2-evidence/13.2/invariants.sql
--
-- READING THE RESULT
-- ------------------
-- Every gate states its own pass condition inline. Unless a gate says otherwise,
-- **zero is the pass**. Two gates report counts that are context rather than
-- verdicts (Gate 0 and Gate 8) and say so.

\echo '== Gate 0: the collision is real (context for Gates 2 and 7) =='
-- Not a verdict. If `colliding_offering_names` and `colliding_intake_names` are
-- both zero, no name is shared across tenants and the name-keyed gates below are
-- vacuous — a pass would mean nothing.
SELECT
    (
        SELECT count(*)
        FROM (
            SELECT p.name
            FROM programs p
            WHERE p.institution_id IS NOT NULL
            GROUP BY p.name
            HAVING count(DISTINCT p.institution_id) > 1
        ) AS shared_offering_names
    ) AS colliding_offering_names,
    (
        SELECT count(*)
        FROM (
            SELECT i.name
            FROM intakes i
            GROUP BY i.name
            HAVING count(*) > 1
        ) AS shared_intake_names
    ) AS colliding_intake_names,
    (SELECT count(*) FROM institutions WHERE is_active) AS active_institutions,
    (SELECT count(*) FROM canonical_programs WHERE is_active) AS active_canonical_programs;

\echo '-- which names collide, and across how many tenants --'
SELECT p.name AS offering_name,
       count(DISTINCT p.institution_id) AS tenants,
       count(*) AS offerings
FROM programs p
WHERE p.institution_id IS NOT NULL
GROUP BY p.name
HAVING count(DISTINCT p.institution_id) > 1
ORDER BY tenants DESC, offering_name
LIMIT 20;


\echo '== Gate 1: no application is bound to the wrong institution =='
-- The canonical binding chain is application -> program_offering -> institution.
-- `applications.institution_id` must equal the institution that owns the
-- offering the application is assigned to. A non-zero count is a routing leak:
-- the row itself claims one tenant while its offering belongs to another.
--
-- GATE: mis_bound_institution = 0 AND offering_without_institution = 0.
SELECT
    count(*)                                                          AS applications_total,
    count(*) FILTER (WHERE a.program_offering_id IS NOT NULL)          AS with_canonical_offering,
    count(*) FILTER (
        WHERE a.program_offering_id IS NOT NULL
          AND a.institution_id IS NOT NULL
          AND p.institution_id IS DISTINCT FROM a.institution_id
    )                                                                  AS mis_bound_institution,
    count(*) FILTER (
        WHERE a.program_offering_id IS NOT NULL AND p.id IS NULL
    )                                                                  AS dangling_offering_id,
    count(*) FILTER (
        WHERE a.program_offering_id IS NOT NULL AND p.institution_id IS NULL
    )                                                                  AS offering_without_institution
FROM applications a
LEFT JOIN programs p ON p.id = a.program_offering_id;

\echo '-- the offending rows, if any (application_number only; no PII) --'
SELECT a.application_number,
       a.institution_id AS application_claims,
       p.institution_id     AS offering_belongs_to
FROM applications a
JOIN programs p ON p.id = a.program_offering_id
WHERE a.institution_id IS NOT NULL
  AND p.institution_id IS DISTINCT FROM a.institution_id
ORDER BY a.application_number
LIMIT 50;


\echo '== Gate 2: no canonical id crosses a tenant, and no snapshot lies =='
-- Two distinct failures, kept apart on purpose.
--
-- *Crossing*: the offering's canonical program must be the canonical program the
-- application recorded, and the intake the application recorded must actually be
-- linked to that offering (`program_intakes`). Under the name collision this
-- matrix creates, a name-keyed resolution would satisfy neither.
--
-- *Lying*: `applications.institution / program / intake` are display snapshots
-- (docs/canonical-truth-map.md). They may be stale relative to a rename, but they
-- must never name a DIFFERENT TENANT's row. `institution_snapshot_mismatch`
-- compares the snapshot with the institution the canonical chain resolves.
--
-- GATE: canonical_program_crossed = 0 AND intake_not_linked_to_offering = 0
--       AND institution_snapshot_names_other_tenant = 0.
SELECT
    count(*) FILTER (
        WHERE a.program_offering_id IS NOT NULL
          AND a.program_id IS NOT NULL
          AND p.canonical_program_id IS DISTINCT FROM a.program_id
    ) AS canonical_program_crossed,
    count(*) FILTER (
        WHERE a.program_offering_id IS NOT NULL
          AND a.intake_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM program_intakes pi
              WHERE pi.program_id = a.program_offering_id
                AND pi.intake_id  = a.intake_id
          )
    ) AS intake_not_linked_to_offering,
    count(*) FILTER (
        WHERE a.institution_id IS NOT NULL
          AND i.id IS NOT NULL
          AND a.institution IS DISTINCT FROM i.name
    ) AS institution_snapshot_mismatch,
    count(*) FILTER (
        WHERE a.institution IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM institutions other
              WHERE other.name = a.institution
                AND other.id IS DISTINCT FROM a.institution_id
          )
          AND NOT EXISTS (
              SELECT 1 FROM institutions own
              WHERE own.id = a.institution_id
                AND own.name = a.institution
          )
    ) AS institution_snapshot_names_other_tenant,
    count(*) FILTER (
        WHERE a.intake_id IS NOT NULL AND ik.id IS NOT NULL
          AND a.intake IS DISTINCT FROM ik.name
    ) AS intake_snapshot_mismatch
FROM applications a
LEFT JOIN programs     p  ON p.id  = a.program_offering_id
LEFT JOIN institutions i  ON i.id  = a.institution_id
LEFT JOIN intakes      ik ON ik.id = a.intake_id;


\echo '== Gate 3: no payment is attached to another tenant''s application =='
-- A payment reaches a tenant only through its application. Two ways that can be
-- wrong: the payment references an application that does not exist (an orphan),
-- or the paying user is not the application's owner.
--
-- GATE: orphan_payments = 0 AND payer_is_not_the_applicant = 0.
SELECT
    count(*)                                                     AS payments_total,
    count(*) FILTER (WHERE pay.application_id IS NULL)            AS payments_without_application,
    count(*) FILTER (WHERE pay.application_id IS NOT NULL AND a.id IS NULL)
                                                                 AS orphan_payments,
    count(*) FILTER (
        WHERE a.id IS NOT NULL
          AND pay.user_id IS NOT NULL
          AND a.user_id IS NOT NULL
          AND pay.user_id IS DISTINCT FROM a.user_id
    )                                                            AS payer_is_not_the_applicant,
    count(DISTINCT a.institution_id)                         AS distinct_tenants_with_payments
FROM payments pay
LEFT JOIN applications a ON a.id = pay.application_id;

\echo '-- money per tenant, so a cross-tenant total is visible as a shape --'
SELECT i.code                        AS institution_code,
       count(*)                      AS payments,
       count(DISTINCT pay.currency)  AS currencies,
       sum(pay.amount) FILTER (WHERE lower(coalesce(pay.status, '')) IN
            ('successful', 'verified', 'paid', 'force_approved')) AS settled_amount
FROM payments pay
JOIN applications a ON a.id = pay.application_id
LEFT JOIN institutions i ON i.id = a.institution_id
GROUP BY i.code
ORDER BY i.code NULLS FIRST;


\echo '== Gate 4: every tenant-scoped audit row names exactly one institution =='
-- TenantAuditService writes the target institution into `changes.institution_id`,
-- and that is the only key a Tenant_Admin's audit read is filtered on
-- (enterprise-tenancy.md). A tenant-scoped action recorded with no institution is
-- unreadable by the tenant it concerns AND unfiltered for everyone else, which is
-- the leak this gate is about.
--
-- GATE: tenant_action_without_institution = 0 AND institution_not_an_institution = 0.
SELECT
    count(*)                                                             AS audit_rows_total,
    count(*) FILTER (WHERE al.action LIKE 'tenant.%')                     AS tenant_scoped_rows,
    count(*) FILTER (
        WHERE al.action LIKE 'tenant.%'
          AND coalesce(al.changes ->> 'institution_id', '') = ''
    )                                                                     AS tenant_action_without_institution,
    count(*) FILTER (
        WHERE coalesce(al.changes ->> 'institution_id', '') <> ''
          AND NOT EXISTS (
              SELECT 1 FROM institutions i
              WHERE i.id::text = al.changes ->> 'institution_id'
          )
    )                                                                     AS institution_not_an_institution
FROM audit_logs al;

\echo '-- audit rows per institution scope --'
SELECT coalesce(i.code, '(no institution scope)') AS institution_code,
       count(*)                                   AS audit_rows
FROM audit_logs al
LEFT JOIN institutions i ON i.id::text = al.changes ->> 'institution_id'
GROUP BY i.code
ORDER BY audit_rows DESC
LIMIT 20;


\echo '== Gate 5: capacity and waitlist counters reconcile against canonical rows =='
-- `ProgramIntake.current_enrollment` is an advisory counter; the canonical answer
-- is a live count of applications in CapacityService.SEAT_STATUSES
-- ("submitted", "under_review", "approved", "waitlisted") bound to that offering
-- and that intake BY CANONICAL ID. Drift is a correctness problem on its own; a
-- counter that reconciles only when the *other* tenant's rows are included is the
-- isolation failure.
--
-- GATE: counter_drift = 0 AND over_capacity = 0.
WITH live AS (
    SELECT pi.id                AS program_intake_id,
           pi.program_id,
           pi.intake_id,
           pi.max_capacity,
           coalesce(pi.current_enrollment, 0) AS counter,
           (
               SELECT count(*)
               FROM applications a
               WHERE a.program_offering_id = pi.program_id
                 AND a.intake_id       = pi.intake_id
                 AND a.status IN ('submitted', 'under_review', 'approved', 'waitlisted')
           ) AS live_count
    FROM program_intakes pi
)
SELECT
    count(*)                                                       AS program_intakes_total,
    count(*) FILTER (WHERE counter <> live_count)                  AS counter_drift,
    count(*) FILTER (WHERE max_capacity IS NOT NULL AND live_count > max_capacity)
                                                                   AS over_capacity,
    coalesce(max(abs(counter - live_count)), 0)                    AS worst_drift
FROM live;

\echo '-- the drifting rows, with the tenant each belongs to --'
WITH live AS (
    SELECT pi.program_id,
           pi.intake_id,
           pi.max_capacity,
           coalesce(pi.current_enrollment, 0) AS counter,
           (
               SELECT count(*)
               FROM applications a
               WHERE a.program_offering_id = pi.program_id
                 AND a.intake_id       = pi.intake_id
                 AND a.status IN ('submitted', 'under_review', 'approved', 'waitlisted')
           ) AS live_count
    FROM program_intakes pi
)
SELECT i.code AS institution_code,
       p.code AS offering_code,
       ik.name AS intake_name,
       live.max_capacity,
       live.counter,
       live.live_count
FROM live
JOIN programs p ON p.id = live.program_id
LEFT JOIN institutions i ON i.id = p.institution_id
LEFT JOIN intakes ik ON ik.id = live.intake_id
WHERE live.counter <> live.live_count
ORDER BY i.code, p.code, ik.name
LIMIT 50;

\echo '-- where the drift is, and whether an enrolled application explains it --'
-- `SEAT_STATUSES` omits `enrolled`, so an application that completed enrollment
-- stops being counted by the live query while the counter still holds the seat it
-- took at submission. Reporting the two side by side is what tells a reader
-- whether a drift is "a counter nobody reconciled" or "a definition that drops the
-- terminal success state".
WITH per_row AS (
    SELECT pi.program_id,
           pi.intake_id,
           coalesce(pi.current_enrollment, 0) AS counter,
           (
               SELECT count(*) FROM applications a
               WHERE a.program_offering_id = pi.program_id
                 AND a.intake_id           = pi.intake_id
                 AND a.status IN ('submitted', 'under_review', 'approved', 'waitlisted')
           ) AS live_seat_count,
           (
               SELECT count(*) FROM applications a
               WHERE a.program_offering_id = pi.program_id
                 AND a.intake_id           = pi.intake_id
                 AND a.status = 'enrolled'
           ) AS enrolled_count
    FROM program_intakes pi
)
SELECT count(*) FILTER (WHERE counter <> live_seat_count)                              AS drifting_rows,
       count(*) FILTER (WHERE counter - live_seat_count = enrolled_count
                          AND counter <> live_seat_count)                              AS drift_exactly_explained_by_enrolled,
       count(*) FILTER (WHERE counter <> live_seat_count
                          AND counter - live_seat_count <> enrolled_count)             AS drift_not_explained
FROM per_row;

\echo '-- waitlist positions are unique WITHIN one offering + one CANONICAL intake --'
-- Grouped by `a.intake_id`, not by `ik.name`. This matrix deliberately gives
-- several intakes the same name, so grouping by name merges separate queues and
-- reports every one of them as a duplicated position — measured: a first draft of
-- this query grouped by name and reported "2 waitlisted, 1 distinct position" for
-- two applications that were on two different intakes at position 1 each. The
-- instrument has to obey the same rule as the code it audits.
--
-- GATE: waitlisted = distinct_positions on every row.
SELECT i.code                              AS institution_code,
       p.code                              AS offering_code,
       ik.name                             AS intake_name,
       a.intake_id                         AS canonical_intake_id,
       count(*)                            AS waitlisted,
       count(DISTINCT a.waitlist_position)  AS distinct_positions,
       min(a.waitlist_position)             AS lowest,
       max(a.waitlist_position)             AS highest
FROM applications a
JOIN programs p ON p.id = a.program_offering_id
LEFT JOIN institutions i ON i.id = p.institution_id
LEFT JOIN intakes ik ON ik.id = a.intake_id
WHERE a.status = 'waitlisted'
GROUP BY i.code, p.code, ik.name, a.intake_id
ORDER BY i.code, p.code, ik.name;


\echo '== Gate 6: no document or official artifact crosses a tenant =='
-- A document reaches a tenant through its application, exactly like a payment.
--
-- GATE: orphan_documents = 0 AND uploader_is_not_the_applicant = 0.
SELECT
    count(*)                                                        AS documents_total,
    count(*) FILTER (WHERE d.application_id IS NOT NULL AND a.id IS NULL)
                                                                    AS orphan_documents,
    count(*) FILTER (
        WHERE a.id IS NOT NULL
          AND d.uploaded_by IS NOT NULL
          AND a.user_id IS NOT NULL
          AND d.uploaded_by IS DISTINCT FROM a.user_id
          AND coalesce(d.system_generated, false) = false
    )                                                               AS uploader_is_not_the_applicant,
    count(*) FILTER (WHERE coalesce(d.system_generated, false))      AS platform_issued_artifacts
FROM application_documents d
LEFT JOIN applications a ON a.id = d.application_id;


\echo '== Gate 7: exactly one active domain resolves each host, and it is a tenant''s =='
-- Fail-closed resolution (InstitutionContextService.resolve) binds a tenant only
-- when EXACTLY ONE active domain on an active institution matches the host. Two
-- active rows for one hostname would make resolution order-dependent, which is
-- the domain-level form of the same name-collision hazard.
--
-- GATE: hostnames_with_multiple_active_rows = 0 AND active_domain_on_inactive_institution = 0.
SELECT
    count(*)                                                     AS domain_rows_total,
    count(*) FILTER (WHERE d.status = 'active' AND d.is_active)   AS resolvable_rows,
    (
        SELECT count(*) FROM (
            SELECT lower(d2.hostname) AS hostname
            FROM institution_domains d2
            WHERE d2.status = 'active' AND d2.is_active
            GROUP BY lower(d2.hostname)
            HAVING count(*) > 1
        ) AS dupes
    )                                                            AS hostnames_with_multiple_active_rows,
    count(*) FILTER (
        WHERE d.status = 'active' AND d.is_active
          AND NOT EXISTS (
              SELECT 1 FROM institutions i
              WHERE i.id = d.institution_id AND i.is_active
          )
    )                                                            AS active_domain_on_inactive_institution
FROM institution_domains d;

\echo '-- the resolvable host map (what a request Host actually binds) --'
SELECT lower(d.hostname) AS hostname, i.code AS institution_code, d.status, d.is_active
FROM institution_domains d
LEFT JOIN institutions i ON i.id = d.institution_id
WHERE d.status = 'active' AND d.is_active
ORDER BY hostname;


\echo '== Gate 8: nothing is left hanging (the DB half of the drain check) =='
-- Context plus one verdict. `outbox_events` still pending is the DB-side view of
-- the same question `harness drain` answers from the broker: a committed job the
-- platform promised and has not served. A pending row is not automatically a
-- failure (the sweeps run on a schedule), so the ages are reported.
--
-- GATE: payments_pending_over_24h = 0 AND outbox_failed = 0.
SELECT
    (SELECT count(*) FROM outbox_events)                                              AS outbox_total,
    (SELECT count(*) FROM outbox_events WHERE status = 'pending')                     AS outbox_pending,
    (SELECT count(*) FROM outbox_events WHERE status = 'failed')                      AS outbox_failed,
    (SELECT count(*) FROM outbox_events
      WHERE status = 'pending' AND created_at < now() - interval '15 minutes')         AS outbox_pending_over_15m,
    (SELECT count(*) FROM payments WHERE lower(coalesce(status, '')) = 'pending')     AS payments_pending,
    (SELECT count(*) FROM payments
      WHERE lower(coalesce(status, '')) = 'pending'
        AND created_at < now() - interval '24 hours')                                  AS payments_pending_over_24h,
    (SELECT count(*) FROM webhook_event_logs)                                         AS webhook_events_logged,
    (SELECT count(*) FROM webhook_event_logs
      WHERE processing_error = 'Duplicate event already processed')                    AS webhook_duplicates_rejected,
    (SELECT count(*) FROM webhook_event_logs WHERE signature_valid IS FALSE)          AS webhook_bad_signatures;


\echo '== Deployment fingerprint (so a result can be attributed to a database) =='
SELECT
    current_database()                                         AS database,
    (SELECT count(*) FROM migration_history)                   AS migrations_applied,
    (SELECT count(*) FROM institutions)                        AS institutions,
    (SELECT count(*) FROM programs)                            AS offerings,
    (SELECT count(*) FROM intakes)                             AS intakes,
    (SELECT count(*) FROM applications)                        AS applications,
    (SELECT count(*) FROM payments)                            AS payments,
    (SELECT count(*) FROM application_documents)               AS documents,
    (SELECT count(*) FROM audit_logs)                          AS audit_rows,
    now()                                                      AS measured_at;

-- migration:allow-non-additive: converts ten timestamp columns to timestamptz, reading every stored value as UTC; no instant changes, and each column can be converted back with the same reading (Spec B 6.5, decided 2026-11-21 under the owner's full approval)
--
-- Spec B (platform-simplification-and-polish) task 6.5: a finding of the real
-- schema. Convert the ten `timestamp without time zone` columns that the models
-- declare as aware DateTimeFields to `timestamp with time zone`, reading every
-- stored value as UTC. Idempotent: a converted column is skipped on a re-run.
--
-- Spec:     .kiro/specs/platform-simplification-and-polish/ task 6.5, design
--           section 7 point 7 ("fixing fallout"); Requirement 7.1, 7.3
-- Evidence: backend/scripts/BASELINE.md section 5, BASELINE-differences.md
--           comparison C (`column_changed`, type)
--
-- Why
-- ---
-- The Neon capture (task 6.1, `00_full_schema.sql`) holds these ten columns as
-- `timestamp without time zone`. Every other timestamp in the schema, and the
-- Django model of each of these columns, is `timestamp with time zone`. With
-- USE_TZ = True Django hands such a column back as a naive datetime, so
-- arithmetic with timezone.now() raises "can't subtract offset-naive and
-- offset-aware datetimes": on this schema EnrollmentService refused every
-- enrollment confirmation with an exception (15 tests in
-- tests/unit/test_enrollment_readiness_10_3.py). The model-built test database
-- created them as timestamptz, which is why no test saw it before task 6.2.
--
-- Why UTC is the right reading of the stored values
-- -------------------------------------------------
-- Django writes an aware datetime; PostgreSQL stores it in a timestamp column
-- as the wall-clock time of the session TimeZone, and Django sets every session
-- to UTC (settings TIME_ZONE = "UTC", USE_TZ = True). Rows written by the
-- column defaults (`now()`) used the server's TimeZone, which is UTC on Neon and
-- in the postgres:17 images. So every stored value is a UTC wall-clock time, and
-- `USING <column> AT TIME ZONE 'UTC'` reads it that way whatever the session's
-- own TimeZone is.
--
-- The one exception to additive-only
-- ----------------------------------
-- A column type change is not additive, so the runner's lint refuses it without
-- the waiver on the first line (decided 2026-11-21 under the owner's full
-- approval). It is safe because it changes no stored instant, and it is
-- reversible: the rollback file gives the statement that converts a column back
-- with the same UTC reading (rollback files may only drop, so it is run by
-- hand). The USING clause makes PostgreSQL rewrite each table it alters, under
-- an ACCESS EXCLUSIVE lock held until commit, so this runs at the new server's
-- first boot, after the restore and before traffic. The tables are small, and
-- `lock_timeout` makes the script give up after 10 seconds instead of waiting
-- behind another session. Everything runs in the runner's one transaction, so a
-- failure converts nothing.
--
-- What this never does
-- --------------------
-- * It changes no stored instant and no column other than the ten named below.
-- * It touches a column only while it is still `timestamp without time zone`.
SET LOCAL lock_timeout = '10s';

-- One ALTER TABLE per table, so a table with several of these columns is
-- rewritten once.
DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT t.table_name, array_agg(t.column_name::text ORDER BY t.column_name) AS columns
        FROM (VALUES
                 ('academic_calendar_events', 'created_at'),
                 ('application_amendments',   'created_at'),
                 ('application_amendments',   'reviewed_at'),
                 ('application_conditions',   'created_at'),
                 ('application_conditions',   'met_at'),
                 ('application_conditions',   'updated_at'),
                 ('applications',             'enrollment_confirmation_deadline'),
                 ('communication_templates',  'created_at'),
                 ('communication_templates',  'updated_at'),
                 ('fee_waivers',              'created_at')
             ) AS t(table_name, column_name)
        JOIN information_schema.columns c
          ON c.table_schema = current_schema()
         AND c.table_name = t.table_name
         AND c.column_name = t.column_name
        WHERE c.data_type = 'timestamp without time zone'
        GROUP BY t.table_name
        ORDER BY t.table_name
    LOOP
        EXECUTE format('ALTER TABLE %I ', r.table_name) || (
            SELECT string_agg(
                format(
                    'ALTER COLUMN %I TYPE timestamp with time zone USING %I AT TIME ZONE ''UTC''',
                    col,
                    col
                ),
                ', '
            )
            FROM unnest(r.columns) AS col
        );
    END LOOP;
END $$;

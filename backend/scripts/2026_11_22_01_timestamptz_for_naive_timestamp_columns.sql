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
-- in the postgres:17 images. So every stored value is a UTC wall-clock time.
-- `SET LOCAL TIME ZONE 'UTC'` makes the conversion read them that way whatever
-- the session default is; on PostgreSQL 12 and later the change then needs no
-- table rewrite.
--
-- What this never does
-- --------------------
-- * It changes no stored instant and no column other than the ten named below.
-- * It touches a column only while it is still `timestamp without time zone`.
-- * It has no USING clause: the conversion is PostgreSQL's own timestamp to
--   timestamptz cast in a UTC session.
SET LOCAL TIME ZONE 'UTC';

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT t.table_name, t.column_name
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
    LOOP
        EXECUTE format(
            'ALTER TABLE %I ALTER COLUMN %I TYPE timestamp with time zone',
            r.table_name,
            r.column_name
        );
    END LOOP;
END $$;

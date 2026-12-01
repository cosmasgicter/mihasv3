-- next_student_number: survive concurrent first use of a new sequence.
--
-- fixall-2026-11-30, item F2.12 (decided 2026-11-30 under the owner's full
-- approval). Amends 2026_06_08_student_number.sql, which defines the helper, the
-- same way application_number_sequences_race_safe.sql amended
-- next_application_number (finish-2026-11-21, problem 4).
--
-- The helper creates the per-(institution_code, year) sequence on first use with
-- CREATE SEQUENCE IF NOT EXISTS. That statement is not safe under concurrency:
-- every session that calls the helper for a new (code, year) at the same moment
-- sees no sequence, one of them creates it, and the others fail once it commits,
-- either on the catalog's unique index (unique_violation,
-- "pg_class_relname_nsp_index") or on the existence re-check (duplicate_table).
-- The application caught the error, logged "next_student_number SQL helper
-- unavailable" and fell back to a count-based number, which concurrent enrolments
-- draw alike, so the second write of it failed on the student-number unique
-- constraint. It happens for any code/year without a pre-created sequence: a new
-- institution, the platform code, every new year.
--
-- This redefines the helper with the same body, plus one change: either error
-- around the CREATE means the sequence now exists, so it is caught and the call
-- carries on to nextval. The returned format is unchanged:
-- {CODE}/{2-digit-year}/{5-digit-zero-padded-sequence}, e.g. MIHAS/26/00001.
--
-- Naming: dated, so apply_sql_migrations (filename order) applies it after
-- 2026_06_08_student_number.sql on a database built from empty, and this body wins.
--
-- Additive and idempotent: CREATE OR REPLACE FUNCTION only. No table, column,
-- sequence or data is touched. Safe to re-run.

CREATE OR REPLACE FUNCTION next_student_number(p_code TEXT, p_year INT)
RETURNS TEXT AS $$
DECLARE
    seq_name TEXT;
    seq_val  BIGINT;
    yy       TEXT;
BEGIN
    IF p_code IS NULL OR length(p_code) = 0 THEN
        RAISE EXCEPTION 'next_student_number: p_code must be a non-empty institution code';
    END IF;

    seq_name := format('stu_num_%s_%s', lower(p_code), p_year);

    -- Auto-create the sequence on first use for a previously-unseen
    -- institution+year. When another session creates it at the same moment,
    -- this CREATE fails with unique_violation or duplicate_table after that
    -- session commits; the sequence then exists, so carry on.
    BEGIN
        EXECUTE format('CREATE SEQUENCE IF NOT EXISTS %I START WITH 1', seq_name);
    EXCEPTION
        WHEN unique_violation OR duplicate_table THEN
            NULL;
    END;

    EXECUTE format('SELECT nextval(%L)', seq_name) INTO seq_val;
    yy := lpad((p_year % 100)::TEXT, 2, '0');
    RETURN format('%s/%s/%s', upper(p_code), yy, lpad(seq_val::TEXT, 5, '0'));
END;
$$ LANGUAGE plpgsql;

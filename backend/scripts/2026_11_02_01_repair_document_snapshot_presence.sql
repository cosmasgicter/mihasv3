-- Student journey repair - task 3.15 (design R4-d, clause 2.19).
-- Repair application snapshot columns left NULL by defect A-04.
-- DATA ONLY, additive (fills NULLs), idempotent.
--
-- Spec:     .kiro/specs/student-journey-repair/ task 3.15, design R4-d
-- Clauses:  bugfix 2.19 (snapshot set for every committed document),
--           3.16 (additive only; production after backup, task 6.1/6.2)
--
-- Why
-- ---
-- Before task 3.14 the upload view committed the document version first and
-- wrote ``applications.result_slip_url`` / ``extra_kyc_url`` afterwards, in a
-- separate statement. A failure in between (the varchar(500) overflow for a
-- long file name was the common one) left a committed current document with a
-- NULL snapshot. Every frontend reader treats the snapshot as "uploaded", so
-- such a student was told the document was missing.
--
-- What this does
-- --------------
-- Fills each NULL snapshot with the id of that application's newest current,
-- non-deleted document of a covering type (design D-A3: the snapshot is a
-- presence marker holding the current document id). ``DISTINCT ON`` picks
-- exactly one row per application, so the result is deterministic even for
-- legacy rows where several identity types are current.
--
-- Two triggers are off for the two UPDATEs
-- ----------------------------------------
-- The real schema has two BEFORE triggers on ``applications`` that would make
-- this repair change more than the snapshots. The task 3.15 proof on a local
-- Postgres 17 built from the verified baseline measured both:
--
-- * ``update_applications_updated_at`` sets ``updated_at = now()`` on every
--   UPDATE, and an ``updated_at`` change retires an issued slip fingerprint
--   (R-11);
-- * ``set_application_defaults_trigger`` gives a submitted row that has no
--   tracking code a new one on any UPDATE.
--
-- So the DO block below turns off exactly those two, runs the UPDATEs, and
-- turns back on only the ones it turned off (decided 2026-11-21 under the
-- owner's full approval, option (a)). A trigger that does not exist, or is not
-- in the default enabled state (``tgenabled = 'O'``), is left alone. The
-- DISABLE, both UPDATEs and the ENABLE are one statement, so they commit
-- together or not at all, and no other session sees the triggers off: catalog
-- changes are transactional. ``ALTER TABLE ... DISABLE TRIGGER`` holds a SHARE
-- ROW EXCLUSIVE lock on ``applications`` until commit, so ``lock_timeout``
-- makes the script give up after 10 seconds instead of queueing every other
-- writer behind it; a failed run changes nothing and the runner records nothing.
--
-- Submitted rows that have no tracking code are not given one here. That is a
-- separate follow-up; the count query is in the new-server deploy notes.
--
-- What this never does
-- --------------------
-- * It never overwrites a non-NULL snapshot.
-- * It never changes ``updated_at`` or ``public_tracking_code``.
-- * A second run changes 0 rows.

SET LOCAL lock_timeout = '10s';

DO $$
DECLARE
  trg text;
  turned_off text[] := ARRAY[]::text[];
  slip_rows bigint;
  identity_rows bigint;
BEGIN
  FOREACH trg IN ARRAY ARRAY['update_applications_updated_at', 'set_application_defaults_trigger'] LOOP
    IF EXISTS (
      SELECT 1 FROM pg_trigger
      WHERE tgrelid = 'applications'::regclass
        AND tgname = trg
        AND NOT tgisinternal
        AND tgenabled = 'O'
    ) THEN
      EXECUTE format('ALTER TABLE applications DISABLE TRIGGER %I', trg);
      turned_off := turned_off || trg;
    END IF;
  END LOOP;

  WITH slip AS (
    SELECT DISTINCT ON (d.application_id) d.application_id, d.id
    FROM application_documents d
    WHERE d.document_type = 'result_slip' AND d.is_current IS TRUE
      AND COALESCE(d.verification_status, '') <> 'deleted'
    ORDER BY d.application_id, d.uploaded_at DESC NULLS LAST, d.id
  )
  UPDATE applications a SET result_slip_url = slip.id::text
  FROM slip WHERE a.id = slip.application_id AND a.result_slip_url IS NULL;
  GET DIAGNOSTICS slip_rows = ROW_COUNT;

  WITH identity_doc AS (
    SELECT DISTINCT ON (d.application_id) d.application_id, d.id
    FROM application_documents d
    WHERE d.document_type IN ('extra_kyc', 'nrc', 'passport') AND d.is_current IS TRUE
      AND COALESCE(d.verification_status, '') <> 'deleted'
    ORDER BY d.application_id, d.uploaded_at DESC NULLS LAST, d.id
  )
  UPDATE applications a SET extra_kyc_url = identity_doc.id::text
  FROM identity_doc WHERE a.id = identity_doc.application_id AND a.extra_kyc_url IS NULL;
  GET DIAGNOSTICS identity_rows = ROW_COUNT;

  FOREACH trg IN ARRAY turned_off LOOP
    EXECUTE format('ALTER TABLE applications ENABLE TRIGGER %I', trg);
  END LOOP;

  RAISE NOTICE 'snapshot repair: result_slip_url filled for % row(s), extra_kyc_url for % row(s); triggers turned off and back on: %',
    slip_rows, identity_rows, turned_off;
END
$$;

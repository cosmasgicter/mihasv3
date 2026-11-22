-- =============================================================================
-- backend/scripts/00_full_schema.sql: the verified baseline schema.
-- Spec B (platform-simplification-and-polish) task 6.1, design section 7,
-- Requirement 7.2. Why each choice below was made: backend/scripts/BASELINE.md.
--
-- Source:  Neon project wild-bar-37055823, default branch (the authoring
--          database), read-only capture taken on 2026-11-21. No Neon branch was
--          created, because the owner directed on 2026-11-20 that all testing
--          happens on this device with no Neon writes. Branch id: not recorded.
-- Dump:    pg_dump 17.10 against server 17.12, with --schema-only --no-owner
--          --no-privileges. Removed afterwards, and nothing else: the psql
--          meta-command lines (restrict and unrestrict), the trailing
--          "PostgreSQL database dump complete" comment block, and the TOC
--          entries of the neon_auth schema (Neon Auth's own tables), which is
--          what --exclude-schema=neon_auth emits. The preamble, including its
--          set_config('search_path', '', false), is unchanged.
-- Rows:    migration_history holds the 44 migration_name values the branch
--          records (checksum and applied_at were not captured, so they are
--          NULL). There are no django_migrations rows: the branch has no
--          django_* or auth_* table, so migrate creates them.
-- Loaded:  by backend/tests/conftest.py (django_db_setup) and harness_bootstrap,
--          in this order: this file, then migrate --noinput, then
--          apply_sql_migrations. apply_sql_migrations never applies this file.
-- Verified: loads into an empty postgres:17 with psql -v ON_ERROR_STOP=1, and
--          migrate and apply_sql_migrations then succeed (task 6.1). Verified
--          against the repository at 4bca0ca27.
-- production parity: Unverified (task 6.8)
-- =============================================================================

--
-- PostgreSQL database dump
--


-- Dumped from database version 17.12 (4d8000a)
-- Dumped by pg_dump version 17.10

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: pg_stat_statements; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pg_stat_statements WITH SCHEMA public;


--
-- Name: EXTENSION pg_stat_statements; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pg_stat_statements IS 'track planning and execution statistics of all SQL statements executed';


--
-- Name: pgcrypto; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS pgcrypto WITH SCHEMA public;


--
-- Name: EXTENSION pgcrypto; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION pgcrypto IS 'cryptographic functions';


--
-- Name: uuid-ossp; Type: EXTENSION; Schema: -; Owner: -
--

CREATE EXTENSION IF NOT EXISTS "uuid-ossp" WITH SCHEMA public;


--
-- Name: EXTENSION "uuid-ossp"; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON EXTENSION "uuid-ossp" IS 'generate universally unique identifiers (UUIDs)';


--
-- Name: calculate_best_5_subjects_points(uuid); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.calculate_best_5_subjects_points(app_id uuid) RETURNS integer
    LANGUAGE plpgsql
    AS $$ DECLARE total_points INTEGER := 0; BEGIN SELECT COALESCE(SUM(CASE WHEN grade <= 6 THEN 7 - grade ELSE 0 END), 0) INTO total_points FROM (SELECT grade FROM application_grades WHERE application_id = app_id AND grade <= 6 ORDER BY grade ASC LIMIT 5) best_grades; RETURN total_points; END; $$;


--
-- Name: cleanup_expired_sessions(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.cleanup_expired_sessions() RETURNS integer
    LANGUAGE plpgsql
    AS $$ DECLARE deleted_count INTEGER; BEGIN WITH deleted AS (DELETE FROM device_sessions WHERE expires_at < now() OR (is_active = false AND updated_at < now() - INTERVAL '7 days') RETURNING id) SELECT COUNT(*) INTO deleted_count FROM deleted; RETURN deleted_count; END; $$;


--
-- Name: cleanup_old_drafts(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.cleanup_old_drafts() RETURNS integer
    LANGUAGE plpgsql
    AS $$ DECLARE deleted_count INTEGER; BEGIN WITH deleted AS (DELETE FROM application_drafts WHERE is_active = false AND updated_at < now() - INTERVAL '30 days' RETURNING id) SELECT COUNT(*) INTO deleted_count FROM deleted; RETURN deleted_count; END; $$;


--
-- Name: generate_application_number(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.generate_application_number() RETURNS text
    LANGUAGE plpgsql
    AS $_$ DECLARE year_part TEXT; seq_num INTEGER; app_number TEXT; BEGIN year_part := to_char(now(), 'YY'); SELECT COALESCE(MAX(CASE WHEN application_number ~ ('^MIHAS' || year_part || '[0-9]{4}$') THEN CAST(SUBSTRING(application_number FROM 8 FOR 4) AS INTEGER) ELSE 0 END), 0) + 1 INTO seq_num FROM applications WHERE application_number LIKE 'MIHAS' || year_part || '%'; app_number := 'MIHAS' || year_part || LPAD(seq_num::TEXT, 4, '0'); RETURN app_number; END; $_$;


--
-- Name: generate_tracking_code(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.generate_tracking_code() RETURNS text
    LANGUAGE plpgsql
    AS $$ DECLARE chars TEXT := 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'; result TEXT := ''; i INTEGER; BEGIN FOR i IN 1..8 LOOP result := result || SUBSTRING(chars FROM floor(random() * length(chars) + 1)::INTEGER FOR 1); END LOOP; RETURN result; END; $$;


--
-- Name: next_application_number(text, integer); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.next_application_number(p_code text, p_year integer) RETURNS text
    LANGUAGE plpgsql
    AS $$
DECLARE
    seq_name TEXT;
    seq_val  BIGINT;
BEGIN
    IF p_code IS NULL OR length(p_code) = 0 THEN
        RAISE EXCEPTION 'next_application_number: p_code must be a non-empty institution code';
    END IF;

    seq_name := format('app_num_%s_%s', lower(p_code), p_year);

    -- Auto-create the sequence on first use for a previously-unseen institution+year.
    EXECUTE format('CREATE SEQUENCE IF NOT EXISTS %I START WITH 1', seq_name);

    EXECUTE format('SELECT nextval(%L)', seq_name) INTO seq_val;

    RETURN format('%s%s%s', upper(p_code), p_year, lpad(seq_val::TEXT, 5, '0'));
END;
$$;


--
-- Name: prevent_audit_modification(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.prevent_audit_modification() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN RAISE EXCEPTION 'Audit logs cannot be modified or deleted'; END; $$;


--
-- Name: set_application_defaults(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.set_application_defaults() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN IF NEW.application_number IS NULL OR NEW.application_number = '' THEN NEW.application_number := generate_application_number(); END IF; IF NEW.status = 'submitted' AND (NEW.public_tracking_code IS NULL OR NEW.public_tracking_code = '') THEN NEW.public_tracking_code := generate_tracking_code(); END IF; IF NEW.status = 'submitted' AND (OLD IS NULL OR OLD.status != 'submitted') THEN NEW.submitted_at := now(); END IF; RETURN NEW; END; $$;


--
-- Name: update_updated_at_column(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.update_updated_at_column() RETURNS trigger
    LANGUAGE plpgsql
    AS $$ BEGIN NEW.updated_at = now(); RETURN NEW; END; $$;


--
-- Name: validate_email(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.validate_email(email text) RETURNS boolean
    LANGUAGE plpgsql IMMUTABLE
    AS $_$ BEGIN RETURN email ~ '^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'; END; $_$;


--
-- Name: validate_nrc(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.validate_nrc(nrc text) RETURNS boolean
    LANGUAGE plpgsql IMMUTABLE
    AS $_$ BEGIN RETURN nrc ~ '^[0-9]{6}/[0-9]{2}/[0-9]$'; END; $_$;


--
-- Name: validate_zambian_phone(text); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.validate_zambian_phone(phone text) RETURNS boolean
    LANGUAGE plpgsql IMMUTABLE
    AS $_$ BEGIN RETURN phone ~ '^(\+260|0)[0-9]{9}$'; END; $_$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: academic_calendar_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.academic_calendar_events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    intake_id uuid NOT NULL,
    event_type character varying(50) NOT NULL,
    event_date date NOT NULL,
    description text,
    created_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: access_grants; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.access_grants (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    scope_type character varying(40) NOT NULL,
    institution_id uuid,
    program_id uuid,
    application_id uuid,
    permissions jsonb,
    expires_at timestamp with time zone,
    is_active boolean NOT NULL,
    created_at timestamp with time zone,
    created_by_id uuid
);


--
-- Name: admin_saved_filters; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.admin_saved_filters (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    institution_id uuid,
    name character varying(120) NOT NULL,
    query jsonb NOT NULL,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: analytics_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_snapshots (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    snapshot_type character varying(100) NOT NULL,
    payload jsonb NOT NULL
);


--
-- Name: analytics_source_performance_summaries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.analytics_source_performance_summaries (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    source_key character varying(120) NOT NULL,
    freshness_hours integer NOT NULL,
    duplicate_ratio numeric(5,2) NOT NULL,
    success_rate numeric(5,2) NOT NULL
);


--
-- Name: app_num_katc_2025; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_katc_2025
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: app_num_katc_2026; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_katc_2026
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: app_num_katc_2027; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_katc_2027
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: app_num_mihas_2025; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_mihas_2025
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: app_num_mihas_2026; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_mihas_2026
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: app_num_mihas_2027; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.app_num_mihas_2027
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: application_amendments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_amendments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    field_name character varying(50) NOT NULL,
    old_value text,
    new_value text NOT NULL,
    reason text NOT NULL,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    reviewed_by uuid,
    reviewed_at timestamp without time zone,
    created_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: application_conditions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_conditions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    description text NOT NULL,
    condition_type character varying(20) DEFAULT 'other'::character varying NOT NULL,
    deadline date NOT NULL,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    met_at timestamp without time zone,
    verified_by uuid,
    notes text,
    created_at timestamp without time zone DEFAULT now() NOT NULL,
    updated_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: application_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_documents (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    document_type character varying(100) NOT NULL,
    document_name character varying(255) NOT NULL,
    file_url text,
    file_size integer,
    mime_type character varying(100),
    verification_status character varying(50) DEFAULT 'pending'::character varying,
    verified_by uuid,
    verified_at timestamp with time zone,
    verification_notes text,
    system_generated boolean DEFAULT false,
    uploaded_at timestamp with time zone DEFAULT now(),
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    extracted_text text DEFAULT ''::text,
    ecz_exam_number character varying(20) DEFAULT NULL::character varying,
    ecz_exam_year integer,
    version integer NOT NULL,
    is_current boolean NOT NULL,
    supersedes_id uuid,
    superseded_at timestamp with time zone,
    content_hash character varying(128),
    uploaded_by uuid,
    provenance character varying(32),
    lifecycle_state character varying(32),
    storage_key text,
    extraction_state character varying(32)
);


--
-- Name: application_drafts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_drafts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    draft_data jsonb NOT NULL,
    draft_name text DEFAULT 'Draft Application'::text,
    step_completed integer DEFAULT 0,
    is_active boolean DEFAULT true,
    last_accessed_at timestamp with time zone DEFAULT now(),
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    application_id uuid
);


--
-- Name: application_grades; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_grades (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    subject_id uuid NOT NULL,
    grade integer NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT application_grades_grade_check CHECK (((grade >= 1) AND (grade <= 9)))
);


--
-- Name: application_interviews; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_interviews (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    scheduled_at timestamp with time zone NOT NULL,
    mode text NOT NULL,
    location text,
    status text DEFAULT 'scheduled'::text NOT NULL,
    notes text,
    created_by uuid,
    updated_by uuid,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT application_interviews_mode_check CHECK ((mode = ANY (ARRAY['in_person'::text, 'online'::text, 'phone'::text]))),
    CONSTRAINT application_interviews_status_check CHECK ((status = ANY (ARRAY['scheduled'::text, 'completed'::text, 'cancelled'::text, 'no_show'::text, 'rescheduled'::text])))
);


--
-- Name: application_status_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.application_status_history (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    status character varying(32) DEFAULT ''::character varying NOT NULL,
    changed_by uuid,
    notes text,
    changes jsonb,
    ip_address character varying(64),
    user_agent text,
    created_at timestamp with time zone DEFAULT now(),
    old_status text,
    new_status text
);


--
-- Name: applications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.applications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_number character varying(50) NOT NULL,
    user_id uuid NOT NULL,
    full_name character varying(255) NOT NULL,
    nrc_number character varying(20),
    passport_number character varying(50),
    date_of_birth date NOT NULL,
    sex character varying(10) NOT NULL,
    phone character varying(20) NOT NULL,
    email character varying(255) NOT NULL,
    residence_town character varying(100) NOT NULL,
    nationality character varying(100) DEFAULT 'Zambian'::character varying,
    address_line_1 character varying(255),
    address_line_2 character varying(255),
    postal_code character varying(20),
    next_of_kin_name character varying(255),
    next_of_kin_phone character varying(20),
    program character varying(50) NOT NULL,
    intake character varying(50) NOT NULL,
    institution character varying(50) NOT NULL,
    result_slip_url character varying(500),
    extra_kyc_url character varying(500),
    application_fee numeric(10,2) DEFAULT 153.00,
    payment_method character varying(20),
    payer_name character varying(255),
    payer_phone character varying(20),
    amount numeric(10,2),
    paid_at timestamp with time zone,
    momo_ref character varying(100),
    pop_url character varying(500),
    receipt_number character varying(50),
    payment_status character varying(20) DEFAULT 'pending'::character varying,
    payment_verified_at timestamp with time zone,
    payment_verified_by uuid,
    status character varying(32) DEFAULT 'draft'::character varying NOT NULL,
    eligibility_status character varying(20) DEFAULT 'pending'::character varying,
    eligibility_score integer,
    eligibility_notes text,
    admin_feedback text,
    admin_feedback_date timestamp with time zone,
    admin_feedback_by uuid,
    review_started_at timestamp with time zone,
    decision_date timestamp with time zone,
    reviewed_by uuid,
    additional_subjects jsonb,
    public_tracking_code character varying(50),
    submitted_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    version integer DEFAULT 1 NOT NULL,
    country character varying(100) DEFAULT ''::character varying,
    waitlist_position integer,
    is_late_submission boolean DEFAULT false NOT NULL,
    assigned_reviewer_id uuid,
    enrollment_confirmation_deadline timestamp without time zone,
    institution_id uuid,
    program_id uuid,
    program_offering_id uuid,
    intake_id uuid,
    student_number character varying(30),
    configuration_version character varying(64),
    requirements_snapshot jsonb,
    eligibility_snapshot jsonb,
    assignment_version integer NOT NULL,
    draft_name character varying(255),
    tracking_selector character varying(16),
    tracking_secret_hash character varying(64),
    tracking_secret_issued_at timestamp with time zone,
    tracking_secret_revoked_at timestamp with time zone
);


--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.audit_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    actor_id uuid,
    action character varying(50) NOT NULL,
    entity_type character varying(50) NOT NULL,
    entity_id uuid,
    changes jsonb,
    ip_address character varying(64),
    user_agent text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    retention_category character varying(20) DEFAULT 'standard'::character varying NOT NULL,
    ip_address_encrypted text,
    user_agent_encrypted text,
    CONSTRAINT chk_retention_category CHECK (((retention_category)::text = ANY ((ARRAY['standard'::character varying, 'security'::character varying])::text[])))
);


--
-- Name: automation_artifacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.automation_artifacts (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    automation_run_id uuid NOT NULL,
    artifact_type character varying(100) NOT NULL,
    artifact_url character varying(200) NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: automation_rules; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.automation_rules (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    name character varying(255) NOT NULL,
    rule_type character varying(100) NOT NULL,
    is_enabled boolean NOT NULL,
    config jsonb NOT NULL
);


--
-- Name: automation_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.automation_runs (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    run_type character varying(100) NOT NULL,
    status character varying(50) NOT NULL,
    trigger_source character varying(100) NOT NULL,
    summary text NOT NULL,
    blocked_reason text NOT NULL
);


--
-- Name: canonical_programs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.canonical_programs (
    id uuid NOT NULL,
    name character varying(255) NOT NULL,
    code character varying(80) NOT NULL,
    description text,
    duration_months integer,
    regulatory_body character varying(100),
    is_active boolean,
    metadata jsonb,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: communication_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.communication_templates (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    template_key character varying(100) NOT NULL,
    subject_template text DEFAULT ''::text NOT NULL,
    body_template text DEFAULT ''::text NOT NULL,
    channel character varying(20) DEFAULT 'both'::character varying NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp without time zone DEFAULT now() NOT NULL,
    updated_at timestamp without time zone DEFAULT now() NOT NULL,
    institution_id uuid,
    version integer NOT NULL
);


--
-- Name: course_requirements; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.course_requirements (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    program_id uuid,
    subject_id uuid,
    is_mandatory boolean DEFAULT true,
    minimum_grade integer NOT NULL,
    weight numeric(3,2) DEFAULT 1.0,
    requirement_type character varying(50) DEFAULT 'core'::character varying,
    created_at timestamp with time zone DEFAULT now(),
    CONSTRAINT course_requirements_minimum_grade_check CHECK (((minimum_grade >= 1) AND (minimum_grade <= 9)))
);


--
-- Name: csrf_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.csrf_tokens (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: daily_digest_reports; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.daily_digest_reports (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    headline character varying(255) NOT NULL,
    summary text NOT NULL,
    payload jsonb NOT NULL
);


--
-- Name: delivery_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.delivery_events (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    message_id uuid NOT NULL,
    event_type character varying(50) NOT NULL,
    provider_reference character varying(255) NOT NULL
);


--
-- Name: device_sessions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.device_sessions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    device_id text NOT NULL,
    device_info text,
    session_token text NOT NULL,
    ip_address character varying(64),
    user_agent text,
    last_activity timestamp with time zone DEFAULT now(),
    is_active boolean DEFAULT true,
    expires_at timestamp with time zone DEFAULT (now() + '7 days'::interval),
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    refresh_jti character varying(64)
);


--
-- Name: document_upload_stages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.document_upload_stages (
    id uuid NOT NULL,
    application_id uuid NOT NULL,
    document_type character varying(100) NOT NULL,
    object_key text NOT NULL,
    content_hash character varying(128),
    file_size integer,
    mime_type character varying(100),
    state character varying(32) NOT NULL,
    document_id uuid,
    idempotency_key text,
    actor_id uuid,
    attempts integer NOT NULL,
    last_error character varying(500),
    created_at timestamp with time zone,
    updated_at timestamp with time zone,
    resolved_at timestamp with time zone
);


--
-- Name: document_verification_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.document_verification_events (
    id uuid NOT NULL,
    document_id uuid NOT NULL,
    application_id uuid NOT NULL,
    from_state character varying(32),
    to_state character varying(32) NOT NULL,
    event_type character varying(64) NOT NULL,
    actor_id uuid,
    actor_role character varying(32),
    details jsonb NOT NULL,
    document_version integer,
    created_at timestamp with time zone
);


--
-- Name: email_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_accounts (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    provider character varying(100) NOT NULL,
    email character varying(254) NOT NULL,
    status character varying(50) NOT NULL
);


--
-- Name: email_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_messages (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    thread_id uuid NOT NULL,
    direction character varying(20) NOT NULL,
    sender character varying(254) NOT NULL,
    recipient character varying(254) NOT NULL,
    subject character varying(255) NOT NULL,
    body_preview text NOT NULL,
    classification character varying(50) NOT NULL
);


--
-- Name: email_queue; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_queue (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    recipient_email character varying(255) NOT NULL,
    recipient_name character varying(255),
    subject character varying(255) NOT NULL,
    body text NOT NULL,
    html_body text,
    template_name character varying(100),
    template_data jsonb,
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    priority integer DEFAULT 5,
    retry_count integer DEFAULT 0,
    max_retries integer DEFAULT 3,
    error_message text,
    sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now()
);


--
-- Name: email_threads; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.email_threads (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    subject character varying(255) NOT NULL,
    thread_key character varying(255) NOT NULL,
    status character varying(50) NOT NULL
);


--
-- Name: error_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.error_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    source character varying(20) NOT NULL,
    level character varying(20) NOT NULL,
    message text NOT NULL,
    stack_trace text,
    context jsonb,
    request_path text,
    user_id uuid,
    ip_hash character varying(64),
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: fee_waivers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.fee_waivers (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid NOT NULL,
    waiver_type character varying(20) NOT NULL,
    reason_code character varying(30) NOT NULL,
    discount_percentage integer DEFAULT 100 NOT NULL,
    approved_by uuid NOT NULL,
    notes text,
    created_at timestamp without time zone DEFAULT now() NOT NULL
);


--
-- Name: idempotency_keys; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.idempotency_keys (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    idempotency_key text NOT NULL,
    actor_id uuid NOT NULL,
    method character varying(10) NOT NULL,
    path text NOT NULL,
    request_hash character(64) NOT NULL,
    status character varying(10) DEFAULT 'pending'::character varying NOT NULL,
    response_status smallint,
    response_body jsonb,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    completed_at timestamp with time zone
);


--
-- Name: institution_assets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institution_assets (
    id uuid NOT NULL,
    institution_id uuid NOT NULL,
    asset_type character varying(40) NOT NULL,
    storage_key character varying(500) NOT NULL,
    public_url character varying(500),
    mime_type character varying(100) NOT NULL,
    checksum_sha256 character varying(64) NOT NULL,
    version integer NOT NULL,
    is_active boolean NOT NULL,
    metadata jsonb,
    created_at timestamp with time zone,
    created_by_id uuid
);


--
-- Name: institution_document_profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institution_document_profiles (
    id uuid NOT NULL,
    institution_id uuid NOT NULL,
    document_type character varying(60) NOT NULL,
    program_id uuid,
    canonical_program_id uuid,
    intake_id uuid,
    layout_key character varying(80) NOT NULL,
    sections jsonb NOT NULL,
    fee_chart jsonb NOT NULL,
    bank_accounts jsonb NOT NULL,
    requirements jsonb NOT NULL,
    signatory jsonb NOT NULL,
    rules jsonb,
    version integer NOT NULL,
    is_active boolean NOT NULL,
    created_by_id uuid,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: institution_document_templates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institution_document_templates (
    id uuid NOT NULL,
    institution_id uuid NOT NULL,
    document_type character varying(60) NOT NULL,
    name character varying(255) NOT NULL,
    version integer NOT NULL,
    sections jsonb NOT NULL,
    tokens jsonb,
    is_active boolean NOT NULL,
    created_at timestamp with time zone,
    updated_at timestamp with time zone,
    created_by_id uuid
);


--
-- Name: institution_domains; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institution_domains (
    id uuid NOT NULL,
    institution_id uuid NOT NULL,
    hostname character varying(255) NOT NULL,
    is_primary boolean NOT NULL,
    is_active boolean NOT NULL,
    verified_at timestamp with time zone,
    created_at timestamp with time zone,
    status character varying(20) NOT NULL,
    verification_token character varying(128),
    dns_target character varying(255),
    last_checked_at timestamp with time zone,
    last_error character varying(1000),
    created_by_id uuid,
    approved_by_id uuid
);


--
-- Name: institution_required_documents; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institution_required_documents (
    id uuid NOT NULL,
    institution_id uuid NOT NULL,
    program_id uuid,
    canonical_program_id uuid,
    document_type character varying(80) NOT NULL,
    label character varying(255) NOT NULL,
    is_required boolean NOT NULL,
    rules jsonb,
    is_active boolean NOT NULL,
    created_at timestamp with time zone
);


--
-- Name: institutions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.institutions (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(255) NOT NULL,
    code character varying(50) NOT NULL,
    type character varying(100),
    address text,
    phone character varying(20),
    email character varying(255),
    website character varying(255),
    accreditation_status character varying(50),
    is_active boolean DEFAULT true,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    full_name character varying(500),
    description text,
    slug character varying(80),
    brand_name character varying(255),
    primary_color character varying(20),
    secondary_color character varying(20),
    support_email character varying(255),
    admissions_email character varying(255)
);


--
-- Name: intakes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.intakes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(255) NOT NULL,
    year integer,
    semester character varying(50),
    start_date date,
    end_date date,
    application_start_date date,
    application_deadline date,
    max_capacity integer,
    current_enrollment integer DEFAULT 0,
    is_active boolean DEFAULT true,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    grace_period_days integer
);


--
-- Name: integration_accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.integration_accounts (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    provider character varying(100) NOT NULL,
    display_name character varying(255) NOT NULL,
    status character varying(50) NOT NULL,
    metadata jsonb NOT NULL
);


--
-- Name: job_application_steps; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_application_steps (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    job_application_id uuid NOT NULL,
    step_type character varying(50) NOT NULL,
    status character varying(50) NOT NULL,
    notes text NOT NULL,
    occurred_at timestamp with time zone
);


--
-- Name: job_applications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.job_applications (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    job_posting_id uuid NOT NULL,
    candidate_id uuid NOT NULL,
    automation_mode character varying(50) NOT NULL,
    status character varying(50) NOT NULL,
    evidence_count integer NOT NULL,
    external_reference character varying(255) NOT NULL
);


--
-- Name: jobs_companies; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_companies (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    name character varying(255) NOT NULL,
    website_url character varying(200) NOT NULL,
    headquarters character varying(255) NOT NULL,
    reputation_score numeric(5,2) NOT NULL
);


--
-- Name: jobs_company_research_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_company_research_snapshots (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    company_id uuid NOT NULL,
    summary text NOT NULL,
    risk_signals jsonb NOT NULL,
    growth_signals jsonb NOT NULL
);


--
-- Name: jobs_decisions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_decisions (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    job_posting_id uuid NOT NULL,
    candidate_id uuid NOT NULL,
    decision character varying(50) NOT NULL,
    reason text NOT NULL
);


--
-- Name: jobs_discovery_runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_discovery_runs (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    source_id uuid NOT NULL,
    status character varying(50) NOT NULL,
    jobs_discovered integer NOT NULL,
    notes text NOT NULL,
    started_at timestamp with time zone,
    completed_at timestamp with time zone
);


--
-- Name: jobs_match_scores; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_match_scores (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    job_posting_id uuid NOT NULL,
    candidate_id uuid NOT NULL,
    match_score numeric(5,2) NOT NULL,
    shortlist_probability numeric(5,2) NOT NULL,
    recommendation character varying(50) NOT NULL,
    explanation jsonb NOT NULL,
    missing_signals jsonb NOT NULL
);


--
-- Name: jobs_postings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_postings (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    company_id uuid NOT NULL,
    source_id uuid NOT NULL,
    canonical_key character varying(255) NOT NULL,
    title character varying(255) NOT NULL,
    location character varying(255) NOT NULL,
    work_mode character varying(50) NOT NULL,
    application_url character varying(200) NOT NULL,
    description text NOT NULL,
    salary_text character varying(255) NOT NULL,
    status character varying(50) NOT NULL
);


--
-- Name: jobs_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_snapshots (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    job_posting_id uuid NOT NULL,
    raw_payload jsonb NOT NULL,
    extracted_fields jsonb NOT NULL
);


--
-- Name: jobs_sources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.jobs_sources (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    name character varying(255) NOT NULL,
    slug character varying(120) NOT NULL,
    base_url character varying(200) NOT NULL,
    adapter_key character varying(120) NOT NULL,
    trust_score numeric(5,2) NOT NULL,
    health_status character varying(50) NOT NULL
);


--
-- Name: login_attempts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.login_attempts (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    email_hash character varying(64) NOT NULL,
    ip_hash character varying(64) NOT NULL,
    attempted_at timestamp with time zone DEFAULT now() NOT NULL,
    success boolean DEFAULT false NOT NULL
);


--
-- Name: migration_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.migration_history (
    id integer NOT NULL,
    migration_name text NOT NULL,
    applied_at timestamp with time zone DEFAULT now(),
    checksum text,
    notes text
);


--
-- Name: migration_history_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.migration_history_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: migration_history_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.migration_history_id_seq OWNED BY public.migration_history.id;


--
-- Name: notifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.notifications (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    title character varying(255) NOT NULL,
    message text NOT NULL,
    type character varying(50),
    priority character varying(20) DEFAULT 'normal'::character varying,
    action_url text,
    metadata jsonb,
    is_read boolean DEFAULT false,
    read_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    idempotency_key text
);


--
-- Name: outbox_events; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.outbox_events (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    event_type character varying(100) NOT NULL,
    channel character varying(50) NOT NULL,
    aggregate_type character varying(100),
    aggregate_id uuid,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    status character varying(20) DEFAULT 'published'::character varying NOT NULL,
    target_table character varying(100),
    target_id uuid,
    idempotency_key text,
    error_message text,
    retry_count integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    processed_at timestamp with time zone
);


--
-- Name: outreach_campaigns; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.outreach_campaigns (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    name character varying(255) NOT NULL,
    campaign_type character varying(100) NOT NULL,
    status character varying(50) NOT NULL,
    target_count integer NOT NULL
);


--
-- Name: outreach_contacts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.outreach_contacts (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    full_name character varying(255) NOT NULL,
    email character varying(254) NOT NULL,
    company character varying(255) NOT NULL,
    role character varying(255) NOT NULL,
    relationship_status character varying(50) NOT NULL,
    tags jsonb NOT NULL
);


--
-- Name: outreach_messages; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.outreach_messages (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    contact_id uuid NOT NULL,
    campaign_id uuid,
    message_type character varying(100) NOT NULL,
    subject character varying(255) NOT NULL,
    body text NOT NULL,
    status character varying(50) NOT NULL
);


--
-- Name: outreach_opportunities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.outreach_opportunities (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    contact_id uuid NOT NULL,
    title character varying(255) NOT NULL,
    stage character varying(50) NOT NULL,
    notes text NOT NULL
);


--
-- Name: password_reset_tokens; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.password_reset_tokens (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(64) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: payment_fee_quotes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payment_fee_quotes (
    id uuid NOT NULL,
    application_id uuid NOT NULL,
    program_offering_id uuid,
    fee_schedule_id uuid,
    fee_type character varying(20) NOT NULL,
    residency_category character varying(20) NOT NULL,
    configuration_version character varying(64),
    fee_configuration_version character varying(64) NOT NULL,
    base_amount numeric(10,2) NOT NULL,
    provider_fee numeric(10,2) NOT NULL,
    total_amount numeric(10,2) NOT NULL,
    currency character varying(3) NOT NULL,
    bearer character varying(20) NOT NULL,
    policy jsonb NOT NULL,
    waiver_applied boolean NOT NULL,
    status character varying(20) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    signature character varying(128) NOT NULL,
    signature_version integer NOT NULL,
    payment_id uuid,
    redeemed_at timestamp with time zone,
    issued_to uuid,
    created_at timestamp with time zone,
    updated_at timestamp with time zone
);


--
-- Name: payments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.payments (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    application_id uuid,
    user_id uuid NOT NULL,
    amount numeric(10,2) NOT NULL,
    currency character varying(3) DEFAULT 'ZMW'::character varying,
    payment_method character varying(50),
    transaction_reference character varying(100),
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    verified_by uuid,
    verified_at timestamp with time zone,
    receipt_number character varying(50),
    receipt_url text,
    metadata jsonb,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    notes text DEFAULT ''::text,
    lenco_reference character varying(100),
    fee numeric(10,2),
    bearer character varying(20),
    application_quarantined boolean NOT NULL
);


--
-- Name: profiles; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.profiles (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    email character varying(255) NOT NULL,
    role character varying(50) DEFAULT 'student'::character varying NOT NULL,
    first_name character varying(255),
    last_name character varying(255),
    phone character varying(20),
    is_active boolean DEFAULT true,
    password_hash text,
    password_changed_at timestamp with time zone,
    email_verified boolean DEFAULT false,
    avatar_url text,
    date_of_birth date,
    nrc_number character varying(20),
    nationality character varying(100) DEFAULT 'Zambian'::character varying,
    address text,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    sex character varying(10),
    residence_town character varying(255),
    next_of_kin_name character varying(255),
    next_of_kin_phone character varying(50),
    full_name character varying(255),
    country character varying
);


--
-- Name: program_fees; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.program_fees (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    program_id uuid NOT NULL,
    fee_type character varying(20) NOT NULL,
    residency_category character varying(20) NOT NULL,
    amount numeric(10,2) NOT NULL,
    currency character varying(3) DEFAULT 'ZMW'::character varying NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT program_fees_fee_type_check CHECK (((fee_type)::text = ANY ((ARRAY['application'::character varying, 'tuition'::character varying])::text[]))),
    CONSTRAINT program_fees_residency_category_check CHECK (((residency_category)::text = ANY ((ARRAY['local'::character varying, 'international'::character varying])::text[])))
);


--
-- Name: program_intakes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.program_intakes (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    program_id uuid NOT NULL,
    intake_id uuid NOT NULL,
    max_capacity integer,
    current_enrollment integer DEFAULT 0,
    created_at timestamp with time zone DEFAULT now(),
    is_active boolean,
    assignment_priority integer,
    residency_rules jsonb
);


--
-- Name: programs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.programs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(255) NOT NULL,
    code character varying(50) NOT NULL,
    description text,
    duration_months integer,
    application_fee numeric(10,2) DEFAULT 153.00,
    tuition_fee numeric(10,2),
    requirements jsonb,
    regulatory_body character varying(100),
    accreditation_status character varying(50),
    is_active boolean DEFAULT true,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    institution_id uuid,
    canonical_program_id uuid,
    assignment_priority integer,
    offering_status character varying(32),
    assignment_rules jsonb
);


--
-- Name: provider_credential_audits; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.provider_credential_audits (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    provider character varying(100) NOT NULL,
    action character varying(100) NOT NULL,
    actor_id uuid
);


--
-- Name: review_tasks; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.review_tasks (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    automation_run_id uuid,
    task_type character varying(100) NOT NULL,
    status character varying(50) NOT NULL,
    reason text NOT NULL
);


--
-- Name: settings; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.settings (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    key character varying(100) NOT NULL,
    value jsonb NOT NULL,
    description text,
    category character varying(50),
    is_public boolean DEFAULT false,
    updated_by uuid,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: subjects; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.subjects (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    name character varying(255) NOT NULL,
    code character varying(50),
    category character varying(100),
    is_core boolean DEFAULT false,
    is_active boolean DEFAULT true,
    created_at timestamp with time zone DEFAULT now(),
    curriculum_type character varying(20) DEFAULT 'ecz'::character varying
);


--
-- Name: telegram_subscriptions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.telegram_subscriptions (
    id uuid NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    chat_id character varying(255) NOT NULL,
    status character varying(50) NOT NULL,
    scope character varying(100) NOT NULL
);


--
-- Name: tenant_change_requests; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_change_requests (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    institution_id uuid NOT NULL,
    change_kind character varying(20) NOT NULL,
    status character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    target_object_id uuid,
    configuration_version integer DEFAULT 1 NOT NULL,
    before_data jsonb,
    after_data jsonb,
    review_note text,
    last_error text,
    idempotency_key text,
    requested_by_id uuid,
    reviewed_by_id uuid,
    submitted_at timestamp with time zone,
    reviewed_at timestamp with time zone,
    applied_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT chk_tenant_change_requests_kind CHECK (((change_kind)::text = ANY ((ARRAY['profile'::character varying, 'program'::character varying, 'domain'::character varying])::text[]))),
    CONSTRAINT chk_tenant_change_requests_status CHECK (((status)::text = ANY ((ARRAY['draft'::character varying, 'submitted'::character varying, 'approved'::character varying, 'applied'::character varying, 'rejected'::character varying, 'cancelled'::character varying])::text[]))),
    CONSTRAINT chk_tenant_change_requests_version_nonneg CHECK ((configuration_version >= 0))
);


--
-- Name: tenant_onboarding; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_onboarding (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    institution_id uuid NOT NULL,
    state character varying(20) DEFAULT 'draft'::character varying NOT NULL,
    current_step character varying(50),
    configuration_version integer DEFAULT 1 NOT NULL,
    steps jsonb DEFAULT '{}'::jsonb NOT NULL,
    blockers jsonb DEFAULT '[]'::jsonb NOT NULL,
    last_error text,
    idempotency_key text,
    created_by_id uuid,
    activated_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT chk_tenant_onboarding_state CHECK (((state)::text = ANY ((ARRAY['draft'::character varying, 'in_review'::character varying, 'active'::character varying, 'rejected'::character varying, 'cancelled'::character varying, 'suspended'::character varying])::text[])))
);


--
-- Name: tenant_staff_invitations; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tenant_staff_invitations (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    institution_id uuid NOT NULL,
    email text NOT NULL,
    invited_role character varying(50) DEFAULT 'admin'::character varying NOT NULL,
    permissions jsonb DEFAULT '[]'::jsonb NOT NULL,
    token_hash character varying(64),
    status character varying(20) DEFAULT 'pending'::character varying NOT NULL,
    profile_id uuid,
    membership_id uuid,
    invited_by_id uuid,
    expires_at timestamp with time zone,
    accepted_at timestamp with time zone,
    revoked_at timestamp with time zone,
    last_sent_at timestamp with time zone,
    resend_count integer DEFAULT 0 NOT NULL,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now(),
    CONSTRAINT chk_tenant_staff_invitations_resend_nonneg CHECK ((resend_count >= 0)),
    CONSTRAINT chk_tenant_staff_invitations_status CHECK (((status)::text = ANY ((ARRAY['pending'::character varying, 'accepted'::character varying, 'revoked'::character varying, 'expired'::character varying])::text[])))
);


--
-- Name: user_institution_memberships; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_institution_memberships (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    institution_id uuid NOT NULL,
    role character varying(50) NOT NULL,
    permissions jsonb,
    is_active boolean NOT NULL,
    created_at timestamp with time zone,
    created_by_id uuid
);


--
-- Name: user_notification_preferences; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_notification_preferences (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    user_id uuid NOT NULL,
    email_enabled boolean DEFAULT true,
    sms_enabled boolean DEFAULT false,
    application_updates boolean DEFAULT true,
    payment_reminders boolean DEFAULT true,
    interview_reminders boolean DEFAULT true,
    marketing_emails boolean DEFAULT false,
    quiet_hours_start time without time zone,
    quiet_hours_end time without time zone,
    timezone character varying(50) DEFAULT 'Africa/Lusaka'::character varying,
    created_at timestamp with time zone DEFAULT now(),
    updated_at timestamp with time zone DEFAULT now()
);


--
-- Name: user_permission_overrides; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.user_permission_overrides (
    user_id uuid NOT NULL,
    permissions jsonb DEFAULT '[]'::jsonb NOT NULL,
    updated_by uuid,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: webhook_event_logs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.webhook_event_logs (
    id uuid DEFAULT gen_random_uuid() NOT NULL,
    event_type character varying(50) NOT NULL,
    reference character varying(100) NOT NULL,
    payload jsonb DEFAULT '{}'::jsonb NOT NULL,
    signature_valid boolean DEFAULT false NOT NULL,
    processed boolean DEFAULT false NOT NULL,
    processing_error text,
    created_at timestamp with time zone DEFAULT now()
);


--
-- Name: migration_history id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.migration_history ALTER COLUMN id SET DEFAULT nextval('public.migration_history_id_seq'::regclass);


--
-- Name: academic_calendar_events academic_calendar_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.academic_calendar_events
    ADD CONSTRAINT academic_calendar_events_pkey PRIMARY KEY (id);


--
-- Name: access_grants access_grants_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.access_grants
    ADD CONSTRAINT access_grants_pkey PRIMARY KEY (id);


--
-- Name: admin_saved_filters admin_saved_filters_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_saved_filters
    ADD CONSTRAINT admin_saved_filters_pkey PRIMARY KEY (id);


--
-- Name: analytics_snapshots analytics_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_snapshots
    ADD CONSTRAINT analytics_snapshots_pkey PRIMARY KEY (id);


--
-- Name: analytics_source_performance_summaries analytics_source_performance_summaries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.analytics_source_performance_summaries
    ADD CONSTRAINT analytics_source_performance_summaries_pkey PRIMARY KEY (id);


--
-- Name: application_amendments application_amendments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_amendments
    ADD CONSTRAINT application_amendments_pkey PRIMARY KEY (id);


--
-- Name: application_conditions application_conditions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_conditions
    ADD CONSTRAINT application_conditions_pkey PRIMARY KEY (id);


--
-- Name: application_documents application_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_documents
    ADD CONSTRAINT application_documents_pkey PRIMARY KEY (id);


--
-- Name: application_drafts application_drafts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_drafts
    ADD CONSTRAINT application_drafts_pkey PRIMARY KEY (id);


--
-- Name: application_grades application_grades_application_id_subject_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_grades
    ADD CONSTRAINT application_grades_application_id_subject_id_key UNIQUE (application_id, subject_id);


--
-- Name: application_grades application_grades_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_grades
    ADD CONSTRAINT application_grades_pkey PRIMARY KEY (id);


--
-- Name: application_interviews application_interviews_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_interviews
    ADD CONSTRAINT application_interviews_pkey PRIMARY KEY (id);


--
-- Name: application_status_history application_status_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_status_history
    ADD CONSTRAINT application_status_history_pkey PRIMARY KEY (id);


--
-- Name: applications applications_application_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_application_number_key UNIQUE (application_number);


--
-- Name: applications applications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_pkey PRIMARY KEY (id);


--
-- Name: applications applications_public_tracking_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_public_tracking_code_key UNIQUE (public_tracking_code);


--
-- Name: applications applications_student_number_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_student_number_key UNIQUE (student_number);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: automation_artifacts automation_artifacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_artifacts
    ADD CONSTRAINT automation_artifacts_pkey PRIMARY KEY (id);


--
-- Name: automation_rules automation_rules_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_rules
    ADD CONSTRAINT automation_rules_pkey PRIMARY KEY (id);


--
-- Name: automation_runs automation_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_runs
    ADD CONSTRAINT automation_runs_pkey PRIMARY KEY (id);


--
-- Name: canonical_programs canonical_programs_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.canonical_programs
    ADD CONSTRAINT canonical_programs_code_key UNIQUE (code);


--
-- Name: canonical_programs canonical_programs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.canonical_programs
    ADD CONSTRAINT canonical_programs_pkey PRIMARY KEY (id);


--
-- Name: communication_templates communication_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_templates
    ADD CONSTRAINT communication_templates_pkey PRIMARY KEY (id);


--
-- Name: communication_templates communication_templates_template_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.communication_templates
    ADD CONSTRAINT communication_templates_template_key_key UNIQUE (template_key);


--
-- Name: course_requirements course_requirements_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.course_requirements
    ADD CONSTRAINT course_requirements_pkey PRIMARY KEY (id);


--
-- Name: csrf_tokens csrf_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.csrf_tokens
    ADD CONSTRAINT csrf_tokens_pkey PRIMARY KEY (id);


--
-- Name: daily_digest_reports daily_digest_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.daily_digest_reports
    ADD CONSTRAINT daily_digest_reports_pkey PRIMARY KEY (id);


--
-- Name: delivery_events delivery_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.delivery_events
    ADD CONSTRAINT delivery_events_pkey PRIMARY KEY (id);


--
-- Name: device_sessions device_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_sessions
    ADD CONSTRAINT device_sessions_pkey PRIMARY KEY (id);


--
-- Name: document_upload_stages document_upload_stages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_upload_stages
    ADD CONSTRAINT document_upload_stages_pkey PRIMARY KEY (id);


--
-- Name: document_verification_events document_verification_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_verification_events
    ADD CONSTRAINT document_verification_events_pkey PRIMARY KEY (id);


--
-- Name: email_accounts email_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_accounts
    ADD CONSTRAINT email_accounts_pkey PRIMARY KEY (id);


--
-- Name: email_messages email_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_messages
    ADD CONSTRAINT email_messages_pkey PRIMARY KEY (id);


--
-- Name: email_queue email_queue_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_queue
    ADD CONSTRAINT email_queue_pkey PRIMARY KEY (id);


--
-- Name: email_threads email_threads_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_threads
    ADD CONSTRAINT email_threads_pkey PRIMARY KEY (id);


--
-- Name: email_threads email_threads_thread_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_threads
    ADD CONSTRAINT email_threads_thread_key_key UNIQUE (thread_key);


--
-- Name: error_logs error_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.error_logs
    ADD CONSTRAINT error_logs_pkey PRIMARY KEY (id);


--
-- Name: fee_waivers fee_waivers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fee_waivers
    ADD CONSTRAINT fee_waivers_pkey PRIMARY KEY (id);


--
-- Name: idempotency_keys idempotency_keys_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT idempotency_keys_pkey PRIMARY KEY (id);


--
-- Name: institution_assets institution_assets_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_assets
    ADD CONSTRAINT institution_assets_pkey PRIMARY KEY (id);


--
-- Name: institution_document_profiles institution_document_profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_profiles_pkey PRIMARY KEY (id);


--
-- Name: institution_document_templates institution_document_templates_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_templates
    ADD CONSTRAINT institution_document_templates_pkey PRIMARY KEY (id);


--
-- Name: institution_domains institution_domains_hostname_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_domains
    ADD CONSTRAINT institution_domains_hostname_key UNIQUE (hostname);


--
-- Name: institution_domains institution_domains_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_domains
    ADD CONSTRAINT institution_domains_pkey PRIMARY KEY (id);


--
-- Name: institution_required_documents institution_required_documents_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_required_documents
    ADD CONSTRAINT institution_required_documents_pkey PRIMARY KEY (id);


--
-- Name: institutions institutions_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institutions
    ADD CONSTRAINT institutions_code_key UNIQUE (code);


--
-- Name: institutions institutions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institutions
    ADD CONSTRAINT institutions_pkey PRIMARY KEY (id);


--
-- Name: intakes intakes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.intakes
    ADD CONSTRAINT intakes_pkey PRIMARY KEY (id);


--
-- Name: integration_accounts integration_accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.integration_accounts
    ADD CONSTRAINT integration_accounts_pkey PRIMARY KEY (id);


--
-- Name: job_application_steps job_application_steps_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_application_steps
    ADD CONSTRAINT job_application_steps_pkey PRIMARY KEY (id);


--
-- Name: job_applications job_applications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_applications
    ADD CONSTRAINT job_applications_pkey PRIMARY KEY (id);


--
-- Name: jobs_companies jobs_companies_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_companies
    ADD CONSTRAINT jobs_companies_pkey PRIMARY KEY (id);


--
-- Name: jobs_company_research_snapshots jobs_company_research_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_company_research_snapshots
    ADD CONSTRAINT jobs_company_research_snapshots_pkey PRIMARY KEY (id);


--
-- Name: jobs_decisions jobs_decisions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_decisions
    ADD CONSTRAINT jobs_decisions_pkey PRIMARY KEY (id);


--
-- Name: jobs_discovery_runs jobs_discovery_runs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_discovery_runs
    ADD CONSTRAINT jobs_discovery_runs_pkey PRIMARY KEY (id);


--
-- Name: jobs_match_scores jobs_match_scores_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_match_scores
    ADD CONSTRAINT jobs_match_scores_pkey PRIMARY KEY (id);


--
-- Name: jobs_postings jobs_postings_canonical_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_postings
    ADD CONSTRAINT jobs_postings_canonical_key_key UNIQUE (canonical_key);


--
-- Name: jobs_postings jobs_postings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_postings
    ADD CONSTRAINT jobs_postings_pkey PRIMARY KEY (id);


--
-- Name: jobs_snapshots jobs_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_snapshots
    ADD CONSTRAINT jobs_snapshots_pkey PRIMARY KEY (id);


--
-- Name: jobs_sources jobs_sources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_sources
    ADD CONSTRAINT jobs_sources_pkey PRIMARY KEY (id);


--
-- Name: jobs_sources jobs_sources_slug_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_sources
    ADD CONSTRAINT jobs_sources_slug_key UNIQUE (slug);


--
-- Name: login_attempts login_attempts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.login_attempts
    ADD CONSTRAINT login_attempts_pkey PRIMARY KEY (id);


--
-- Name: migration_history migration_history_migration_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.migration_history
    ADD CONSTRAINT migration_history_migration_name_key UNIQUE (migration_name);


--
-- Name: migration_history migration_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.migration_history
    ADD CONSTRAINT migration_history_pkey PRIMARY KEY (id);


--
-- Name: notifications notifications_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);


--
-- Name: outbox_events outbox_events_idempotency_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outbox_events
    ADD CONSTRAINT outbox_events_idempotency_key_key UNIQUE (idempotency_key);


--
-- Name: outbox_events outbox_events_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outbox_events
    ADD CONSTRAINT outbox_events_pkey PRIMARY KEY (id);


--
-- Name: outreach_campaigns outreach_campaigns_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_campaigns
    ADD CONSTRAINT outreach_campaigns_pkey PRIMARY KEY (id);


--
-- Name: outreach_contacts outreach_contacts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_contacts
    ADD CONSTRAINT outreach_contacts_pkey PRIMARY KEY (id);


--
-- Name: outreach_messages outreach_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_messages
    ADD CONSTRAINT outreach_messages_pkey PRIMARY KEY (id);


--
-- Name: outreach_opportunities outreach_opportunities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_opportunities
    ADD CONSTRAINT outreach_opportunities_pkey PRIMARY KEY (id);


--
-- Name: password_reset_tokens password_reset_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_pkey PRIMARY KEY (id);


--
-- Name: payment_fee_quotes payment_fee_quotes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_fee_quotes
    ADD CONSTRAINT payment_fee_quotes_pkey PRIMARY KEY (id);


--
-- Name: payments payments_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_pkey PRIMARY KEY (id);


--
-- Name: profiles profiles_email_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_email_key UNIQUE (email);


--
-- Name: profiles profiles_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.profiles
    ADD CONSTRAINT profiles_pkey PRIMARY KEY (id);


--
-- Name: program_fees program_fees_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_fees
    ADD CONSTRAINT program_fees_pkey PRIMARY KEY (id);


--
-- Name: program_intakes program_intakes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_intakes
    ADD CONSTRAINT program_intakes_pkey PRIMARY KEY (id);


--
-- Name: program_intakes program_intakes_program_id_intake_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_intakes
    ADD CONSTRAINT program_intakes_program_id_intake_id_key UNIQUE (program_id, intake_id);


--
-- Name: programs programs_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.programs
    ADD CONSTRAINT programs_code_key UNIQUE (code);


--
-- Name: programs programs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.programs
    ADD CONSTRAINT programs_pkey PRIMARY KEY (id);


--
-- Name: provider_credential_audits provider_credential_audits_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.provider_credential_audits
    ADD CONSTRAINT provider_credential_audits_pkey PRIMARY KEY (id);


--
-- Name: review_tasks review_tasks_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_tasks
    ADD CONSTRAINT review_tasks_pkey PRIMARY KEY (id);


--
-- Name: settings settings_key_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.settings
    ADD CONSTRAINT settings_key_key UNIQUE (key);


--
-- Name: settings settings_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.settings
    ADD CONSTRAINT settings_pkey PRIMARY KEY (id);


--
-- Name: subjects subjects_code_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_code_key UNIQUE (code);


--
-- Name: subjects subjects_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.subjects
    ADD CONSTRAINT subjects_pkey PRIMARY KEY (id);


--
-- Name: telegram_subscriptions telegram_subscriptions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.telegram_subscriptions
    ADD CONSTRAINT telegram_subscriptions_pkey PRIMARY KEY (id);


--
-- Name: tenant_change_requests tenant_change_requests_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_change_requests
    ADD CONSTRAINT tenant_change_requests_pkey PRIMARY KEY (id);


--
-- Name: tenant_onboarding tenant_onboarding_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_onboarding
    ADD CONSTRAINT tenant_onboarding_pkey PRIMARY KEY (id);


--
-- Name: tenant_staff_invitations tenant_staff_invitations_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_staff_invitations
    ADD CONSTRAINT tenant_staff_invitations_pkey PRIMARY KEY (id);


--
-- Name: idempotency_keys uq_idempotency_actor_method_path; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.idempotency_keys
    ADD CONSTRAINT uq_idempotency_actor_method_path UNIQUE (idempotency_key, actor_id, method, path);


--
-- Name: user_institution_memberships user_institution_memberships_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_institution_memberships
    ADD CONSTRAINT user_institution_memberships_pkey PRIMARY KEY (id);


--
-- Name: user_notification_preferences user_notification_preferences_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notification_preferences
    ADD CONSTRAINT user_notification_preferences_pkey PRIMARY KEY (id);


--
-- Name: user_notification_preferences user_notification_preferences_user_id_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notification_preferences
    ADD CONSTRAINT user_notification_preferences_user_id_key UNIQUE (user_id);


--
-- Name: user_permission_overrides user_permission_overrides_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_permission_overrides
    ADD CONSTRAINT user_permission_overrides_pkey PRIMARY KEY (user_id);


--
-- Name: webhook_event_logs webhook_event_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.webhook_event_logs
    ADD CONSTRAINT webhook_event_logs_pkey PRIMARY KEY (id);


--
-- Name: application_documents_supersedes_id_593bd1d4; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX application_documents_supersedes_id_593bd1d4 ON public.application_documents USING btree (supersedes_id);


--
-- Name: application_documents_uploaded_by_24bbcb8f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX application_documents_uploaded_by_24bbcb8f ON public.application_documents USING btree (uploaded_by);


--
-- Name: applications_institution_id_077f3535; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX applications_institution_id_077f3535 ON public.applications USING btree (institution_id);


--
-- Name: applications_intake_id_4e1a53f9; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX applications_intake_id_4e1a53f9 ON public.applications USING btree (intake_id);


--
-- Name: applications_program_id_ec5c9b7b; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX applications_program_id_ec5c9b7b ON public.applications USING btree (program_id);


--
-- Name: applications_program_offering_id_faed250f; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX applications_program_offering_id_faed250f ON public.applications USING btree (program_offering_id);


--
-- Name: applications_student_number_ab4f37aa_like; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX applications_student_number_ab4f37aa_like ON public.applications USING btree (student_number varchar_pattern_ops);


--
-- Name: communication_templates_institution_id_36b74513; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX communication_templates_institution_id_36b74513 ON public.communication_templates USING btree (institution_id);


--
-- Name: idx_academic_calendar_events_intake_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_academic_calendar_events_intake_id ON public.academic_calendar_events USING btree (intake_id);


--
-- Name: idx_access_grants_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_access_grants_created_by_id ON public.access_grants USING btree (created_by_id);


--
-- Name: idx_access_grants_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_access_grants_institution_id ON public.access_grants USING btree (institution_id);


--
-- Name: idx_access_grants_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_access_grants_program_id ON public.access_grants USING btree (program_id);


--
-- Name: idx_access_grants_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_access_grants_user_id ON public.access_grants USING btree (user_id);


--
-- Name: idx_amendments_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_amendments_application ON public.application_amendments USING btree (application_id);


--
-- Name: idx_amendments_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_amendments_status ON public.application_amendments USING btree (status);


--
-- Name: idx_app_docs_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_app_docs_application ON public.application_documents USING btree (application_id);


--
-- Name: idx_app_docs_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_app_docs_status ON public.application_documents USING btree (verification_status);


--
-- Name: idx_app_docs_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_app_docs_type ON public.application_documents USING btree (document_type);


--
-- Name: idx_app_grades_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_app_grades_application ON public.application_grades USING btree (application_id);


--
-- Name: idx_app_grades_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_app_grades_subject ON public.application_grades USING btree (subject_id);


--
-- Name: idx_application_amendments_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_amendments_application_id ON public.application_amendments USING btree (application_id);


--
-- Name: idx_application_amendments_reviewed_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_amendments_reviewed_by ON public.application_amendments USING btree (reviewed_by);


--
-- Name: idx_application_conditions_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_conditions_application_id ON public.application_conditions USING btree (application_id);


--
-- Name: idx_application_conditions_verified_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_conditions_verified_by ON public.application_conditions USING btree (verified_by);


--
-- Name: idx_application_documents_app; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_documents_app ON public.application_documents USING btree (application_id);


--
-- Name: idx_application_documents_app_id_doc_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_documents_app_id_doc_type ON public.application_documents USING btree (application_id, document_type);


--
-- Name: idx_application_documents_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_documents_application_id ON public.application_documents USING btree (application_id);


--
-- Name: idx_application_documents_verified_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_documents_verified_by ON public.application_documents USING btree (verified_by);


--
-- Name: idx_application_drafts_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_drafts_application_id ON public.application_drafts USING btree (application_id);


--
-- Name: idx_application_drafts_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_drafts_user_id ON public.application_drafts USING btree (user_id);


--
-- Name: idx_application_grades_app; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_grades_app ON public.application_grades USING btree (application_id);


--
-- Name: idx_application_grades_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_grades_application_id ON public.application_grades USING btree (application_id);


--
-- Name: idx_application_grades_subject_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_grades_subject_id ON public.application_grades USING btree (subject_id);


--
-- Name: idx_application_interviews_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_interviews_application_id ON public.application_interviews USING btree (application_id);


--
-- Name: idx_application_interviews_created_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_interviews_created_by ON public.application_interviews USING btree (created_by);


--
-- Name: idx_application_interviews_updated_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_interviews_updated_by ON public.application_interviews USING btree (updated_by);


--
-- Name: idx_application_status_history_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_status_history_application_id ON public.application_status_history USING btree (application_id);


--
-- Name: idx_application_status_history_changed_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_application_status_history_changed_by ON public.application_status_history USING btree (changed_by);


--
-- Name: idx_applications_admin_feedback_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_admin_feedback_by ON public.applications USING btree (admin_feedback_by);


--
-- Name: idx_applications_assigned_reviewer_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_assigned_reviewer_id ON public.applications USING btree (assigned_reviewer_id);


--
-- Name: idx_applications_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_created ON public.applications USING btree (created_at DESC);


--
-- Name: idx_applications_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_created_at ON public.applications USING btree (created_at DESC);


--
-- Name: idx_applications_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_institution_id ON public.applications USING btree (institution_id);


--
-- Name: idx_applications_intake; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_intake ON public.applications USING btree (intake);


--
-- Name: idx_applications_intake_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_intake_id ON public.applications USING btree (intake_id);


--
-- Name: idx_applications_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_number ON public.applications USING btree (application_number);


--
-- Name: idx_applications_payment_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_payment_status ON public.applications USING btree (payment_status);


--
-- Name: idx_applications_payment_status_updated_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_payment_status_updated_at ON public.applications USING btree (payment_status, updated_at DESC);


--
-- Name: idx_applications_payment_verified_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_payment_verified_by ON public.applications USING btree (payment_verified_by);


--
-- Name: idx_applications_program; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_program ON public.applications USING btree (program);


--
-- Name: idx_applications_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_program_id ON public.applications USING btree (program_id);


--
-- Name: idx_applications_program_offering_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_program_offering_id ON public.applications USING btree (program_offering_id);


--
-- Name: idx_applications_public_tracking_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_public_tracking_code ON public.applications USING btree (public_tracking_code);


--
-- Name: idx_applications_reviewed_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_reviewed_by ON public.applications USING btree (reviewed_by);


--
-- Name: idx_applications_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_status ON public.applications USING btree (status);


--
-- Name: idx_applications_tracking_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_tracking_code ON public.applications USING btree (public_tracking_code);


--
-- Name: idx_applications_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_user ON public.applications USING btree (user_id);


--
-- Name: idx_applications_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_user_id ON public.applications USING btree (user_id);


--
-- Name: idx_applications_user_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_applications_user_status ON public.applications USING btree (user_id, status);


--
-- Name: idx_audit_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_action ON public.audit_logs USING btree (action);


--
-- Name: idx_audit_actor; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_actor ON public.audit_logs USING btree (actor_id);


--
-- Name: idx_audit_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_created ON public.audit_logs USING btree (created_at DESC);


--
-- Name: idx_audit_entity; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_entity ON public.audit_logs USING btree (entity_type, entity_id);


--
-- Name: idx_audit_logs_action_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_action_created_at ON public.audit_logs USING btree (action, created_at);


--
-- Name: idx_audit_logs_actor_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_actor_id ON public.audit_logs USING btree (actor_id);


--
-- Name: idx_audit_logs_entity_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_entity_created ON public.audit_logs USING btree (entity_type, created_at DESC);


--
-- Name: idx_audit_logs_entity_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_entity_id ON public.audit_logs USING btree (entity_id);


--
-- Name: idx_audit_logs_payment_entity_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_payment_entity_created_at ON public.audit_logs USING btree (entity_type, entity_id, created_at DESC) WHERE ((entity_type)::text = 'payment'::text);


--
-- Name: idx_audit_logs_retention; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_retention ON public.audit_logs USING btree (retention_category, created_at);


--
-- Name: idx_audit_logs_retention_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_audit_logs_retention_created ON public.audit_logs USING btree (retention_category, created_at);


--
-- Name: idx_automation_artifacts_automation_run_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_automation_artifacts_automation_run_id ON public.automation_artifacts USING btree (automation_run_id);


--
-- Name: idx_calendar_intake; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_calendar_intake ON public.academic_calendar_events USING btree (intake_id);


--
-- Name: idx_comm_templates_tenant_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_comm_templates_tenant_lookup ON public.communication_templates USING btree (institution_id, template_key, is_active, version);


--
-- Name: idx_conditions_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_conditions_application ON public.application_conditions USING btree (application_id);


--
-- Name: idx_conditions_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_conditions_status ON public.application_conditions USING btree (status);


--
-- Name: idx_course_req_program; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_course_req_program ON public.course_requirements USING btree (program_id);


--
-- Name: idx_course_req_subject; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_course_req_subject ON public.course_requirements USING btree (subject_id);


--
-- Name: idx_course_requirements_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_course_requirements_program_id ON public.course_requirements USING btree (program_id);


--
-- Name: idx_course_requirements_subject_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_course_requirements_subject_id ON public.course_requirements USING btree (subject_id);


--
-- Name: idx_csrf_tokens_token_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_csrf_tokens_token_hash ON public.csrf_tokens USING btree (token_hash);


--
-- Name: idx_csrf_tokens_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_csrf_tokens_user_id ON public.csrf_tokens USING btree (user_id);


--
-- Name: idx_csrf_tokens_user_id_expires_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_csrf_tokens_user_id_expires_at ON public.csrf_tokens USING btree (user_id, expires_at);


--
-- Name: idx_delivery_events_message_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_delivery_events_message_id ON public.delivery_events USING btree (message_id);


--
-- Name: idx_device_sessions_refresh_jti; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_device_sessions_refresh_jti ON public.device_sessions USING btree (refresh_jti) WHERE (refresh_jti IS NOT NULL);


--
-- Name: idx_device_sessions_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_device_sessions_user_id ON public.device_sessions USING btree (user_id);


--
-- Name: idx_documents_ecz_exam_number; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_documents_ecz_exam_number ON public.application_documents USING btree (ecz_exam_number) WHERE (ecz_exam_number IS NOT NULL);


--
-- Name: idx_drafts_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_drafts_active ON public.application_drafts USING btree (user_id, is_active) WHERE (is_active = true);


--
-- Name: idx_drafts_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_drafts_user ON public.application_drafts USING btree (user_id);


--
-- Name: idx_email_messages_thread_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_email_messages_thread_id ON public.email_messages USING btree (thread_id);


--
-- Name: idx_email_queue_priority; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_email_queue_priority ON public.email_queue USING btree (priority, created_at);


--
-- Name: idx_email_queue_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_email_queue_status ON public.email_queue USING btree (status);


--
-- Name: idx_error_logs_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_error_logs_created_at ON public.error_logs USING btree (created_at);


--
-- Name: idx_error_logs_source_level; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_error_logs_source_level ON public.error_logs USING btree (source, level);


--
-- Name: idx_fee_waivers_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fee_waivers_application_id ON public.fee_waivers USING btree (application_id);


--
-- Name: idx_fee_waivers_approved_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_fee_waivers_approved_by ON public.fee_waivers USING btree (approved_by);


--
-- Name: idx_idempotency_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_idempotency_created ON public.idempotency_keys USING btree (created_at);


--
-- Name: idx_institution_assets_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_assets_created_by_id ON public.institution_assets USING btree (created_by_id);


--
-- Name: idx_institution_assets_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_assets_institution_id ON public.institution_assets USING btree (institution_id);


--
-- Name: idx_institution_document_profiles_canonical_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_profiles_canonical_program_id ON public.institution_document_profiles USING btree (canonical_program_id);


--
-- Name: idx_institution_document_profiles_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_profiles_created_by_id ON public.institution_document_profiles USING btree (created_by_id);


--
-- Name: idx_institution_document_profiles_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_profiles_institution_id ON public.institution_document_profiles USING btree (institution_id);


--
-- Name: idx_institution_document_profiles_intake_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_profiles_intake_id ON public.institution_document_profiles USING btree (intake_id);


--
-- Name: idx_institution_document_profiles_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_profiles_program_id ON public.institution_document_profiles USING btree (program_id);


--
-- Name: idx_institution_document_templates_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_templates_created_by_id ON public.institution_document_templates USING btree (created_by_id);


--
-- Name: idx_institution_document_templates_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_document_templates_institution_id ON public.institution_document_templates USING btree (institution_id);


--
-- Name: idx_institution_domains_approved_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_domains_approved_by_id ON public.institution_domains USING btree (approved_by_id);


--
-- Name: idx_institution_domains_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_domains_created_by_id ON public.institution_domains USING btree (created_by_id);


--
-- Name: idx_institution_domains_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_domains_institution_id ON public.institution_domains USING btree (institution_id);


--
-- Name: idx_institution_domains_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_domains_status ON public.institution_domains USING btree (status);


--
-- Name: idx_institution_required_documents_canonical_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_required_documents_canonical_program_id ON public.institution_required_documents USING btree (canonical_program_id);


--
-- Name: idx_institution_required_documents_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_required_documents_institution_id ON public.institution_required_documents USING btree (institution_id);


--
-- Name: idx_institution_required_documents_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_institution_required_documents_program_id ON public.institution_required_documents USING btree (program_id);


--
-- Name: idx_intakes_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intakes_active ON public.intakes USING btree (is_active) WHERE (is_active = true);


--
-- Name: idx_intakes_deadline; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_intakes_deadline ON public.intakes USING btree (application_deadline);


--
-- Name: idx_interviews_app; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_interviews_app ON public.application_interviews USING btree (application_id);


--
-- Name: idx_interviews_scheduled; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_interviews_scheduled ON public.application_interviews USING btree (scheduled_at);


--
-- Name: idx_interviews_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_interviews_status ON public.application_interviews USING btree (status);


--
-- Name: idx_job_application_steps_job_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_job_application_steps_job_application_id ON public.job_application_steps USING btree (job_application_id);


--
-- Name: idx_job_applications_candidate_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_job_applications_candidate_id ON public.job_applications USING btree (candidate_id);


--
-- Name: idx_job_applications_job_posting_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_job_applications_job_posting_id ON public.job_applications USING btree (job_posting_id);


--
-- Name: idx_jobs_company_research_snapshots_company_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_company_research_snapshots_company_id ON public.jobs_company_research_snapshots USING btree (company_id);


--
-- Name: idx_jobs_decisions_candidate_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_decisions_candidate_id ON public.jobs_decisions USING btree (candidate_id);


--
-- Name: idx_jobs_decisions_job_posting_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_decisions_job_posting_id ON public.jobs_decisions USING btree (job_posting_id);


--
-- Name: idx_jobs_discovery_runs_source_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_discovery_runs_source_id ON public.jobs_discovery_runs USING btree (source_id);


--
-- Name: idx_jobs_match_scores_candidate_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_match_scores_candidate_id ON public.jobs_match_scores USING btree (candidate_id);


--
-- Name: idx_jobs_match_scores_job_posting_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_match_scores_job_posting_id ON public.jobs_match_scores USING btree (job_posting_id);


--
-- Name: idx_jobs_postings_company_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_postings_company_id ON public.jobs_postings USING btree (company_id);


--
-- Name: idx_jobs_postings_source_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_postings_source_id ON public.jobs_postings USING btree (source_id);


--
-- Name: idx_jobs_snapshots_job_posting_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_jobs_snapshots_job_posting_id ON public.jobs_snapshots USING btree (job_posting_id);


--
-- Name: idx_login_attempts_attempted_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_login_attempts_attempted_at ON public.login_attempts USING btree (attempted_at);


--
-- Name: idx_login_attempts_email_hash_attempted_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_login_attempts_email_hash_attempted_at ON public.login_attempts USING btree (email_hash, attempted_at);


--
-- Name: idx_notif_prefs_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notif_prefs_user ON public.user_notification_preferences USING btree (user_id);


--
-- Name: idx_notifications_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_created ON public.notifications USING btree (created_at DESC);


--
-- Name: idx_notifications_idempotency; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_idempotency ON public.notifications USING btree (idempotency_key);


--
-- Name: idx_notifications_unread; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_unread ON public.notifications USING btree (user_id, is_read) WHERE (is_read = false);


--
-- Name: idx_notifications_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_user ON public.notifications USING btree (user_id);


--
-- Name: idx_notifications_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_user_id ON public.notifications USING btree (user_id);


--
-- Name: idx_notifications_user_read; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_notifications_user_read ON public.notifications USING btree (user_id, is_read, created_at DESC);


--
-- Name: idx_outbox_events_aggregate; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outbox_events_aggregate ON public.outbox_events USING btree (aggregate_type, aggregate_id, created_at DESC);


--
-- Name: idx_outbox_events_channel_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outbox_events_channel_created ON public.outbox_events USING btree (channel, created_at DESC);


--
-- Name: idx_outbox_events_status_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outbox_events_status_created ON public.outbox_events USING btree (status, created_at DESC);


--
-- Name: idx_outreach_messages_campaign_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outreach_messages_campaign_id ON public.outreach_messages USING btree (campaign_id);


--
-- Name: idx_outreach_messages_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outreach_messages_contact_id ON public.outreach_messages USING btree (contact_id);


--
-- Name: idx_outreach_opportunities_contact_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_outreach_opportunities_contact_id ON public.outreach_opportunities USING btree (contact_id);


--
-- Name: idx_password_reset_tokens_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_password_reset_tokens_user_id ON public.password_reset_tokens USING btree (user_id);


--
-- Name: idx_password_reset_tokens_user_id_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_password_reset_tokens_user_id_created_at ON public.password_reset_tokens USING btree (user_id, created_at);


--
-- Name: idx_payments_app; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_app ON public.payments USING btree (application_id);


--
-- Name: idx_payments_app_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_app_status ON public.payments USING btree (application_id, status);


--
-- Name: idx_payments_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_application ON public.payments USING btree (application_id);


--
-- Name: idx_payments_application_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_application_id ON public.payments USING btree (application_id);


--
-- Name: idx_payments_application_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_application_status ON public.payments USING btree (application_id, status);


--
-- Name: idx_payments_lenco_reference_present; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_lenco_reference_present ON public.payments USING btree (lenco_reference) WHERE ((lenco_reference IS NOT NULL) AND ((lenco_reference)::text <> ''::text));


--
-- Name: idx_payments_ref; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_ref ON public.payments USING btree (transaction_reference);


--
-- Name: idx_payments_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_status ON public.payments USING btree (status);


--
-- Name: idx_payments_status_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_status_created ON public.payments USING btree (status, created_at);


--
-- Name: idx_payments_status_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_status_created_at ON public.payments USING btree (status, created_at);


--
-- Name: idx_payments_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_user ON public.payments USING btree (user_id);


--
-- Name: idx_payments_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_user_id ON public.payments USING btree (user_id);


--
-- Name: idx_payments_user_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_user_status ON public.payments USING btree (user_id, status);


--
-- Name: idx_payments_verified_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_payments_verified_by ON public.payments USING btree (verified_by);


--
-- Name: idx_profiles_email; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_profiles_email ON public.profiles USING btree (email);


--
-- Name: idx_profiles_role; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_profiles_role ON public.profiles USING btree (role);


--
-- Name: idx_prog_intakes_intake; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_prog_intakes_intake ON public.program_intakes USING btree (intake_id);


--
-- Name: idx_prog_intakes_program; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_prog_intakes_program ON public.program_intakes USING btree (program_id);


--
-- Name: idx_program_fees_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_program_fees_program_id ON public.program_fees USING btree (program_id);


--
-- Name: idx_program_intakes_intake; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_program_intakes_intake ON public.program_intakes USING btree (intake_id);


--
-- Name: idx_program_intakes_intake_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_program_intakes_intake_id ON public.program_intakes USING btree (intake_id);


--
-- Name: idx_program_intakes_program; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_program_intakes_program ON public.program_intakes USING btree (program_id);


--
-- Name: idx_program_intakes_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_program_intakes_program_id ON public.program_intakes USING btree (program_id);


--
-- Name: idx_programs_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_programs_active ON public.programs USING btree (is_active) WHERE (is_active = true);


--
-- Name: idx_programs_canonical_program_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_programs_canonical_program_id ON public.programs USING btree (canonical_program_id);


--
-- Name: idx_programs_code; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_programs_code ON public.programs USING btree (code);


--
-- Name: idx_programs_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_programs_institution_id ON public.programs USING btree (institution_id);


--
-- Name: idx_prt_token_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_prt_token_hash ON public.password_reset_tokens USING btree (token_hash);


--
-- Name: idx_prt_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_prt_user_id ON public.password_reset_tokens USING btree (user_id);


--
-- Name: idx_review_tasks_automation_run_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_review_tasks_automation_run_id ON public.review_tasks USING btree (automation_run_id);


--
-- Name: idx_sessions_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_active ON public.device_sessions USING btree (is_active) WHERE (is_active = true);


--
-- Name: idx_sessions_expires; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_expires ON public.device_sessions USING btree (expires_at);


--
-- Name: idx_sessions_token; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_token ON public.device_sessions USING btree (session_token);


--
-- Name: idx_sessions_user; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_sessions_user ON public.device_sessions USING btree (user_id);


--
-- Name: idx_settings_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_settings_category ON public.settings USING btree (category);


--
-- Name: idx_settings_key; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_settings_key ON public.settings USING btree (key);


--
-- Name: idx_settings_updated_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_settings_updated_by ON public.settings USING btree (updated_by);


--
-- Name: idx_status_history_app; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_status_history_app ON public.application_status_history USING btree (application_id);


--
-- Name: idx_status_history_app_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_status_history_app_created ON public.application_status_history USING btree (application_id, created_at DESC);


--
-- Name: idx_status_history_created; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_status_history_created ON public.application_status_history USING btree (created_at DESC);


--
-- Name: idx_subjects_active; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_subjects_active ON public.subjects USING btree (is_active) WHERE (is_active = true);


--
-- Name: idx_subjects_category; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_subjects_category ON public.subjects USING btree (category);


--
-- Name: idx_tenant_change_requests_institution_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_change_requests_institution_status ON public.tenant_change_requests USING btree (institution_id, status);


--
-- Name: idx_tenant_change_requests_requested_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_change_requests_requested_by ON public.tenant_change_requests USING btree (requested_by_id);


--
-- Name: idx_tenant_change_requests_reviewed_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_change_requests_reviewed_by ON public.tenant_change_requests USING btree (reviewed_by_id);


--
-- Name: idx_tenant_change_requests_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_change_requests_status ON public.tenant_change_requests USING btree (status);


--
-- Name: idx_tenant_onboarding_state; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_onboarding_state ON public.tenant_onboarding USING btree (state);


--
-- Name: idx_tenant_staff_invitations_institution_status; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_staff_invitations_institution_status ON public.tenant_staff_invitations USING btree (institution_id, status);


--
-- Name: idx_tenant_staff_invitations_membership; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_staff_invitations_membership ON public.tenant_staff_invitations USING btree (membership_id);


--
-- Name: idx_tenant_staff_invitations_profile; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_tenant_staff_invitations_profile ON public.tenant_staff_invitations USING btree (profile_id);


--
-- Name: idx_user_institution_memberships_created_by_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_institution_memberships_created_by_id ON public.user_institution_memberships USING btree (created_by_id);


--
-- Name: idx_user_institution_memberships_institution_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_institution_memberships_institution_id ON public.user_institution_memberships USING btree (institution_id);


--
-- Name: idx_user_institution_memberships_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_institution_memberships_user_id ON public.user_institution_memberships USING btree (user_id);


--
-- Name: idx_user_notification_preferences_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_notification_preferences_user_id ON public.user_notification_preferences USING btree (user_id);


--
-- Name: idx_user_permission_overrides_updated_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_permission_overrides_updated_at ON public.user_permission_overrides USING btree (updated_at DESC);


--
-- Name: idx_user_permission_overrides_updated_by; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_permission_overrides_updated_by ON public.user_permission_overrides USING btree (updated_by);


--
-- Name: idx_user_permission_overrides_user_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_user_permission_overrides_user_id ON public.user_permission_overrides USING btree (user_id);


--
-- Name: idx_waivers_application; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_waivers_application ON public.fee_waivers USING btree (application_id);


--
-- Name: idx_webhook_event_logs_reference; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_webhook_event_logs_reference ON public.webhook_event_logs USING btree (reference);


--
-- Name: idx_webhook_provider_event_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_webhook_provider_event_id ON public.webhook_event_logs USING btree ((((payload -> '_webhook_identity'::text) ->> 'provider_event_id'::text))) WHERE ((((payload -> '_webhook_identity'::text) ->> 'provider_event_id'::text) IS NOT NULL) AND (((payload -> '_webhook_identity'::text) ->> 'provider_event_id'::text) <> ''::text));


--
-- Name: idx_webhook_reference_event_processed; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_webhook_reference_event_processed ON public.webhook_event_logs USING btree (reference, event_type, processed);


--
-- Name: institution_domains_approved_by_id_a86d8225; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX institution_domains_approved_by_id_a86d8225 ON public.institution_domains USING btree (approved_by_id);


--
-- Name: institution_domains_created_by_id_45d9dcc1; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX institution_domains_created_by_id_45d9dcc1 ON public.institution_domains USING btree (created_by_id);


--
-- Name: programs_canonical_program_id_0a4d4e8d; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX programs_canonical_program_id_0a4d4e8d ON public.programs USING btree (canonical_program_id);


--
-- Name: uq_institution_domains_active_hostname; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_institution_domains_active_hostname ON public.institution_domains USING btree (lower((hostname)::text)) WHERE ((status)::text = 'active'::text);


--
-- Name: uq_migration_history_migration_name; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_migration_history_migration_name ON public.migration_history USING btree (migration_name);


--
-- Name: uq_payments_one_active_per_application; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_payments_one_active_per_application ON public.payments USING btree (application_id) WHERE ((application_id IS NOT NULL) AND ((status)::text = ANY ((ARRAY['pending'::character varying, 'deferred'::character varying])::text[])));


--
-- Name: uq_payments_receipt_number; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_payments_receipt_number ON public.payments USING btree (receipt_number) WHERE ((receipt_number IS NOT NULL) AND ((receipt_number)::text <> ''::text));


--
-- Name: uq_payments_transaction_reference_present; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_payments_transaction_reference_present ON public.payments USING btree (transaction_reference) WHERE ((transaction_reference IS NOT NULL) AND ((transaction_reference)::text <> ''::text));


--
-- Name: uq_program_fee_active; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_program_fee_active ON public.program_fees USING btree (program_id, fee_type, residency_category) WHERE (is_active = true);


--
-- Name: uq_tenant_change_requests_idempotency_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tenant_change_requests_idempotency_key ON public.tenant_change_requests USING btree (idempotency_key) WHERE (idempotency_key IS NOT NULL);


--
-- Name: uq_tenant_onboarding_idempotency_key; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tenant_onboarding_idempotency_key ON public.tenant_onboarding USING btree (idempotency_key) WHERE (idempotency_key IS NOT NULL);


--
-- Name: uq_tenant_onboarding_institution; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tenant_onboarding_institution ON public.tenant_onboarding USING btree (institution_id);


--
-- Name: uq_tenant_staff_invitations_pending_email; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tenant_staff_invitations_pending_email ON public.tenant_staff_invitations USING btree (institution_id, lower(email)) WHERE ((status)::text = 'pending'::text);


--
-- Name: uq_tenant_staff_invitations_token_hash; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_tenant_staff_invitations_token_hash ON public.tenant_staff_invitations USING btree (token_hash) WHERE (token_hash IS NOT NULL);


--
-- Name: uq_webhook_processed_reference_event; Type: INDEX; Schema: public; Owner: -
--

CREATE UNIQUE INDEX uq_webhook_processed_reference_event ON public.webhook_event_logs USING btree (reference, event_type) WHERE (processed IS TRUE);


--
-- Name: audit_logs prevent_audit_logs_modification; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER prevent_audit_logs_modification BEFORE DELETE OR UPDATE ON public.audit_logs FOR EACH ROW EXECUTE FUNCTION public.prevent_audit_modification();


--
-- Name: applications set_application_defaults_trigger; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER set_application_defaults_trigger BEFORE INSERT OR UPDATE ON public.applications FOR EACH ROW EXECUTE FUNCTION public.set_application_defaults();


--
-- Name: application_documents update_application_documents_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_application_documents_updated_at BEFORE UPDATE ON public.application_documents FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: application_drafts update_application_drafts_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_application_drafts_updated_at BEFORE UPDATE ON public.application_drafts FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: application_interviews update_application_interviews_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_application_interviews_updated_at BEFORE UPDATE ON public.application_interviews FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: applications update_applications_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_applications_updated_at BEFORE UPDATE ON public.applications FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: device_sessions update_device_sessions_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_device_sessions_updated_at BEFORE UPDATE ON public.device_sessions FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: intakes update_intakes_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_intakes_updated_at BEFORE UPDATE ON public.intakes FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: notifications update_notifications_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_notifications_updated_at BEFORE UPDATE ON public.notifications FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: payments update_payments_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_payments_updated_at BEFORE UPDATE ON public.payments FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: profiles update_profiles_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_profiles_updated_at BEFORE UPDATE ON public.profiles FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: programs update_programs_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_programs_updated_at BEFORE UPDATE ON public.programs FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: settings update_settings_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_settings_updated_at BEFORE UPDATE ON public.settings FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: user_notification_preferences update_user_notification_preferences_updated_at; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER update_user_notification_preferences_updated_at BEFORE UPDATE ON public.user_notification_preferences FOR EACH ROW EXECUTE FUNCTION public.update_updated_at_column();


--
-- Name: academic_calendar_events academic_calendar_events_intake_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.academic_calendar_events
    ADD CONSTRAINT academic_calendar_events_intake_id_fkey FOREIGN KEY (intake_id) REFERENCES public.intakes(id) ON DELETE CASCADE;


--
-- Name: access_grants access_grants_created_by_id_86b4f595_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.access_grants
    ADD CONSTRAINT access_grants_created_by_id_86b4f595_fk_profiles_id FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: access_grants access_grants_institution_id_21aa3853_fk_institutions_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.access_grants
    ADD CONSTRAINT access_grants_institution_id_21aa3853_fk_institutions_id FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: access_grants access_grants_program_id_5393ceea_fk_programs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.access_grants
    ADD CONSTRAINT access_grants_program_id_5393ceea_fk_programs_id FOREIGN KEY (program_id) REFERENCES public.programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: access_grants access_grants_user_id_d36eb091_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.access_grants
    ADD CONSTRAINT access_grants_user_id_d36eb091_fk_profiles_id FOREIGN KEY (user_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: admin_saved_filters admin_saved_filters_institution_id_d4659152_fk_institutions_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_saved_filters
    ADD CONSTRAINT admin_saved_filters_institution_id_d4659152_fk_institutions_id FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: admin_saved_filters admin_saved_filters_user_id_e5755adb_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.admin_saved_filters
    ADD CONSTRAINT admin_saved_filters_user_id_e5755adb_fk_profiles_id FOREIGN KEY (user_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: application_amendments application_amendments_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_amendments
    ADD CONSTRAINT application_amendments_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_amendments application_amendments_reviewed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_amendments
    ADD CONSTRAINT application_amendments_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES public.profiles(id);


--
-- Name: application_conditions application_conditions_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_conditions
    ADD CONSTRAINT application_conditions_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_conditions application_conditions_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_conditions
    ADD CONSTRAINT application_conditions_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.profiles(id);


--
-- Name: application_documents application_document_supersedes_id_593bd1d4_fk_applicati; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_documents
    ADD CONSTRAINT application_document_supersedes_id_593bd1d4_fk_applicati FOREIGN KEY (supersedes_id) REFERENCES public.application_documents(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: application_documents application_documents_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_documents
    ADD CONSTRAINT application_documents_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_documents application_documents_uploaded_by_24bbcb8f_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_documents
    ADD CONSTRAINT application_documents_uploaded_by_24bbcb8f_fk_profiles_id FOREIGN KEY (uploaded_by) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: application_documents application_documents_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_documents
    ADD CONSTRAINT application_documents_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.profiles(id);


--
-- Name: application_drafts application_drafts_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_drafts
    ADD CONSTRAINT application_drafts_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id);


--
-- Name: application_drafts application_drafts_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_drafts
    ADD CONSTRAINT application_drafts_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: application_grades application_grades_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_grades
    ADD CONSTRAINT application_grades_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_grades application_grades_subject_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_grades
    ADD CONSTRAINT application_grades_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.subjects(id);


--
-- Name: application_interviews application_interviews_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_interviews
    ADD CONSTRAINT application_interviews_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_interviews application_interviews_created_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_interviews
    ADD CONSTRAINT application_interviews_created_by_fkey FOREIGN KEY (created_by) REFERENCES public.profiles(id);


--
-- Name: application_interviews application_interviews_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_interviews
    ADD CONSTRAINT application_interviews_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.profiles(id);


--
-- Name: application_status_history application_status_history_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_status_history
    ADD CONSTRAINT application_status_history_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: application_status_history application_status_history_changed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.application_status_history
    ADD CONSTRAINT application_status_history_changed_by_fkey FOREIGN KEY (changed_by) REFERENCES public.profiles(id);


--
-- Name: applications applications_admin_feedback_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_admin_feedback_by_fkey FOREIGN KEY (admin_feedback_by) REFERENCES public.profiles(id);


--
-- Name: applications applications_assigned_reviewer_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_assigned_reviewer_id_fkey FOREIGN KEY (assigned_reviewer_id) REFERENCES public.profiles(id);


--
-- Name: applications applications_institution_id_077f3535_fk_institutions_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_institution_id_077f3535_fk_institutions_id FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_intake_id_4e1a53f9_fk_intakes_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_intake_id_4e1a53f9_fk_intakes_id FOREIGN KEY (intake_id) REFERENCES public.intakes(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_payment_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_payment_verified_by_fkey FOREIGN KEY (payment_verified_by) REFERENCES public.profiles(id);


--
-- Name: applications applications_program_id_ec5c9b7b_fk_canonical_programs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_program_id_ec5c9b7b_fk_canonical_programs_id FOREIGN KEY (program_id) REFERENCES public.canonical_programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_program_offering_id_faed250f_fk_programs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_program_offering_id_faed250f_fk_programs_id FOREIGN KEY (program_offering_id) REFERENCES public.programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: applications applications_reviewed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_reviewed_by_fkey FOREIGN KEY (reviewed_by) REFERENCES public.profiles(id);


--
-- Name: applications applications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.applications
    ADD CONSTRAINT applications_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: audit_logs audit_logs_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.profiles(id);


--
-- Name: automation_artifacts automation_artifacts_automation_run_id_0a67e2ba_fk_automatio; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.automation_artifacts
    ADD CONSTRAINT automation_artifacts_automation_run_id_0a67e2ba_fk_automatio FOREIGN KEY (automation_run_id) REFERENCES public.automation_runs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: course_requirements course_requirements_program_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.course_requirements
    ADD CONSTRAINT course_requirements_program_id_fkey FOREIGN KEY (program_id) REFERENCES public.programs(id) ON DELETE CASCADE;


--
-- Name: course_requirements course_requirements_subject_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.course_requirements
    ADD CONSTRAINT course_requirements_subject_id_fkey FOREIGN KEY (subject_id) REFERENCES public.subjects(id);


--
-- Name: csrf_tokens csrf_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.csrf_tokens
    ADD CONSTRAINT csrf_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: delivery_events delivery_events_message_id_6bd507aa_fk_email_messages_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.delivery_events
    ADD CONSTRAINT delivery_events_message_id_6bd507aa_fk_email_messages_id FOREIGN KEY (message_id) REFERENCES public.email_messages(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: device_sessions device_sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.device_sessions
    ADD CONSTRAINT device_sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: document_upload_stages document_upload_stag_application_id_f0a28fa7_fk_applicati; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_upload_stages
    ADD CONSTRAINT document_upload_stag_application_id_f0a28fa7_fk_applicati FOREIGN KEY (application_id) REFERENCES public.applications(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: document_upload_stages document_upload_stag_document_id_5f8b7226_fk_applicati; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_upload_stages
    ADD CONSTRAINT document_upload_stag_document_id_5f8b7226_fk_applicati FOREIGN KEY (document_id) REFERENCES public.application_documents(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: document_verification_events document_verificatio_application_id_448164c6_fk_applicati; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_verification_events
    ADD CONSTRAINT document_verificatio_application_id_448164c6_fk_applicati FOREIGN KEY (application_id) REFERENCES public.applications(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: document_verification_events document_verificatio_document_id_cdc1e3a9_fk_applicati; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.document_verification_events
    ADD CONSTRAINT document_verificatio_document_id_cdc1e3a9_fk_applicati FOREIGN KEY (document_id) REFERENCES public.application_documents(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: email_messages email_messages_thread_id_48ed9c7d_fk_email_threads_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.email_messages
    ADD CONSTRAINT email_messages_thread_id_48ed9c7d_fk_email_threads_id FOREIGN KEY (thread_id) REFERENCES public.email_threads(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: fee_waivers fee_waivers_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fee_waivers
    ADD CONSTRAINT fee_waivers_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE CASCADE;


--
-- Name: fee_waivers fee_waivers_approved_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fee_waivers
    ADD CONSTRAINT fee_waivers_approved_by_fkey FOREIGN KEY (approved_by) REFERENCES public.profiles(id);


--
-- Name: institution_assets institution_assets_created_by_id_4bce650e_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_assets
    ADD CONSTRAINT institution_assets_created_by_id_4bce650e_fk_profiles_id FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_assets institution_assets_institution_id_f3c4e5ff_fk_institutions_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_assets
    ADD CONSTRAINT institution_assets_institution_id_f3c4e5ff_fk_institutions_id FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_profiles institution_document_canonical_program_id_25a71644_fk_canonical; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_canonical_program_id_25a71644_fk_canonical FOREIGN KEY (canonical_program_id) REFERENCES public.canonical_programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_profiles institution_document_created_by_id_0c4f49ae_fk_profiles_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_created_by_id_0c4f49ae_fk_profiles_ FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_templates institution_document_created_by_id_f27c1d5e_fk_profiles_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_templates
    ADD CONSTRAINT institution_document_created_by_id_f27c1d5e_fk_profiles_ FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_profiles institution_document_institution_id_a9057650_fk_instituti; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_institution_id_a9057650_fk_instituti FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_templates institution_document_institution_id_c055938b_fk_instituti; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_templates
    ADD CONSTRAINT institution_document_institution_id_c055938b_fk_instituti FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_profiles institution_document_profiles_intake_id_fc850807_fk_intakes_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_profiles_intake_id_fc850807_fk_intakes_id FOREIGN KEY (intake_id) REFERENCES public.intakes(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_document_profiles institution_document_program_id_1c6e2ef6_fk_programs_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_document_profiles
    ADD CONSTRAINT institution_document_program_id_1c6e2ef6_fk_programs_ FOREIGN KEY (program_id) REFERENCES public.programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_domains institution_domains_approved_by_id_a86d8225_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_domains
    ADD CONSTRAINT institution_domains_approved_by_id_a86d8225_fk_profiles_id FOREIGN KEY (approved_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_domains institution_domains_created_by_id_45d9dcc1_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_domains
    ADD CONSTRAINT institution_domains_created_by_id_45d9dcc1_fk_profiles_id FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_domains institution_domains_institution_id_34bb2b3e_fk_institutions_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_domains
    ADD CONSTRAINT institution_domains_institution_id_34bb2b3e_fk_institutions_id FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_required_documents institution_required_canonical_program_id_fb1216b9_fk_canonical; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_required_documents
    ADD CONSTRAINT institution_required_canonical_program_id_fb1216b9_fk_canonical FOREIGN KEY (canonical_program_id) REFERENCES public.canonical_programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_required_documents institution_required_institution_id_54bf7c9d_fk_instituti; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_required_documents
    ADD CONSTRAINT institution_required_institution_id_54bf7c9d_fk_instituti FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: institution_required_documents institution_required_program_id_57183e26_fk_programs_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.institution_required_documents
    ADD CONSTRAINT institution_required_program_id_57183e26_fk_programs_ FOREIGN KEY (program_id) REFERENCES public.programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: job_application_steps job_application_step_job_application_id_a930a579_fk_job_appli; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_application_steps
    ADD CONSTRAINT job_application_step_job_application_id_a930a579_fk_job_appli FOREIGN KEY (job_application_id) REFERENCES public.job_applications(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: job_applications job_applications_candidate_id_82926a5a_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_applications
    ADD CONSTRAINT job_applications_candidate_id_82926a5a_fk_profiles_id FOREIGN KEY (candidate_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: job_applications job_applications_job_posting_id_05abe56e_fk_jobs_postings_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.job_applications
    ADD CONSTRAINT job_applications_job_posting_id_05abe56e_fk_jobs_postings_id FOREIGN KEY (job_posting_id) REFERENCES public.jobs_postings(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_company_research_snapshots jobs_company_researc_company_id_ef2441a9_fk_jobs_comp; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_company_research_snapshots
    ADD CONSTRAINT jobs_company_researc_company_id_ef2441a9_fk_jobs_comp FOREIGN KEY (company_id) REFERENCES public.jobs_companies(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_decisions jobs_decisions_candidate_id_61e9eb94_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_decisions
    ADD CONSTRAINT jobs_decisions_candidate_id_61e9eb94_fk_profiles_id FOREIGN KEY (candidate_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_decisions jobs_decisions_job_posting_id_5d53957e_fk_jobs_postings_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_decisions
    ADD CONSTRAINT jobs_decisions_job_posting_id_5d53957e_fk_jobs_postings_id FOREIGN KEY (job_posting_id) REFERENCES public.jobs_postings(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_discovery_runs jobs_discovery_runs_source_id_0e8889c5_fk_jobs_sources_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_discovery_runs
    ADD CONSTRAINT jobs_discovery_runs_source_id_0e8889c5_fk_jobs_sources_id FOREIGN KEY (source_id) REFERENCES public.jobs_sources(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_match_scores jobs_match_scores_candidate_id_4283d2ed_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_match_scores
    ADD CONSTRAINT jobs_match_scores_candidate_id_4283d2ed_fk_profiles_id FOREIGN KEY (candidate_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_match_scores jobs_match_scores_job_posting_id_8704ed3d_fk_jobs_postings_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_match_scores
    ADD CONSTRAINT jobs_match_scores_job_posting_id_8704ed3d_fk_jobs_postings_id FOREIGN KEY (job_posting_id) REFERENCES public.jobs_postings(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_postings jobs_postings_company_id_cca539dc_fk_jobs_companies_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_postings
    ADD CONSTRAINT jobs_postings_company_id_cca539dc_fk_jobs_companies_id FOREIGN KEY (company_id) REFERENCES public.jobs_companies(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_postings jobs_postings_source_id_6fec2a7d_fk_jobs_sources_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_postings
    ADD CONSTRAINT jobs_postings_source_id_6fec2a7d_fk_jobs_sources_id FOREIGN KEY (source_id) REFERENCES public.jobs_sources(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: jobs_snapshots jobs_snapshots_job_posting_id_279779c4_fk_jobs_postings_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.jobs_snapshots
    ADD CONSTRAINT jobs_snapshots_job_posting_id_279779c4_fk_jobs_postings_id FOREIGN KEY (job_posting_id) REFERENCES public.jobs_postings(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: notifications notifications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: outreach_messages outreach_messages_campaign_id_71eb5afc_fk_outreach_campaigns_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_messages
    ADD CONSTRAINT outreach_messages_campaign_id_71eb5afc_fk_outreach_campaigns_id FOREIGN KEY (campaign_id) REFERENCES public.outreach_campaigns(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: outreach_messages outreach_messages_contact_id_e12c130a_fk_outreach_contacts_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_messages
    ADD CONSTRAINT outreach_messages_contact_id_e12c130a_fk_outreach_contacts_id FOREIGN KEY (contact_id) REFERENCES public.outreach_contacts(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: outreach_opportunities outreach_opportuniti_contact_id_975acb50_fk_outreach_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.outreach_opportunities
    ADD CONSTRAINT outreach_opportuniti_contact_id_975acb50_fk_outreach_ FOREIGN KEY (contact_id) REFERENCES public.outreach_contacts(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: password_reset_tokens password_reset_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: payment_fee_quotes payment_fee_quotes_application_id_7083dc1d_fk_applications_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_fee_quotes
    ADD CONSTRAINT payment_fee_quotes_application_id_7083dc1d_fk_applications_id FOREIGN KEY (application_id) REFERENCES public.applications(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: payment_fee_quotes payment_fee_quotes_fee_schedule_id_595ec4d6_fk_program_fees_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_fee_quotes
    ADD CONSTRAINT payment_fee_quotes_fee_schedule_id_595ec4d6_fk_program_fees_id FOREIGN KEY (fee_schedule_id) REFERENCES public.program_fees(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: payment_fee_quotes payment_fee_quotes_payment_id_64022590_fk_payments_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_fee_quotes
    ADD CONSTRAINT payment_fee_quotes_payment_id_64022590_fk_payments_id FOREIGN KEY (payment_id) REFERENCES public.payments(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: payment_fee_quotes payment_fee_quotes_program_offering_id_6a6419fa_fk_programs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payment_fee_quotes
    ADD CONSTRAINT payment_fee_quotes_program_offering_id_6a6419fa_fk_programs_id FOREIGN KEY (program_offering_id) REFERENCES public.programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: payments payments_application_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_application_id_fkey FOREIGN KEY (application_id) REFERENCES public.applications(id) ON DELETE SET NULL;


--
-- Name: payments payments_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id);


--
-- Name: payments payments_verified_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.payments
    ADD CONSTRAINT payments_verified_by_fkey FOREIGN KEY (verified_by) REFERENCES public.profiles(id);


--
-- Name: program_fees program_fees_program_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_fees
    ADD CONSTRAINT program_fees_program_id_fkey FOREIGN KEY (program_id) REFERENCES public.programs(id) ON DELETE CASCADE;


--
-- Name: program_intakes program_intakes_intake_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_intakes
    ADD CONSTRAINT program_intakes_intake_id_fkey FOREIGN KEY (intake_id) REFERENCES public.intakes(id) ON DELETE CASCADE;


--
-- Name: program_intakes program_intakes_program_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.program_intakes
    ADD CONSTRAINT program_intakes_program_id_fkey FOREIGN KEY (program_id) REFERENCES public.programs(id) ON DELETE CASCADE;


--
-- Name: programs programs_canonical_program_id_0a4d4e8d_fk_canonical_programs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.programs
    ADD CONSTRAINT programs_canonical_program_id_0a4d4e8d_fk_canonical_programs_id FOREIGN KEY (canonical_program_id) REFERENCES public.canonical_programs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: programs programs_institution_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.programs
    ADD CONSTRAINT programs_institution_id_fkey FOREIGN KEY (institution_id) REFERENCES public.institutions(id);


--
-- Name: review_tasks review_tasks_automation_run_id_c9388bb1_fk_automation_runs_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.review_tasks
    ADD CONSTRAINT review_tasks_automation_run_id_c9388bb1_fk_automation_runs_id FOREIGN KEY (automation_run_id) REFERENCES public.automation_runs(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: settings settings_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.settings
    ADD CONSTRAINT settings_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.profiles(id);


--
-- Name: tenant_change_requests tenant_change_requests_institution_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_change_requests
    ADD CONSTRAINT tenant_change_requests_institution_id_fk FOREIGN KEY (institution_id) REFERENCES public.institutions(id) NOT VALID;


--
-- Name: tenant_change_requests tenant_change_requests_requested_by_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_change_requests
    ADD CONSTRAINT tenant_change_requests_requested_by_id_fk FOREIGN KEY (requested_by_id) REFERENCES public.profiles(id) NOT VALID;


--
-- Name: tenant_change_requests tenant_change_requests_reviewed_by_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_change_requests
    ADD CONSTRAINT tenant_change_requests_reviewed_by_id_fk FOREIGN KEY (reviewed_by_id) REFERENCES public.profiles(id) NOT VALID;


--
-- Name: tenant_onboarding tenant_onboarding_created_by_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_onboarding
    ADD CONSTRAINT tenant_onboarding_created_by_id_fk FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) NOT VALID;


--
-- Name: tenant_onboarding tenant_onboarding_institution_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_onboarding
    ADD CONSTRAINT tenant_onboarding_institution_id_fk FOREIGN KEY (institution_id) REFERENCES public.institutions(id) NOT VALID;


--
-- Name: tenant_staff_invitations tenant_staff_invitations_institution_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_staff_invitations
    ADD CONSTRAINT tenant_staff_invitations_institution_id_fk FOREIGN KEY (institution_id) REFERENCES public.institutions(id) NOT VALID;


--
-- Name: tenant_staff_invitations tenant_staff_invitations_invited_by_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_staff_invitations
    ADD CONSTRAINT tenant_staff_invitations_invited_by_id_fk FOREIGN KEY (invited_by_id) REFERENCES public.profiles(id) NOT VALID;


--
-- Name: tenant_staff_invitations tenant_staff_invitations_membership_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_staff_invitations
    ADD CONSTRAINT tenant_staff_invitations_membership_id_fk FOREIGN KEY (membership_id) REFERENCES public.user_institution_memberships(id) NOT VALID;


--
-- Name: tenant_staff_invitations tenant_staff_invitations_profile_id_fk; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tenant_staff_invitations
    ADD CONSTRAINT tenant_staff_invitations_profile_id_fk FOREIGN KEY (profile_id) REFERENCES public.profiles(id) NOT VALID;


--
-- Name: user_institution_memberships user_institution_mem_created_by_id_ecbdfb52_fk_profiles_; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_institution_memberships
    ADD CONSTRAINT user_institution_mem_created_by_id_ecbdfb52_fk_profiles_ FOREIGN KEY (created_by_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: user_institution_memberships user_institution_mem_institution_id_2d93b3a4_fk_instituti; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_institution_memberships
    ADD CONSTRAINT user_institution_mem_institution_id_2d93b3a4_fk_instituti FOREIGN KEY (institution_id) REFERENCES public.institutions(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: user_institution_memberships user_institution_memberships_user_id_8af220f3_fk_profiles_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_institution_memberships
    ADD CONSTRAINT user_institution_memberships_user_id_8af220f3_fk_profiles_id FOREIGN KEY (user_id) REFERENCES public.profiles(id) DEFERRABLE INITIALLY DEFERRED;


--
-- Name: user_notification_preferences user_notification_preferences_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_notification_preferences
    ADD CONSTRAINT user_notification_preferences_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;


--
-- Name: user_permission_overrides user_permission_overrides_updated_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_permission_overrides
    ADD CONSTRAINT user_permission_overrides_updated_by_fkey FOREIGN KEY (updated_by) REFERENCES public.profiles(id) ON DELETE SET NULL;


--
-- Name: user_permission_overrides user_permission_overrides_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.user_permission_overrides
    ADD CONSTRAINT user_permission_overrides_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.profiles(id) ON DELETE CASCADE;

--
-- migration_history rows (task 6.1). The capture recorded the migration names
-- only, so checksum and applied_at are NULL; apply_sql_migrations reads only
-- migration_name. The search_path is empty here (preamble), so the table is
-- schema-qualified, and the id comes from its own sequence.
--

INSERT INTO public.migration_history (migration_name, applied_at, checksum, notes) VALUES
    ('001_extensions.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('002_core_schema.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('003_supporting_tables.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('004_functions.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('005_triggers.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('006_data_migration.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('007_password_reset.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('008_notification_idempotency.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('009_document_migration_log.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('010_user_permission_overrides.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('011_payment_review_indexes.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_18_expand_application_status_columns.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_18_hot_query_indexes.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_19_seed_communication_templates.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_22_device_sessions_refresh_jti.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_22_fk_index_backfill.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_22_migration_history_extend.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('2026_05_22_migration_history_reconcile.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('V2_013_PROF_COUNTRY', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_audit_remediation_indexes.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_audit_retention_category.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_csrf_tokens_table.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_idempotency_and_status_history.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_login_attempts_table.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_password_reset_tokens_table.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('add_version_and_nationality.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('application_number_sequences.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('backfill_application_documents_from_legacy_urls.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('backfill_profiles_sex_lowercase.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('data_cleanup_round4.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('drop_dead_columns_and_tables.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('drop_redundant_indexes.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('fix_forensic_analysis_round2.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('lenco_payment_integration.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('normalize_data.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('normalize_data_corrected.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('payment_hardening_indexes.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('payment_hardening_preflight.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('register_ghost_migrations.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('schema_cleanup_device_session_default.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('schema_cleanup_drop_stale_columns.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('seed_and_normalize_data.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('seed_program_intakes_and_requirements.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured'),
    ('system_actor_seed.sql', NULL, NULL, 'Spec B task 6.1 baseline: recorded in the Neon default branch migration_history (read-only capture 2026-11-21); checksum and applied_at not captured');

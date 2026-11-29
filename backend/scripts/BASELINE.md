# The verified baseline schema (`00_full_schema.sql`)

Spec B (`.kiro/specs/platform-simplification-and-polish/`) task 6.1, design section 7,
Requirement 7.2. This file records how `00_full_schema.sql` was made, what was checked,
and every difference between it and what the repository's own SQL produces. The full
difference lists are generated into [`BASELINE-differences.md`](BASELINE-differences.md).

Production parity is **Unverified** until task 6.8, which needs the new production host.

## 1. What the file is

- **Source.** The Neon authoring database (project `wild-bar-37055823`), default branch,
  captured read-only on 2026-11-21 with `pg_dump` 17.10 against server 17.12:
  `--schema-only --no-owner --no-privileges`, plus the 44 `migration_name` values in its
  `migration_history`.
- **No Neon branch.** The design asks for a dump of a fresh branch. On 2026-11-20 the owner
  directed that all testing happens on this device with no Neon writes, so the capture was
  taken read-only from the default branch and no branch id exists. Everything below was
  verified locally on `postgres:17` (17.12) and `postgres:17-alpine` (17.10, the harness and
  production image).
- **What was removed from the dump, and nothing else** (design section 7 point 3):
  1. the two psql meta-command lines (`\restrict` and `\unrestrict`), which a database cursor
     cannot execute;
  2. the trailing `-- PostgreSQL database dump complete` comment block, so the file ends with
     a statement (a comment-only tail would reach psycopg2 as "can't execute an empty query");
  3. the 37 table-of-contents entries of the `neon_auth` schema (Neon Auth's own tables: the
     schema, 9 tables, 13 constraints, 6 foreign keys, 8 indexes), which no application code
     uses and no project table references.
  The preamble, including `SELECT pg_catalog.set_config('search_path', '', false);`, is
  unchanged. The loaders close the connection after the load for that reason.
- **Why not `--schema=public`, as the design names.** Measured on a copy of the capture loaded
  into a local `postgres:17`: a `--schema=public` dump starts with `CREATE SCHEMA public;`,
  which fails on any empty database (`ERROR: schema "public" already exists`), and it drops the
  three extensions (`pg_stat_statements`, `pgcrypto`, `uuid-ossp`) the real database has. The
  filtered file was compared with `pg_dump 17.12 --exclude-schema=neon_auth` of the same loaded
  copy: the same 561 statements in the same order. The only textual difference is how the two
  server versions print `= ANY (...)` inside six CHECK and index definitions (17.12 against the
  capture's 17.10); the deparsed expressions are equal.
- **Rows.** `migration_history` holds the 44 captured names. Their `checksum` and `applied_at`
  were not captured, so they are NULL; `apply_sql_migrations` reads only `migration_name`. The
  capture has no `django_*` or `auth_*` table, so it has no `django_migrations` rows and
  `migrate --noinput` creates Django's own tables (design section 7 point 1, the documented
  fallback: no project table references them).

## 2. The acceptance run (task 6.1)

On an empty `postgres:17` database, each step in its own session:

| Step | Result |
|---|---|
| `psql -v ON_ERROR_STOP=1 -f 00_full_schema.sql` | exit 0; 78 tables, 44 `migration_history` rows |
| `python manage.py migrate --noinput` | exit 0; `admin`, `auth`, `contenttypes`, `sessions` migrations applied |
| `python manage.py apply_sql_migrations` | exit 0; 35 of 48 scripts pending and applied at the capture's repository commit `4bca0ca27` (51 with task 6.5's three scripts) |
| `python manage.py apply_sql_migrations` again | "All ... migrations already applied. Nothing to do." |

The same file also loads into `postgres:17-alpine` (17.10) with all three extensions.

## 3. Which scripts the baseline already holds

- **13 repository scripts** are named in the capture's history, so they are not re-run:
  the seven `2026_05_*` scripts, `application_number_sequences.sql`,
  `backfill_application_documents_from_legacy_urls.sql`, `backfill_profiles_sex_lowercase.sql`,
  `schema_cleanup_device_session_default.sql`, `schema_cleanup_drop_stale_columns.sql` and
  `system_actor_seed.sql`.
- **35 repository scripts** are not in it (Neon lags the repository; design section 7, edge
  cases): every `2026_06_*` to `2026_11_*` script, `application_number_sequences_race_safe.sql`
  and `perf_idx_applications_status_submitted_at.sql`. They run on top of the baseline, in
  filename order, and they all succeed.
- **31 history names have no file** in the repository: `001_extensions.sql` to
  `011_payment_review_indexes.sql`, `V2_013_PROF_COUNTRY`, and the undated `add_*`,
  `normalize_*`, `data_cleanup_round4.sql`, `drop_*`, `fix_forensic_analysis_round2.sql`,
  `lenco_payment_integration.sql`, `payment_hardening_*`, `register_ghost_migrations.sql`,
  `seed_*` scripts. They predate the repository's script directory or were removed from it
  (`payment_hardening_indexes.sql` and `payment_hardening_preflight.sql` live in `applied/`).
  `apply_sql_migrations` ignores a history row with no file.
- **Data the baseline does not carry.** The capture is schema-only, so rows that
  history-recorded scripts seeded are absent from a database built this way: the system actor
  (`system_actor_seed.sql`) and the communication templates of
  `2026_05_19_seed_communication_templates.sql`. `harness_bootstrap` re-runs the idempotent
  system-actor seed (task 6.6). Templates fall back to their defaults when a row is missing.
  The subject catalogue comes from `2026_07_25_01_canonical_subject_catalog.sql`, which runs.

## 4. Every difference, and why it exists

Three comparisons, each with the `schema_manifest --diff` tool of admissions-v2 task 3.1. Each
item of each comparison is listed in [`BASELINE-differences.md`](BASELINE-differences.md);
this section explains each category.

### Comparison A: the Neon branch against the same database after the 35 scripts (86 failures, 76 warnings)

This is what the repository changes on top of Neon.

- `extra_table` (12): Django's own 10 tables (`migrate`), plus the two remediation ledgers the
  scripts create (`canonical_assignment_exceptions`, `payment_orphan_exceptions`).
- `extra_column` (1), `check_constraint_changed` (20), `foreign_key_changed` (10),
  `unique_constraint_changed` (1), `missing_unique_constraint` (1), `missing_index` (1),
  `extra_index` (41), `extra_foreign_key` (36): the 2026-06 to 2026-08 tenant, canonical
  assignment, payment and document scripts doing what they say (the quarantine column, the
  NOT VALID foreign keys validated, the global template-key unique switched to the tenant
  scoped one, the payments foreign key reconciled to CASCADE, the new indexes).
- `column_changed` (4): the three snapshot widenings of `2026_08_13_01` and `2026_08_15_01`,
  and the `canonical_programs.id` default of `2026_06_08_00`.
- `extra_migration` (35): the 35 scripts' history rows.

### Comparison B: baseline plus scripts against the repository's from-empty SQL (589 failures, 79 warnings)

The repository's previous from-empty path (admissions-v2 task 13.1, section 5) loaded the
**model-generated** `00_full_schema.sql`, then `2026_05_22_migration_history_extend.sql`, then
all scripts with `--allow-non-additive`. It never matched any real database (13.1 reported
628 differences against Neon). The categories:

- **Pre-repository objects** that no repository script creates: the 14 `BEFORE` triggers
  (`missing_trigger`) and the three trigger functions they call, the three extensions
  (`missing_extension`), seven CHECK constraints such as `application_grades_grade_check` and
  `application_interviews_mode_check` (`missing_check_constraint`), and named indexes (`idx_*`
  and `uq_*`: 124 of the 139 `missing_index`).
- **Two naming schemes for keys and indexes.** Django names a foreign key
  `<table>_<column>_<hash>_fk_<target>_id` and makes it `DEFERRABLE INITIALLY DEFERRED`, and
  names an index `<table>_<column>_<hash>`; the hand-written and pre-repository ones are
  `<table>_<column>_fkey` (immediate) and `idx_<table>_<column>`. Many of
  `missing_foreign_key` (80), `extra_foreign_key` (42) and `extra_index` (79; 77 of them
  Django-named) are the same column covered under the other scheme; the rest are keys or
  indexes only one side has. Neon holds both kinds. Several tables that the 2026-06 to
  2026-08 scripts create were already on Neon before those scripts were recorded there, with
  Django's names and deferral, which indicates they were created from the models (Unverified:
  Neon keeps no record of it); the scripts' `CREATE TABLE IF NOT EXISTS` then kept that shape.
- **Defaults** (229 of the 256 `column_changed`): the real tables carry `DEFAULT now()`,
  `DEFAULT gen_random_uuid()` and boolean defaults that model-generated DDL never emits, and
  some tables that Neon got from the models lack the defaults the scripts declare.
- **Types** (16 of `column_changed`): ten `timestamp without time zone` columns (now converted,
  section 5), `course_requirements.weight numeric(3,2)`, `idempotency_keys.request_hash
  character(64)`, `profiles.country` unbounded `character varying`, and Django's `bigint` ids on
  three `auth_*` link tables against the generated file's `integer`.
- **Nullability** (11 of `column_changed`): Neon columns that are NOT NULL where the models say
  nullable, and tables Neon got from the models whose timestamps are nullable where the
  scripts say NOT NULL.
- **Legacy columns** (`missing_column`, 8): the seven unmapped inline payment columns on
  `applications` registered in `apps/common/legacy_columns.py`, and an eighth,
  `receipt_number`, which no repository file named before this task and which is now
  registered there too.
- `missing_table` (1): `django_migrations`, which the from-empty path never created.
- `missing_migration` (29) and the two truncated checksums 13.1 noted: the history rows of
  section 3.

### Comparison C: baseline plus scripts against the model-built test database (628 failures, 32 warnings)

What the backend tests never saw before task 6.2: every pre-repository trigger, function,
CHECK and named index, the real foreign keys (none deferred), the remediation ledgers, and the
type and nullability differences of comparison B. Task 6.5 records what each exposed.

## 5. What task 6.5 changed because of these differences

Idempotent scripts, each with a rollback sibling. Two are additive; the first is the one
deliberate exception to the additive-only rule (decided 2026-11-21 under the owner's full
approval):

- `2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql`: the ten
  `timestamp without time zone` columns become `timestamptz`, read as UTC
  (`USING <column> AT TIME ZONE 'UTC'`). On the naive columns every enrollment confirmation
  raised "can't subtract offset-naive and offset-aware datetimes". **Exception to
  additive-only:** a column type change, carried by a `-- migration:allow-non-additive:` waiver
  on its first line. It changes no stored instant and each column can be converted back with the
  same reading (the rollback file gives the statement). It only touches a column that is still
  naive, runs in one transaction after `SET LOCAL lock_timeout = '10s'`, and rewrites each table
  it alters under an ACCESS EXCLUSIVE lock, so it belongs at the new server's first boot, after
  the restore and before traffic.
- `2026_11_22_02_fk_covering_indexes.sql`: plain `CREATE INDEX IF NOT EXISTS` btree indexes on
  the five foreign-key columns with none (the FK_Index_Invariant of
  production-schema-reconciliation R5.1), in the runner's transaction; the rollback drops them
  with `DROP INDEX IF EXISTS`.
- `2026_11_22_03_widen_checks_to_product_values.sql`: `application_interviews_mode_check` also
  allows `'virtual'`, the mode the product and its frontend use, and
  `program_fees_fee_type_check` also allows `'late_application'`, the fee type the
  late-submission gate reads. Both value sets are registered in `docs/canonical-truth-map.md`
  ("Interview modes", "Program fee types"; `'late_application'` is reserved, with no write path
  and no payment path) and drift-guarded by `tests/integration/test_check_value_sets_6_5.py`.

Model and code changes, with no schema change: the models now name the real column types and
nullability (`apps/common/model_fields.py`, `Application.assignment_quarantined`,
`MigrationHistory.checksum` and `notes`), and the two audit writers open a savepoint inside a
caller's transaction, so a refused audit row no longer aborts it. The test changes are listed
under task 6.5 in `tasks.md`.

## 6. Regenerating this file

Not from the models: `generate_full_schema.py` only prints model DDL for drift comparison.
Capture a verified database with `pg_dump` 17, `--schema-only --no-owner --no-privileges
--exclude-schema=neon_auth`, plus the `migration_history` names; strip the meta-command lines
and the trailing comment block; then repeat section 2 and the three comparisons, and update
this file and the header of `00_full_schema.sql`.

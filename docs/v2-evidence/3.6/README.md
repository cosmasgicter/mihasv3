# Task 3.6 Evidence — Migration history generated from real databases

> Raw evidence artefacts were removed from the tree on 2026-11-09; they remain in git history at commit `f19289a4d1e2`. Paths named below that point at them resolve at https://github.com/cosmasgicter/mihasv3/tree/f19289a4d1e2ad539bc667ab1649356049d7f8e2/docs/v2-evidence.

**Spec:** `.kiro/specs/admissions-v2-canonical-rebuild/`
**Task:** 3.6 Generate migration history from real databases
**Requirements:** R1.5, R15.8
**Findings:** DATA-09, GOV-05
**Candidate base commit:** `bae29a28d9657f288b3339062adb31285959c966` (task-3.6
tool/test files are working-tree additions — this task does not commit).
**Schema fingerprint (release DB):**
`sha256:c76274e991f2e88285b55b8e8bdbe6eb6ec0e59e6054f6aac3e539cf5a5a5e9b`
(re-emitted 2026-12-01 by the fixall-2026-11-30 run, F3.8, after a comment-only
correction to `2026_11_22_03_widen_checks_to_product_values.sql`; see the regeneration
log at the foot of this file. Before that `sha256:c16ea54b…`, re-emitted 2026-12-01 by
the same run, F2.12, which added `2026_11_30_01_student_number_race_safe.sql`. Before
that `sha256:9db91753…`, re-emitted 2026-11-30 by the same run, F1.5,
after `2026_07_16_02_canonical_assignment_backfill.sql` was made trigger-safe. Before
that `sha256:333340c2…`, re-emitted
2026-11-29 by the finish-2026-11-21 run, W4, after Spec B task 6.5 changed
`2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql` and
`2026_11_22_02_fk_covering_indexes.sql`.
Before that `sha256:3da11bf9…`, re-emitted the same day after student-journey-repair
task 3.15 changed `2026_11_02_01_repair_document_snapshot_presence.sql`. Before that `sha256:2ce3f084…`,
re-emitted 2026-11-22 when Spec B task 6.1 made `00_full_schema.sql` the verified
Neon baseline; before that `sha256:c6fc93729…`, re-emitted 2026-11-21 by the
finish-2026-11-21 run, problem 4, which added
`application_number_sequences_race_safe.sql`. Before that `sha256:a021666c5395…`, re-emitted 2026-11-08 by
student-journey-repair task 3.15, which added
`2026_11_02_01_repair_document_snapshot_presence.sql`. Before that `sha256:771c69eaf448…`, the
task-3.1 manifest fingerprint of the fresh-from-empty canonical-committed-path DB;
re-emitted 2026-08-15 by 13.6 remediation item **M4** — see the regeneration log
at the foot of this file for the two earlier fingerprints and why each moved).

> **This directory is the single current evidence link for migration-history
> truth.** It supersedes the hand-maintained `backend/scripts/MIGRATION_HISTORY.md`
> mirror (which stopped at the 2026-05 scripts / "40 rows", the exact DATA-09 gap)
> and the contradictory migration-completion claims in
> `docs/multi-tenant-beanola-progress.md`. Both now point here rather than
> carrying their own drifting migration lists.

---

## 1. What was built

A migration-history report **generated from a live database** (not hand-typed),
plus a **real, runnable freshness test** that breaks the build when the report
drifts from the migration scripts on disk.

| Artifact | Path | Purpose |
|---|---|---|
| Reusable module | `backend/apps/common/migration_history_report.py` | Projects a task-3.1 schema manifest into a migration-history report (ids/checksums/applied_at + June-2026+ tag), links the schema fingerprint, records a **non-secret** `host=… db=…` identity; pure freshness/completeness/secret checks. |
| Management command | `backend/apps/common/management/commands/migration_history_report.py` | `--emit` (from the Django connection or a read-only `--dsn-env` DSN), `--from-report --markdown`, `--check-freshness [--against-db]`. |
| Freshness test (required evidence) | `backend/tests/unit/test_migration_history_report_freshness.py` | 31 pure tests: stale-report detection, completeness (R15.8 fields), secret-leak guard, and a build-breaking guard that the committed release report stays fresh vs the current on-disk scripts. |
| Property tests | `backend/tests/property/test_migration_history_report_properties.py` | 3 Hypothesis properties over the pure freshness engine (no DB, no skips). |

The report reuses task 3.1's `apps.common.schema_manifest` as the single source
of the migration rows and the schema fingerprint (design §15.1), so it is
deterministic and never re-queries the database on its own.

---

## 2. Generated reports

| Report | Source DB | June 2026+ rows | Freshness |
|---|---|---|---|
| `migration-history.release.json` / `.md` | fresh-from-empty local Postgres built from `00_full_schema.sql` + `apply_sql_migrations` (the canonical committed path), identity `host=127.0.0.1 db=v2_mig_history_m4` | **32 of 46** | **OK** — covers every June-2026+ script on disk (0 findings) |
| `migration-history.neon-default.json` / `.md` | Neon authoring default branch, read-only, identity `host=ep-dawn-unit-…-pooler.c-3.us-east-1.aws.neon.tech db=neondb` | **0 of 44** | **STALE by design** — 16 findings (`freshness.neon-default.json`) |

Every June-2026+ row in the release report carries a full 64-char sha256
checksum and an `applied_at` timestamp (R15.8). The reports carry only a
non-secret `host=… db=…` identity — never a DSN, user, or password
(`find_secret_leaks` is asserted clean in the test and re-run in the freshness
gate).

### Why the Neon-default report is legitimately stale
The Neon default branch is the **authoring** database (`infrastructure.md`). Its
`migration_history` stops at `2026_07_12 schema_cleanup_*` and records **zero**
June-2026+ tenant/canonical scripts — those were proven on a Neon *branch*
(`br-tiny-bonus-ahz81bof`) and applied to production, but applying them to the
Neon default branch is a separate operator step. The freshness checker correctly
reports the Neon-default report as stale (16 June-2026+ scripts on disk, none in
that DB). This is honest drift the tool is built to surface — not a tool bug —
and it is the same DATA-09 condition, captured from a real database instead of a
stale hand-written doc. The **release** report is the fresh, canonical-committed-
path record used as the release evidence.

### Production report — operator-gated (not fabricated)
Production is the self-hosted EC2 Docker `mihas-postgres-1`, reachable only via
SSH + `docker compose exec` and not reachable from this environment. Capture it
read-only from the box, then render/gate locally:

```bash
# On the EC2 host — read-only migration_history dump
ssh -i /home/cosmas/Downloads/mihasapplication2026.pem ubuntu@<ec2-host>
cd ~/mihas
docker compose -f docker-compose.prod.yml exec -T postgres bash -lc \
  'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -t -c \
   "SELECT migration_name FROM migration_history ORDER BY 1;"'
# — or, with backend/ available in the container, emit the full report read-only:
#   PROD_DSN=... python manage.py migration_history_report \
#     --emit prod.json --label production --dsn-env PROD_DSN
```

---

## 3. Freshness test + results (the required "freshness test")

The freshness test is **real and runnable in the V2 CI profile — no skip, no
staging credential gate.** Its logic is DB-free (pure functions over report
fixtures + the committed artifact + the on-disk script list), so it runs in the
SQLite fast suite and on Postgres identically.

| Run | Command | Result |
|---|---|---|
| Freshness unit test | `DJANGO_SETTINGS_MODULE=config.settings.test pytest tests/unit/test_migration_history_report_freshness.py` | **31 passed** |
| Freshness property test | `… pytest tests/property/test_migration_history_report_properties.py` | **3 passed** |
| Command, release report | `manage.py migration_history_report --check-freshness docs/v2-evidence/3.6/migration-history.release.json` | **FRESHNESS OK** (16 June+ rows, links `sha256:0d8a44ee…`, no secrets) — `raw/freshness-release.txt` |
| Command, neon-default report | `… --check-freshness docs/v2-evidence/3.6/migration-history.neon-default.json` | **FRESHNESS FAIL: 16 findings** (expected; authoring branch) — `raw/freshness-neon-default.txt` |

It proves the two things task 3.6 requires:

1. **It fails when the report is stale** — a June-2026+ script on disk that is
   absent from the report is flagged (`test_stale_report_missing_june_migration_is_flagged`,
   `test_report_omitting_all_june_migrations_flags_each`), plus incomplete-report
   and secret-leak guards.
2. **The committed release report stays fresh** — `test_committed_release_report_is_fresh_and_complete`
   / `…covers_every_june_plus_script_on_disk` re-verify the committed
   `migration-history.release.json` against the *current* on-disk scripts, so
   adding a June-2026+ migration without regenerating the report breaks the build
   with the offending filename.

---

## 4. Files in this directory

| File | Contents |
|---|---|
| `migration-history.release.json` / `.md` | Generated report from the fresh-from-empty canonical-committed-path DB (authoritative release record). |
| `migration-history.neon-default.json` / `.md` | Generated report from the Neon authoring default branch (read-only; legitimately stale). |
| `freshness.release.json` | `--check-freshness` findings for the release report: `ok: true`, 0 findings. |
| `freshness.neon-default.json` | `--check-freshness` findings for the Neon-default report: `ok: false`, 16 findings. |
| `raw/commit.txt` | Candidate commit + branch. |
| `raw/fresh-from-empty-apply.log` | `apply_sql_migrations` output that built the release DB (30 scripts applied). |
| `raw/freshness-release.txt` / `raw/freshness-neon-default.txt` | Raw command output for both freshness runs. |
| `raw/neon-default-migration_history.txt` | Read-only Neon default-branch `migration_history` dump (44 rows, 0 June+). |

---

## 5. Reproduction

```bash
cd backend
VENV=./.venv/bin/python

# release (fresh-from-empty canonical committed path). Since Spec B task 6.1
# (2026-11-22) 00_full_schema.sql is the verified Neon baseline, and the path is
# the one the test session and harness_bootstrap use: load it, migrate, apply.
# Before that it was the model-generated snapshot, then
# 2026_05_22_migration_history_extend.sql, then apply_sql_migrations
# --allow-non-additive.
createdb v2_mig_history_3_6
psql -v ON_ERROR_STOP=1 -d v2_mig_history_3_6 -f scripts/00_full_schema.sql
DATABASE_URL="postgres:///v2_mig_history_3_6" DJANGO_SETTINGS_MODULE=config.settings.dev \
  $VENV manage.py migrate --noinput
DATABASE_URL="postgres:///v2_mig_history_3_6" DJANGO_SETTINGS_MODULE=config.settings.dev \
  $VENV manage.py apply_sql_migrations                             # raw/fresh-from-empty-apply.log
DATABASE_URL="postgres:///v2_mig_history_3_6" DJANGO_SETTINGS_MODULE=config.settings.dev \
  $VENV manage.py migration_history_report \
    --emit ../docs/v2-evidence/3.6/migration-history.release.json \
    --label release-canonical-committed-path \
    --markdown ../docs/v2-evidence/3.6/migration-history.release.md

# neon default branch (read-only DSN in an env var; never printed)
export NEON_DSN=$(grep -E '^DATABASE_URL=' .env | cut -d= -f2- | tr -d '"')
DJANGO_SETTINGS_MODULE=config.settings.test $VENV manage.py migration_history_report \
  --emit ../docs/v2-evidence/3.6/migration-history.neon-default.json \
  --label neon-default-branch --dsn-env NEON_DSN \
  --markdown ../docs/v2-evidence/3.6/migration-history.neon-default.md

# freshness gate (pure; no DB)
DJANGO_SETTINGS_MODULE=config.settings.test $VENV manage.py migration_history_report \
  --check-freshness ../docs/v2-evidence/3.6/migration-history.release.json \
  --report ../docs/v2-evidence/3.6/freshness.release.json

# freshness test
DJANGO_SETTINGS_MODULE=config.settings.test $VENV -m pytest \
  tests/unit/test_migration_history_report_freshness.py \
  tests/property/test_migration_history_report_properties.py
```

---

## Regeneration log

The freshness gate is deliberately unforgiving: any June-2026+ script that lands on
disk without the release report being regenerated fails
`tests/unit/test_migration_history_report_freshness.py`. That is the gate working,
and it means the report is re-emitted by whichever task next touches `scripts/`.

| Date (UTC) | Regenerated by | June+ rows | Why |
|---|---|---|---|
| 2026-07-22 | task **3.6** (original) | 16 of 32 | initial release report |
| 2026-08-05 | task **7.3** | 25 of 39 | five June+ scripts had accumulated on disk unrecorded — `2026_07_24_01_application_draft_name.sql`, `2026_07_25_01_canonical_subject_catalog.sql`, `2026_07_26_01_document_evidence_lifecycle.sql`, `2026_07_30_01_payment_fee_quotes.sql` (four other in-flight lanes) plus 7.3's own `2026_07_26_02_document_current_slot_alignment.sql`. Regenerated from a fresh-from-empty Postgres via the documented canonical path, so all 39 rows carry a real checksum and `applied_at` from a database that genuinely applied them in sweep order. |

The 2026-08-05 regeneration also re-proves something the report alone does not
state: **every additive committed script still applies cleanly from an empty
database in filename order** — `00_full_schema.sql` →
`2026_05_22_migration_history_extend.sql` → sweep, zero failures. Two of the 39
on-disk scripts stay pending by design: `schema_cleanup_drop_stale_columns.sql`
carries a `DROP COLUMN` and the additive-only lint refuses it without an explicit
`--allow-non-additive` operator review (neither is June-2026+, so freshness is
unaffected). See `docs/v2-evidence/7.3/README.md` §6.7 for that run's context.
| 2026-08-15 | task **13.6** remediation item **M4** | 32 of 46 | **seven** June+ scripts had accumulated on disk unrecorded, and the count had been reported and deliberately not cleared four times running — 3 when 13.1/L1-L4 measured it, 5 after L2-L3 (§6.2), 6 after L7-L8 (§4.5), 7 after M1-M2 (§6.1). Every one of those batches declined for the *same* good reason: this file is task 3.6's Required_Evidence, and regenerating it would have absorbed other lanes' omissions into one lane's evidence. 13.6 §18.1 therefore made the regeneration its own lane item, so it happens **once, deliberately, and attributed**. Regenerated from a fresh-from-empty throwaway local Postgres (`v2_mig_history_m4`, `127.0.0.1:5433`) by the documented canonical path in §5 — `00_full_schema.sql` → `2026_05_22_migration_history_extend.sql` → `apply_sql_migrations --allow-non-additive` — so all 48 rows carry a real 64-char checksum and an `applied_at` from a database that genuinely applied them in sweep order. Raw: [`../13.6/remediation/M4-M5-M6/raw/`](../13.6/remediation/M4-M5-M6/raw/) `10`–`16`. |

The 2026-08-15 regeneration re-proves the same property the 2026-08-05 one did,
on a script set that has grown by seven: **every additive committed script still
applies cleanly from an empty database in filename order** — `00_full_schema.sql`
→ `2026_05_22_migration_history_extend.sql` → sweep, **46 applied, 0 failures**
([`raw/11`](../13.6/remediation/M4-M5-M6/raw/11-m4-fresh-build.txt)). Unlike the
2026-08-05 run, nothing stayed pending: `schema_cleanup_drop_stale_columns.sql`
and `schema_cleanup_device_session_default.sql` both applied under the same
explicit `--allow-non-additive` operator review §5 documents, so the additive-only
lint's refusal is a *default*, not a permanent exclusion.

Two of the 48 rows — `payment_hardening_indexes.sql` and
`payment_hardening_preflight.sql` — are not in `forward_scripts_on_disk` at all:
they are seeded into `migration_history` by `00_full_schema.sql` itself rather
than applied by the sweep. Recorded because a reader comparing 48 against 46
would otherwise have to work it out. In the other direction the set is exact:
**0 forward scripts on disk have no row**, which is a stronger statement than
freshness alone makes (freshness only gates the June-2026+ subset).

`backend/scripts/00_full_schema.sql` was **not** regenerated, and could not be by
any committed path. Its guard is terminal in every branch — including *with* the
operator attestation, which returns *"guard reached: regeneration of
00_full_schema.sql is intentionally an operator step (pg_dump --schema-only from
the attested canonical DB)"*. All three branches were run and the file's sha256
and mtime are unchanged afterwards
([`raw/15`](../13.6/remediation/M4-M5-M6/raw/15-m4-full-schema-guard.txt)). It
still declares `"intake" varchar(100)` where the model and the column are now
255, which is what L2-L3 §6.2 and M1-M2 §6.2 recorded; the fresh-from-empty
database built *from* it measures **255** on all three snapshot columns, because
the sweep applies the widen on top — so the snapshot being one number stale has
no runtime effect, and the next operator regeneration picks it up.

### Regeneration 2026-11-08 (student-journey-repair task 3.15)

The release report was re-emitted by the §5 reproduction, unchanged in method,
on a fresh database `v2_mig_history_sjr` in the throwaway local Postgres 17
container (the earlier runs used Postgres 16.14, so the fingerprint moves for
that reason as well as for the new script). `apply_sql_migrations
--allow-non-additive` applied 47 scripts including the new data-only, idempotent
`2026_11_02_01_repair_document_snapshot_presence.sql`; the report now has 49 rows
(33 June 2026+), `--check-freshness` reports FRESHNESS OK, and
`test_migration_history_report_freshness.py` passes (31). The neon-default report
was not regenerated (no Neon access in that run).

### Regeneration 2026-11-21 (finish-2026-11-21, problem 4)

Re-emitted by the §5 reproduction, unchanged in method, on a fresh database
`v2_mig_history_w1` in a throwaway local Postgres 16.14 container:
`00_full_schema.sql` → `2026_05_22_migration_history_extend.sql` →
`apply_sql_migrations --allow-non-additive`, which applied **48 of 48** pending
scripts with 0 failures, including the new
`application_number_sequences_race_safe.sql` immediately after
`application_number_sequences.sql`; a second run reported "All 48 migrations
already applied". The report now has **50** rows (33 June 2026+);
`--check-freshness` reports FRESHNESS OK. The new script is undated on purpose
(its header explains why: a dated name would sort before the script whose
function body it replaces, so on a database built from empty the old body would
win), so the freshness gate does not require it; the report was re-emitted anyway
so `forward_scripts_on_disk` stays exact. Every existing row's checksum is
unchanged; the fingerprint moves only because the migration list gained a row.
The neon-default report was not regenerated (no Neon access in this run).

### Regeneration 2026-11-22 (finish-2026-11-21, Spec B tasks 6.1 and 6.5)

Re-emitted because task 6.1 replaced `00_full_schema.sql` with the verified Neon
baseline and task 6.5 added three June 2026+ scripts
(`2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql`,
`2026_11_22_02_fk_covering_indexes.sql`,
`2026_11_22_03_widen_checks_to_product_values.sql`). The §5 path changed with the
file, as the code block above now says: on a fresh database `v2_mig_history_w4` in
the throwaway local Postgres 17.12 container, `psql -v ON_ERROR_STOP=1` loaded the
baseline, `migrate --noinput` created Django's tables, and `apply_sql_migrations`
applied **38 of 51** scripts with 0 failures and no `--allow-non-additive` (the
baseline's history already names the 13 others, including the two
`schema_cleanup_*` scripts that needed it); a second run reported "All 51
migrations already applied". The report now has **82** rows (36 June 2026+): the
baseline's 44 history names, whose checksum and `applied_at` the capture did not
record, so they are NULL (none is June 2026+, so freshness does not require them),
and the 38 applied rows. `--check-freshness` reports FRESHNESS OK. The fingerprint
moves to `sha256:2ce3f084…` because the schema is now the real one; see
`backend/scripts/BASELINE.md` for how it differs from the model-generated file.
The neon-default report was not regenerated (no Neon access in this run).

### Regeneration 2026-11-29 (finish-2026-11-21, W4: student-journey-repair task 3.15)

Re-emitted by the same §5 path on a fresh `v2_mig_history_w4` (local Postgres
17.12) because task 3.15 changed
`2026_11_02_01_repair_document_snapshot_presence.sql`: it now turns off the two
BEFORE triggers on `applications` for its two UPDATEs (decided 2026-11-21 under
the owner's full approval). `apply_sql_migrations` applied 38 of 51 scripts with
0 failures, and a second run reported "All 51 migrations already applied". The
report still has **82** rows (36 June 2026+), and the only checksum that changed
is that script's, `ea8180f93446…` to `909c72cb64ac…`. No database outside this
machine recorded the old checksum: the Neon capture's migration history does not
name the script, and production has been offline since before the script was
added. `--check-freshness` reports FRESHNESS OK. The fingerprint moves to
`sha256:3da11bf9…` with that checksum and the new `applied_at` values.


### Regeneration 2026-11-29, second (finish-2026-11-21, W4: Spec B task 6.5 conditions)

Re-emitted by the same §5 path because two task 6.5 scripts changed under the conditions
decided 2026-11-21 under the owner's full approval:
`2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql` now converts with
`USING <column> AT TIME ZONE 'UTC'` after `SET LOCAL lock_timeout`, and carries a
`-- migration:allow-non-additive:` waiver (the sweep prints it), and
`2026_11_22_02_fk_covering_indexes.sql` is now a plain, transactional `CREATE INDEX IF NOT
EXISTS`. Still 82 rows (36 June 2026+); the only checksums that changed are those two
(`9629c1714028…` to `921e1dc6d498…`, `0452508dcdfe…` to `8575b825d238…`). Neither script is
in the Neon capture's migration history or on any database outside this machine.
`--check-freshness` reports FRESHNESS OK, and the fingerprint moves to `sha256:333340c2…`.
### Regeneration 2026-11-30 (fixall-2026-11-30, F1.5: the canonical-assignment backfill)
Re-emitted by the same §5 path on a fresh `v2_mig_history_f1` (local Postgres 17.10)
because `2026_07_16_02_canonical_assignment_backfill.sql` now runs its statements in one
DO block with the two BEFORE triggers on `applications` turned off, as the task 3.15
repair does (decided 2026-11-30 under the owner's full approval). `migrate --noinput`
created Django's tables, `apply_sql_migrations` applied 38 of 51 scripts with 0 failures,
and a second run reported "All 51 migrations already applied". Still 82 rows (36 June
2026+); the only checksum that changed is that script's, `92d8d09e3d75…` to
`a44f4b4ac2b6…`. No database outside this machine recorded the old checksum: the Neon
capture's migration history does not name the script, and it was added after the old
server's last successful deploy. `--check-freshness` reports FRESHNESS OK, and the
fingerprint moves to `sha256:9db91753…`.
### Regeneration 2026-12-01 (fixall-2026-11-30, F2.12: the race-safe student-number helper)
Re-emitted by the same §5 path on a fresh `v2_mig_history_f2` (local Postgres 17.10)
because `2026_11_30_01_student_number_race_safe.sql` is a new June 2026+ script: it
redefines `next_student_number` so concurrent first use of a new (code, year) sequence
no longer fails in every caller but one, as `application_number_sequences_race_safe.sql`
did for `next_application_number` (decided 2026-11-30 under the owner's full approval).
`migrate --noinput` created Django's tables, `apply_sql_migrations` applied 39 of 52
scripts with 0 failures, and a second run reported "All 52 migrations already applied".
The report now has **83** rows (37 June 2026+); the one added row is that script's
(checksum `25b8d5d945fd…`), and no other checksum changed. `--check-freshness` reports
FRESHNESS OK, and the fingerprint moves to `sha256:c16ea54b…`.
### Regeneration 2026-12-01 (fixall-2026-11-30, F3.8: a corrected comment in `2026_11_22_03`)
Re-emitted by the same §5 path on a fresh `v2_mig_history_f3` (local Postgres 17.10)
because the first sentence of the header of `2026_11_22_03_widen_checks_to_product_values.sql`
said both CHECKs refused "a value the product writes", which is wrong for
`late_application` (reserved, no write path); only that comment changed. The runner
records a sha256 of the whole file, so its checksum moves from `1a924bd315d1…` to
`3eba1243a85c…`. `apply_sql_migrations` applied 39 of 52 scripts with 0 failures and a
second run reported "All 52 migrations already applied". Still 83 rows (37 June 2026+),
and that checksum is the only one that changed; the fingerprint moves to
`sha256:c76274e9…` because it hashes each migration's name and checksum with the schema
shape, which is unchanged. No database outside this machine recorded the old checksum:
the Neon capture's migration history does not name the script, and the old server has
been offline since about 2026-10-09, before the script was written (2026-11-22). A
database that applied the old file keeps its recorded checksum and applies nothing
again, because nothing compares a recorded checksum with the file (measured on a
throwaway database: "All 52 migrations already applied. Nothing to do.", recorded
`1a924bd315d1…` against the file's `3eba1243a85c…`). `--check-freshness` reports
FRESHNESS OK.

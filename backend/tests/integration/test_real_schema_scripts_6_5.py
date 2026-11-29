"""Two of the real-schema scripts of Spec B task 6.5, on the SQL-built database.

* ``2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql`` converts ten
  ``timestamp`` columns to ``timestamptz`` with ``USING <col> AT TIME ZONE 'UTC'``,
  a deliberate, waived exception to additive-only (decided 2026-11-21 under the
  owner's full approval). The stored values are UTC wall-clock times, so the
  conversion must read them as UTC whatever the session's own time zone is, and
  a second run must change nothing.
* ``2026_11_22_02_fk_covering_indexes.sql`` adds five FK covering indexes with a
  plain ``CREATE INDEX IF NOT EXISTS``, applied in the runner's transaction.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

import pytest
from django.db import connection, transaction

from apps.common.management.commands.apply_sql_migrations import (
    _find_non_additive_violations,
    _has_concurrently,
    _non_additive_waiver_reason,
)
from tests.tenant_fixtures import build_intake

pytestmark = pytest.mark.django_db

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
TIMESTAMPTZ = SCRIPTS / "2026_11_22_01_timestamptz_for_naive_timestamp_columns.sql"
FK_INDEXES = SCRIPTS / "2026_11_22_02_fk_covering_indexes.sql"
CONVERTED = (
    ("academic_calendar_events", "created_at"),
    ("application_amendments", "created_at"),
    ("application_amendments", "reviewed_at"),
    ("application_conditions", "created_at"),
    ("application_conditions", "met_at"),
    ("application_conditions", "updated_at"),
    ("applications", "enrollment_confirmation_deadline"),
    ("communication_templates", "created_at"),
    ("communication_templates", "updated_at"),
    ("fee_waivers", "created_at"),
)
FK_INDEX_COLUMNS = {
    "idx_document_upload_stages_document_id": ("document_upload_stages", "document_id"),
    "idx_payment_fee_quotes_fee_schedule_id": ("payment_fee_quotes", "fee_schedule_id"),
    "idx_payment_fee_quotes_program_offering_id": ("payment_fee_quotes", "program_offering_id"),
    "idx_tenant_onboarding_created_by_id": ("tenant_onboarding", "created_by_id"),
    "idx_tenant_staff_invitations_invited_by_id": ("tenant_staff_invitations", "invited_by_id"),
}


def _run(path: Path) -> None:
    """Run a script the way the runner's transactional path does."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(path.read_text())


def _data_type(table: str, column: str) -> str:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = %s AND column_name = %s",
            [table, column],
        )
        return cursor.fetchone()[0]


class TestTimestamptzConversion:
    def test_the_ten_columns_are_timestamptz(self):
        assert {(t, c): _data_type(t, c) for t, c in CONVERTED} == {
            (t, c): "timestamp with time zone" for t, c in CONVERTED
        }

    def test_the_lint_sees_the_type_change_and_the_waiver_names_it(self):
        sql = TIMESTAMPTZ.read_text()
        assert _find_non_additive_violations(sql) == ["ALTER COLUMN TYPE USING"]
        reason = _non_additive_waiver_reason(sql)
        assert reason and "UTC" in reason
        assert not _has_concurrently(sql)
        assert "SET LOCAL lock_timeout" in sql

    def test_stored_values_are_read_as_utc_whatever_the_session_zone(self):
        intake = build_intake()
        with connection.cursor() as cursor:
            # Put one column back the way the Neon capture holds it, in a session
            # whose own zone is not UTC, and store a wall-clock value.
            cursor.execute(
                "ALTER TABLE academic_calendar_events ALTER COLUMN created_at "
                "TYPE timestamp without time zone USING created_at AT TIME ZONE 'UTC'"
            )
            cursor.execute("SET LOCAL TIME ZONE 'Africa/Lusaka'")
            cursor.execute(
                "INSERT INTO academic_calendar_events (intake_id, event_type, event_date, created_at) "
                "VALUES (%s, 'deadline', '2026-01-31', '2026-01-01 10:00:00') RETURNING id",
                [str(intake.id)],
            )
            event_id = cursor.fetchone()[0]

        _run(TIMESTAMPTZ)
        _run(TIMESTAMPTZ)  # a second run finds no naive column and changes nothing

        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL TIME ZONE 'UTC'")
            cursor.execute("SELECT created_at FROM academic_calendar_events WHERE id = %s", [event_id])
            stored = cursor.fetchone()[0]
        assert _data_type("academic_calendar_events", "created_at") == "timestamp with time zone"
        assert stored == datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)


class TestFkCoveringIndexes:
    def test_the_script_is_plain_and_transactional(self):
        sql = FK_INDEXES.read_text()
        assert not _has_concurrently(sql)
        assert _find_non_additive_violations(sql) == []
        statements = re.findall(r"^CREATE INDEX IF NOT EXISTS (\w+)", sql, re.MULTILINE)
        assert sorted(statements) == sorted(FK_INDEX_COLUMNS)
        assert "SET LOCAL lock_timeout" in sql

    def test_each_index_exists_is_valid_and_leads_with_its_column(self):
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT c.relname, t.relname, a.attname, i.indisvalid, am.amname "
                "FROM pg_index i "
                "JOIN pg_class c ON c.oid = i.indexrelid "
                "JOIN pg_class t ON t.oid = i.indrelid "
                "JOIN pg_am am ON am.oid = c.relam "
                "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = i.indkey[0] "
                "WHERE c.relname = ANY(%s)",
                [list(FK_INDEX_COLUMNS)],
            )
            found = {name: (table, column, valid, method) for name, table, column, valid, method in cursor.fetchall()}
        assert found == {
            name: (table, column, True, "btree") for name, (table, column) in FK_INDEX_COLUMNS.items()
        }

    def test_a_second_run_is_a_no_op(self):
        _run(FK_INDEXES)
        with connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_class WHERE relname = ANY(%s)", [list(FK_INDEX_COLUMNS)])
            assert cursor.fetchone()[0] == len(FK_INDEX_COLUMNS)

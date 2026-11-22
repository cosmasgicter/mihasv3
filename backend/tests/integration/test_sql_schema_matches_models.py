"""The SQL-built test database matches the Django models (Spec B task 6.4, Requirement 7.3).

Since task 6.2 every backend test database is built from the verified baseline
(``backend/scripts/00_full_schema.sql``) plus every later script, so it is the
schema production runs. ``check_schema_drift`` (the command the container runs
at boot) checks that every ``managed = False`` model's table and columns exist;
``--check-types`` adds the column type and nullability. The first test fails,
naming each difference, if the models and that schema disagree on a table, a
column, a type or a nullability. The others prove the check sees each kind of
difference, by changing the database inside the test's own transaction.
"""

from __future__ import annotations

from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection

pytestmark = pytest.mark.django_db


def _run_drift_check() -> tuple[int, str]:
    out = StringIO()
    try:
        call_command("check_schema_drift", "--strict", "--check-types", stdout=out, stderr=out)
    except SystemExit as exc:  # the command exits 1 on drift
        return int(exc.code or 0), out.getvalue()
    return 0, out.getvalue()


def test_the_sql_built_schema_matches_the_models():
    code, output = _run_drift_check()
    assert code == 0, f"the models and the SQL-built schema disagree:\n{output}"
    assert "Column types and nullability match" in output
    assert "No schema drift." in output


def test_a_type_difference_is_named():
    with connection.cursor() as cursor:
        cursor.execute(
            "ALTER TABLE fee_waivers ALTER COLUMN created_at TYPE timestamp without time zone"
        )
    code, output = _run_drift_check()
    assert code == 1
    assert (
        "COLUMN_TYPE_DRIFT: fee_waivers.created_at "
        "model=timestamp with time zone database=timestamp without time zone"
    ) in output


def test_a_nullability_difference_is_named():
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE outbox_events ALTER COLUMN retry_count DROP NOT NULL")
    code, output = _run_drift_check()
    assert code == 1
    assert "COLUMN_NULL_DRIFT: outbox_events.retry_count model=not null database=nullable" in output


def test_a_missing_column_and_a_missing_table_are_named():
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE fee_waivers DROP COLUMN notes")
        cursor.execute("DROP TABLE academic_calendar_events")
    code, output = _run_drift_check()
    assert code == 1
    assert "fee_waivers" in output and ".notes" in output
    assert "academic_calendar_events" in output

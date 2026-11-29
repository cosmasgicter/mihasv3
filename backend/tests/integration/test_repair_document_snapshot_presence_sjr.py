"""The snapshot repair script on the real schema (Spec A task 3.15, design R4-d).

Since Spec B task 6.2 the test database is built from the verified baseline plus
every script, so it has the two BEFORE triggers on ``applications`` that the
task 3.15 proof found: ``update_applications_updated_at`` (sets
``updated_at = now()`` on every UPDATE) and ``set_application_defaults_trigger``
(gives a submitted row without a tracking code a new one). Decided 2026-11-21
under the owner's full approval (option (a)): the script turns off exactly
those two for its two UPDATEs and turns back on only the ones it turned off.

These tests run the script the way ``apply_sql_migrations`` does (one
transaction, deferred constraint checks made immediate first) over legacy row
shapes, and check that it fills the NULL snapshots and changes nothing else:
not ``updated_at``, not a tracking code, not a trigger's state, and nothing at
all on a second run.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

import pytest
from django.db import connection, transaction

from apps.applications.models import Application
from apps.common.management.commands.apply_sql_migrations import (
    DEFAULT_MIGRATIONS_DIR,
    _find_non_additive_violations,
    _has_concurrently,
    _iter_migration_files,
)
from tests.tenant_fixtures import build_application, build_document, build_tenant_world, user_triggers_disabled

pytestmark = pytest.mark.django_db

SCRIPT_NAME = "2026_11_02_01_repair_document_snapshot_presence.sql"
SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / SCRIPT_NAME
TRIGGERS = ("set_application_defaults_trigger", "update_applications_updated_at")
# A historical value: a trigger would write now(), so any bump is visible.
LAST_TOUCHED = datetime(2026, 1, 12, 10, 0, tzinfo=dt_timezone.utc)


def _run_script() -> None:
    """Run the script as the runner's transactional path does."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(SCRIPT.read_text())


def _trigger_states() -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgenabled FROM pg_trigger "
            "WHERE tgrelid = 'applications'::regclass AND NOT tgisinternal AND tgname = ANY(%s)",
            [list(TRIGGERS)],
        )
        return {name: str(state) for name, state in cursor.fetchall()}


def _rows(ids: list[uuid.UUID]) -> dict[str, dict]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT id::text, ctid::text, xmin::text, result_slip_url, extra_kyc_url, updated_at, "
            "public_tracking_code, submitted_at, status FROM applications WHERE id = ANY(%s::uuid[])",
            [[str(i) for i in ids]],
        )
        columns = [c[0] for c in cursor.description]
        return {row[0]: dict(zip(columns, row)) for row in cursor.fetchall()}


@pytest.fixture
def legacy_rows():
    """The proof's row shapes, last touched at ``LAST_TOUCHED``. Returns (applications, expected)."""
    world = build_tenant_world(with_application=False)

    def application(**overrides):
        return build_application(
            student=world.student,
            institution=world.institution,
            canonical_program=world.canonical_program,
            offering=world.offering,
            intake=world.intake,
            **overrides,
        )

    def document(app, document_type, **overrides):
        return build_document(application=app, document_type=document_type, **overrides)

    presigned = (
        "http://minio:9000/mihas-documents/documents/a4/result_slip/abc.pdf?X-Amz-Algorithm=AWS4-HMAC-SHA256"
        "&X-Amz-Expires=900&X-Amz-SignedHeaders=host&X-Amz-Signature=" + "0" * 64
    )
    long_url = "https://storage.example.test/documents/a5/result_slip/" + "x" * 560 + ".pdf"
    apps: dict[str, Application] = {}
    expected: dict[str, dict] = {}

    apps["slip_one_current"] = application()
    slip = document(apps["slip_one_current"], "result_slip")
    expected["slip_one_current"] = {"result_slip_url": str(slip.id), "extra_kyc_url": None}

    apps["kyc_current_nrc"] = application()
    nrc = document(apps["kyc_current_nrc"], "nrc")
    expected["kyc_current_nrc"] = {"result_slip_url": None, "extra_kyc_url": str(nrc.id)}

    apps["kyc_two_current_types"] = application()
    document(apps["kyc_two_current_types"], "extra_kyc", uploaded_at=datetime(2026, 1, 3, 8, tzinfo=dt_timezone.utc))
    newest = document(apps["kyc_two_current_types"], "passport", uploaded_at=datetime(2026, 1, 3, 9, tzinfo=dt_timezone.utc))
    expected["kyc_two_current_types"] = {"result_slip_url": None, "extra_kyc_url": str(newest.id)}

    apps["slip_presigned_url_kept"] = application(result_slip_url=presigned)
    document(apps["slip_presigned_url_kept"], "result_slip", file_url=presigned)
    expected["slip_presigned_url_kept"] = {"result_slip_url": presigned, "extra_kyc_url": None}

    apps["slip_url_over_500_chars"] = application()
    long_doc = document(apps["slip_url_over_500_chars"], "result_slip", file_url=long_url)
    expected["slip_url_over_500_chars"] = {"result_slip_url": str(long_doc.id), "extra_kyc_url": None}

    bare = str(uuid.uuid4())
    apps["kyc_bare_uuid_kept"] = application(extra_kyc_url=bare)
    document(apps["kyc_bare_uuid_kept"], "extra_kyc")
    expected["kyc_bare_uuid_kept"] = {"result_slip_url": None, "extra_kyc_url": bare}

    apps["no_document"] = application()
    expected["no_document"] = {"result_slip_url": None, "extra_kyc_url": None}

    apps["only_superseded_version"] = application()
    document(apps["only_superseded_version"], "result_slip", is_current=False)
    expected["only_superseded_version"] = {"result_slip_url": None, "extra_kyc_url": None}

    apps["current_but_deleted"] = application()
    document(apps["current_but_deleted"], "result_slip", verification_status="deleted")
    expected["current_but_deleted"] = {"result_slip_url": None, "extra_kyc_url": None}

    apps["already_repaired"] = application()
    repaired = document(apps["already_repaired"], "result_slip")
    Application.objects.filter(pk=apps["already_repaired"].pk).update(result_slip_url=str(repaired.id))
    expected["already_repaired"] = {"result_slip_url": str(repaired.id), "extra_kyc_url": None}

    apps["two_versions"] = application()
    document(apps["two_versions"], "result_slip", version=1, is_current=False)
    v2 = document(apps["two_versions"], "result_slip", version=2)
    expected["two_versions"] = {"result_slip_url": str(v2.id), "extra_kyc_url": None}

    apps["submitted_without_tracking_code"] = application()
    legacy_slip = document(apps["submitted_without_tracking_code"], "result_slip")
    expected["submitted_without_tracking_code"] = {"result_slip_url": str(legacy_slip.id), "extra_kyc_url": None}

    ids = [a.pk for a in apps.values()]
    with user_triggers_disabled():
        Application.objects.filter(pk__in=ids).update(updated_at=LAST_TOUCHED)
        # A row written before the BEFORE INSERT trigger existed: submitted, no tracking code.
        Application.objects.filter(pk=apps["submitted_without_tracking_code"].pk).update(
            status="submitted", public_tracking_code=None, submitted_at=LAST_TOUCHED
        )
    return apps, expected


def test_the_runner_applies_the_script_in_one_transaction():
    names = [p.name for p in _iter_migration_files(DEFAULT_MIGRATIONS_DIR)]
    assert SCRIPT_NAME in names
    sql = SCRIPT.read_text()
    assert _find_non_additive_violations(sql) == [], "the repair needs no non-additive waiver"
    # SET LOCAL and the single DO block rely on the transactional path.
    assert not _has_concurrently(sql)
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM migration_history WHERE migration_name = %s", [SCRIPT_NAME])
        assert cursor.fetchone()[0] == 1, "the session build applied it (on an empty table)"


def test_fills_the_null_snapshots_and_changes_nothing_else(legacy_rows):
    apps, expected = legacy_rows
    ids = [a.pk for a in apps.values()]
    before = _rows(ids)
    assert _trigger_states() == {name: "O" for name in TRIGGERS}

    _run_script()

    after = _rows(ids)
    for key, application in apps.items():
        row_before, row_after = before[str(application.pk)], after[str(application.pk)]
        assert {c: row_after[c] for c in ("result_slip_url", "extra_kyc_url")} == expected[key], key
        for column in ("updated_at", "public_tracking_code", "submitted_at", "status"):
            assert row_after[column] == row_before[column], f"{key}.{column} changed"
        if expected[key] == {c: row_before[c] for c in ("result_slip_url", "extra_kyc_url")}:
            assert row_after["ctid"] == row_before["ctid"], f"{key} needed no repair but was rewritten"
    assert after[str(apps["submitted_without_tracking_code"].pk)]["public_tracking_code"] is None
    assert all(row["updated_at"] == LAST_TOUCHED for row in after.values())


def test_both_triggers_end_enabled(legacy_rows):
    _run_script()

    assert _trigger_states() == {name: "O" for name in TRIGGERS}


def test_a_second_run_changes_no_row(legacy_rows):
    apps, _ = legacy_rows
    ids = [a.pk for a in apps.values()]
    _run_script()
    after_first = _rows(ids)

    _run_script()

    assert _rows(ids) == after_first
    assert _trigger_states() == {name: "O" for name in TRIGGERS}


def test_a_trigger_it_did_not_turn_off_is_left_as_found(legacy_rows):
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE applications DISABLE TRIGGER set_application_defaults_trigger")

    _run_script()

    assert _trigger_states() == {
        "set_application_defaults_trigger": "D",
        "update_applications_updated_at": "O",
    }

"""The canonical-assignment backfill changes the canonical ids and the quarantine flag only.

fixall F1.5 (decided 2026-11-30 under the owner's full approval). ``2026_07_16_02``
has never run on a persistent database: it is absent from Neon's
``migration_history`` (orchestrator check against ``neon-migration-history.txt``)
and was added after the old server's last successful deploy, so its first real
run is the new server's first boot. The real schema has two BEFORE triggers on
``applications`` that would make its UPDATEs change more than the ids:
``update_applications_updated_at`` (an ``updated_at`` change retires an issued
slip's fingerprint) and ``set_application_defaults_trigger`` (a submitted row
without a tracking code gets one). As the Spec A task 3.15 repair does, the script
turns off exactly those two for its UPDATEs and turns back on only the ones it
turned off.

The test mirrors ``test_repair_document_snapshot_presence_sjr.py``: legacy row
shapes last touched at a historical time, the script run the way the boot sweep
runs it, then a check that only the intended columns changed, nothing changes on
a second run, and the triggers end as they began.
"""
from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from pathlib import Path

import pytest
from django.db import connection, transaction

from apps.applications.models import Application
from apps.common.management.commands.apply_sql_migrations import _find_non_additive_violations, _has_concurrently
from tests.tenant_fixtures import (
    build_application,
    build_canonical_program,
    build_institution,
    build_intake,
    build_offering,
    build_profile,
    user_triggers_disabled,
)

pytestmark = pytest.mark.django_db

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "2026_07_16_02_canonical_assignment_backfill.sql"
TRIGGERS = ("set_application_defaults_trigger", "update_applications_updated_at")
LAST_TOUCHED = datetime(2026, 2, 3, 9, 30, tzinfo=dt_timezone.utc)
SUBMITTED_AT = datetime(2026, 2, 1, 8, 0, tzinfo=dt_timezone.utc)
COLUMNS = (
    "updated_at", "public_tracking_code", "submitted_at", "status",
    "institution_id", "program_id", "program_offering_id", "intake_id", "assignment_quarantined",
)


def _run_script() -> None:
    """As the boot sweep's transactional path runs it."""
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            cursor.execute(SCRIPT.read_text())


def _trigger_states() -> dict[str, str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgenabled FROM pg_trigger WHERE tgrelid = 'applications'::regclass "
            "AND NOT tgisinternal AND tgname = ANY(%s)", [list(TRIGGERS)],
        )
        return {name: str(state) for name, state in cursor.fetchall()}


def _rows(ids) -> dict[str, dict]:
    with connection.cursor() as cursor:
        cursor.execute(
            f"SELECT id::text, ctid::text, {', '.join(COLUMNS)} FROM applications WHERE id = ANY(%s::uuid[])",
            [[str(i) for i in ids]],
        )
        names = [c[0] for c in cursor.description]
        return {row[0]: dict(zip(names, row)) for row in cursor.fetchall()}


@pytest.fixture
def legacy_rows():
    """Pre-backfill rows: canonical ids NULL, display labels set, last touched long ago."""
    with connection.cursor() as cursor:
        # The test database already has the validated CHECK the backfill precedes;
        # dropped inside the test's transaction, as test_canonical_assignment_remediation does.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE applications DROP CONSTRAINT IF EXISTS chk_applications_canonical_assignment")

    institution = build_institution(suffix="bf5")
    canonical = build_canonical_program(suffix="bf5")
    offering = build_offering(institution=institution, canonical_program=canonical, suffix="bf5",
                              name="Backfill Diploma")
    intake = build_intake(suffix="bf5", name="Backfill July Intake")
    student = build_profile(role="student", suffix="bf5")

    def legacy(name: str, status: str, program_label: str):
        app = build_application(
            student=student, institution=institution, canonical_program=canonical, offering=offering,
            intake=intake, with_canonical_ids=False, status=status, assignment_quarantined=False,
        )
        Application.objects.filter(pk=app.pk).update(
            program=program_label, institution=institution.code, intake=intake.name,
        )
        return name, app

    apps = dict([
        legacy("submitted_resolvable_no_code", "submitted", "Backfill Diploma"),
        legacy("submitted_unresolvable_no_code", "submitted", "No Such Programme"),
        legacy("under_review_resolvable", "under_review", "backfill diploma"),
        legacy("draft_resolvable", "draft", "Backfill Diploma"),
        legacy("draft_unresolvable", "draft", "Whatever"),
    ])
    assigned = build_application(
        student=student, institution=institution, canonical_program=canonical, offering=offering,
        intake=intake, status="approved",
    )
    apps["approved_already_assigned"] = assigned

    ids = [a.pk for a in apps.values()]
    with user_triggers_disabled():
        Application.objects.filter(pk__in=ids).update(updated_at=LAST_TOUCHED)
        for name in ("submitted_resolvable_no_code", "submitted_unresolvable_no_code"):
            Application.objects.filter(pk=apps[name].pk).update(public_tracking_code=None, submitted_at=SUBMITTED_AT)
    return apps, {"institution": institution, "canonical": canonical, "offering": offering, "intake": intake}


def test_the_runner_applies_the_backfill_in_one_transaction():
    sql = SCRIPT.read_text()
    assert _find_non_additive_violations(sql) == []
    assert not _has_concurrently(sql), "SET LOCAL and the DO block rely on the transactional path"


def test_only_the_ids_and_the_quarantine_flag_change(legacy_rows):
    apps, world = legacy_rows
    ids = [a.pk for a in apps.values()]
    before = _rows(ids)
    assert _trigger_states() == {name: "O" for name in TRIGGERS}

    _run_script()

    after = _rows(ids)
    resolved = {
        "institution_id": world["institution"].id, "program_id": world["canonical"].id,
        "program_offering_id": world["offering"].id, "intake_id": world["intake"].id,
    }
    for name in ("submitted_resolvable_no_code", "under_review_resolvable", "draft_resolvable"):
        row = after[str(apps[name].pk)]
        assert {key: row[key] for key in resolved} == resolved, name
        assert row["assignment_quarantined"] is False, name
    assert after[str(apps["submitted_unresolvable_no_code"].pk)]["assignment_quarantined"] is True
    assert after[str(apps["draft_unresolvable"].pk)]["assignment_quarantined"] is False, "drafts are never quarantined"

    for name, app in apps.items():
        row_before, row_after = before[str(app.pk)], after[str(app.pk)]
        for column in ("updated_at", "public_tracking_code", "submitted_at", "status"):
            assert row_after[column] == row_before[column], f"{name}.{column} changed"
    assert after[str(apps["approved_already_assigned"].pk)]["ctid"] == before[str(apps["approved_already_assigned"].pk)]["ctid"], (
        "a fully assigned row needs nothing and must not be rewritten"
    )
    assert all(row["updated_at"] == LAST_TOUCHED for row in after.values())
    for name in ("submitted_resolvable_no_code", "submitted_unresolvable_no_code"):
        assert after[str(apps[name].pk)]["public_tracking_code"] is None, f"{name} got a tracking code"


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

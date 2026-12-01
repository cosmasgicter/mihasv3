"""``manage.py outage_recovery`` on synthetic backlog rows (fixall F1.3).

Decided 2026-11-30 under the owner's full approval: students must not lose
deadlines that passed while the platform was offline, and nothing may expire a
payment that may have succeeded. Each category the command repairs or reports is
covered, as is the dry run, a second ``--apply`` that changes nothing, and the
absence of ``applications.updated_at`` and tracking-code side effects.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.db import connection
from freezegun import freeze_time

from apps.applications.models import Application, ApplicationCondition, ApplicationInterview
from apps.common.models import AuditLog, EmailQueue, Setting
from apps.common.outage_recovery import (
    ACTION_APPLIED,
    ACTION_CONDITION_MOVED,
    ACTION_EMAIL_NOT_SENT,
    ACTION_ENROLLMENT_MOVED,
    OUTAGE_EMAIL_REASON,
    SETTING_KEY,
)
from apps.documents.models import Payment
from tests.tenant_fixtures import build_application, build_tenant_world, user_triggers_disabled

pytestmark = pytest.mark.django_db

UTC = dt_timezone.utc
OUTAGE_START = datetime(2026, 10, 9, 14, 0, tzinfo=UTC)
FIRST_BOOT = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
NEW_DEADLINE = FIRST_BOOT + timedelta(days=14)
LAST_TOUCHED = datetime(2026, 9, 20, 9, 0, tzinfo=UTC)
TRIGGERS = ("set_application_defaults_trigger", "update_applications_updated_at")
WINDOW_ARGS = ["--outage-start", OUTAGE_START.isoformat(), "--first-boot", FIRST_BOOT.isoformat()]


def _run(*args: str) -> str:
    out = StringIO()
    call_command("outage_recovery", *args, stdout=out)
    return out.getvalue()


@pytest.fixture(autouse=True)
def _system_actor_profile(db):
    """The system actor the lifecycle tasks write as (backend/scripts/system_actor_seed.sql).

    Since fixall F3.1 (finding W4-R1-4) the test database seeds it, so this
    get_or_create finds the row; it stays so the file states what it needs.
    """
    from django.utils import timezone

    from apps.accounts.models import Profile
    from apps.applications.services import SYSTEM_ACTOR_ID

    Profile.objects.get_or_create(
        id=uuid.UUID(SYSTEM_ACTOR_ID),
        defaults={
            "email": "system@mihas.internal", "role": "student", "first_name": "System",
            "last_name": "Actor", "is_active": False, "created_at": timezone.now(), "updated_at": timezone.now(),
        },
    )


@pytest.fixture
def backlog():
    """One synthetic row per case, each named by what must happen to it."""
    world = build_tenant_world(with_application=False)

    def application(status: str, **overrides):
        return build_application(
            student=world.student, institution=world.institution, canonical_program=world.canonical_program,
            offering=world.offering, intake=world.intake, status=status, **overrides,
        )

    rows: dict[str, object] = {}
    holder = application("conditionally_approved")
    rows["holder"] = holder

    def condition(name: str, deadline: date, status: str = "pending"):
        rows[name] = ApplicationCondition.objects.create(
            application=holder, description=f"Synthetic {name}", deadline=deadline, status=status,
        )

    condition("cond_pending_in_window", date(2026, 10, 20))
    condition("cond_changes_required_in_window", date(2026, 11, 30), status="changes_required")
    condition("cond_on_outage_day", OUTAGE_START.date())
    condition("cond_evidence_submitted_in_window", date(2026, 10, 25), status="evidence_submitted")
    condition("cond_before_outage", date(2026, 10, 8))
    condition("cond_on_boot_day", FIRST_BOOT.date())

    rows["enroll_approved_in_window"] = application(
        "approved", enrollment_confirmation_deadline=datetime(2026, 10, 30, 12, tzinfo=UTC))
    rows["enroll_conditional_in_window"] = application(
        "conditionally_approved", enrollment_confirmation_deadline=datetime(2026, 11, 15, 9, tzinfo=UTC))
    rows["enroll_before_outage"] = application(
        "approved", enrollment_confirmation_deadline=datetime(2026, 10, 1, 9, tzinfo=UTC))
    rows["enroll_after_boot"] = application(
        "approved", enrollment_confirmation_deadline=datetime(2026, 12, 5, 9, tzinfo=UTC))
    rows["enrolled_in_window"] = application(
        "enrolled", enrollment_confirmation_deadline=datetime(2026, 10, 30, 12, tzinfo=UTC))
    # A submitted row from before the BEFORE INSERT trigger existed: no tracking code.
    rows["submitted_without_code"] = application("submitted")

    rows["draft_inside_outage"] = application("draft")
    rows["draft_overdue_before_outage"] = application("draft")
    draft_times = {
        "draft_inside_outage": OUTAGE_START - timedelta(days=10),
        "draft_overdue_before_outage": OUTAGE_START - timedelta(days=45),
    }

    def interview(name: str, when: datetime, status: str = "scheduled"):
        rows[name] = ApplicationInterview.objects.create(
            application=holder, scheduled_at=when, mode="online", location="", status=status,
            created_at=LAST_TOUCHED, updated_at=LAST_TOUCHED,
        )

    interview("interview_in_window", datetime(2026, 10, 15, 10, tzinfo=UTC))
    interview("interview_before_outage", datetime(2026, 10, 2, 10, tzinfo=UTC))
    interview("interview_completed_in_window", datetime(2026, 10, 16, 10, tzinfo=UTC), status="completed")

    def email(name: str, status: str, queued: datetime):
        row = EmailQueue.objects.create(
            recipient_email=f"{name}@example.com", subject="Synthetic", body="<p>Synthetic</p>",
            status=status, retry_count=1 if status == "retrying" else 0, error_message="",
        )
        EmailQueue.objects.filter(pk=row.pk).update(created_at=queued)
        rows[name] = row

    email("email_pending_old", "pending", FIRST_BOOT - timedelta(days=60))
    email("email_retrying_old", "retrying", OUTAGE_START - timedelta(days=2))
    # Queued by the old server just before it stopped (round 1 had this row inside the
    # outage, when nothing could queue mail; F1-R1-7 keeps mail queued after the start).
    email("email_processing_old", "processing", OUTAGE_START - timedelta(hours=1))
    email("email_pending_recent", "pending", FIRST_BOOT - timedelta(days=2))
    email("email_sent_old", "sent", FIRST_BOOT - timedelta(days=60))
    # Queued by the old server through queue_email, which left created_at NULL before
    # fixall F1.9; the sweep never sends such a row, so it is outage mail as well.
    rows["email_pending_undated"] = EmailQueue.objects.create(
        recipient_email="email_pending_undated@example.com", subject="Synthetic", body="<p>Synthetic</p>",
        status="pending", retry_count=0, error_message="",
    )
    assert rows["email_pending_undated"].created_at is None

    rows["payment_pending_old"] = Payment.objects.create(
        application=rows["enroll_approved_in_window"], user=world.student, amount=Decimal("150.00"),
        currency="ZMW", status="pending", transaction_reference=f"BNL-SYN-{uuid.uuid4().hex[:8]}",
        metadata={}, created_at=FIRST_BOOT - timedelta(days=55), updated_at=FIRST_BOOT - timedelta(days=55),
    )

    applications = [value for value in rows.values() if isinstance(value, Application)]
    with user_triggers_disabled():
        Application.objects.filter(pk__in=[a.pk for a in applications]).update(updated_at=LAST_TOUCHED)
        for name, moment in draft_times.items():
            Application.objects.filter(pk=rows[name].pk).update(updated_at=moment)
        Application.objects.filter(pk=rows["submitted_without_code"].pk).update(public_tracking_code=None)
    return rows


def _applications_state(rows) -> dict:
    ids = [value.pk for value in rows.values() if isinstance(value, Application)]
    return {
        str(row["id"]): row
        for row in Application.objects.filter(pk__in=ids).values(
            "id", "updated_at", "public_tracking_code", "status", "enrollment_confirmation_deadline", "submitted_at",
        )
    }


def _snapshot(rows) -> dict:
    snap = {"applications": _applications_state(rows)}
    snap["conditions"] = dict(ApplicationCondition.objects.values_list("id", "deadline"))
    snap["condition_status"] = dict(ApplicationCondition.objects.values_list("id", "status"))
    snap["interviews"] = dict(ApplicationInterview.objects.values_list("id", "status"))
    snap["emails"] = {row["id"]: (row["status"], row["error_message"], row["retry_count"])
                      for row in EmailQueue.objects.values("id", "status", "error_message", "retry_count")}
    snap["payments"] = dict(Payment.objects.values_list("id", "status"))
    snap["settings"] = list(Setting.objects.filter(key=SETTING_KEY).values_list("value", flat=True))
    snap["audits"] = AuditLog.objects.filter(action__startswith="outage_recovery.").count()
    return snap


def _trigger_states() -> dict:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT tgname, tgenabled FROM pg_trigger WHERE tgrelid = 'applications'::regclass "
            "AND NOT tgisinternal AND tgname = ANY(%s)", [list(TRIGGERS)],
        )
        return {name: str(state) for name, state in cursor.fetchall()}


def test_the_dry_run_reports_each_category_and_changes_nothing(backlog):
    before = _snapshot(backlog)
    output = _run(*WINDOW_ARGS)
    assert "DRY RUN" in output
    expected = {
        "condition deadlines that fell due in the outage": 3,
        "enrolment-confirmation deadlines that fell due in the outage": 2,
        "drafts last active in the outage window": 1,
        "of which would otherwise expire at the next run": 1,
        "interviews whose time passed in the outage": 1,
        "queued emails older than the stale-email days": 4,
        "pending payments (left alone": 1,
        "of which pending more than 24 hours": 1,
    }
    for label, number in expected.items():
        line = next(line for line in output.splitlines() if label in line)
        assert line.split()[0] == str(number), line
    assert _snapshot(backlog) == before


def test_apply_moves_the_outage_deadlines_and_nothing_else(backlog):
    _run(*WINDOW_ARGS, "--apply")
    deadline = {c.pk: c.deadline for c in ApplicationCondition.objects.all()}
    for name in ("cond_pending_in_window", "cond_changes_required_in_window", "cond_on_outage_day"):
        assert deadline[backlog[name].pk] == NEW_DEADLINE.date(), name
    assert deadline[backlog["cond_evidence_submitted_in_window"].pk] == date(2026, 10, 25)
    assert deadline[backlog["cond_before_outage"].pk] == date(2026, 10, 8)
    assert deadline[backlog["cond_on_boot_day"].pk] == FIRST_BOOT.date()
    assert set(ApplicationCondition.objects.values_list("status", flat=True)) <= {"pending", "changes_required", "evidence_submitted"}

    state = _applications_state(backlog)
    for name in ("enroll_approved_in_window", "enroll_conditional_in_window"):
        assert state[str(backlog[name].pk)]["enrollment_confirmation_deadline"] == NEW_DEADLINE, name
    assert state[str(backlog["enroll_before_outage"].pk)]["enrollment_confirmation_deadline"] == datetime(2026, 10, 1, 9, tzinfo=UTC)
    assert state[str(backlog["enroll_after_boot"].pk)]["enrollment_confirmation_deadline"] == datetime(2026, 12, 5, 9, tzinfo=UTC)
    assert state[str(backlog["enrolled_in_window"].pk)]["enrollment_confirmation_deadline"] == datetime(2026, 10, 30, 12, tzinfo=UTC)


def test_apply_marks_only_stale_queued_email_not_sent(backlog):
    _run(*WINDOW_ARGS, "--apply")
    by_id = {row.pk: row for row in EmailQueue.objects.all()}
    for name in ("email_pending_old", "email_retrying_old", "email_processing_old", "email_pending_undated"):
        row = by_id[backlog[name].pk]
        assert (row.status, row.error_message) == ("failed", OUTAGE_EMAIL_REASON), name
    assert by_id[backlog["email_pending_recent"].pk].status == "pending"
    assert by_id[backlog["email_sent_old"].pk].status == "sent"


def test_apply_leaves_interviews_and_payments_and_records_the_window(backlog):
    _run(*WINDOW_ARGS, "--apply")
    assert ApplicationInterview.objects.get(pk=backlog["interview_in_window"].pk).status == "scheduled"
    assert Payment.objects.get(pk=backlog["payment_pending_old"].pk).status == "pending"
    [record] = Setting.objects.filter(key=SETTING_KEY)
    assert record.value["outage_start"] == OUTAGE_START.isoformat()
    assert record.value["first_boot"] == FIRST_BOOT.isoformat()
    assert (record.value["grace_days"], record.value["stale_email_days"]) == (14, 7)
    assert record.is_public is False


def test_every_change_is_audited_without_personal_data(backlog):
    _run(*WINDOW_ARGS, "--apply")
    counts = {action: AuditLog.objects.filter(action=action).count()
              for action in (ACTION_CONDITION_MOVED, ACTION_ENROLLMENT_MOVED, ACTION_EMAIL_NOT_SENT, ACTION_APPLIED)}
    assert counts == {ACTION_CONDITION_MOVED: 3, ACTION_ENROLLMENT_MOVED: 2, ACTION_EMAIL_NOT_SENT: 4, ACTION_APPLIED: 1}
    for audit in AuditLog.objects.filter(action__startswith="outage_recovery."):
        text = str(audit.changes)
        assert "@example.com" not in text and "Applicant" not in text and "Synthetic" not in text, text
    summary = AuditLog.objects.get(action=ACTION_APPLIED).changes
    assert summary["changed"] == {
        "condition_deadlines_moved": 3, "enrollment_deadlines_moved": 2, "stale_queued_emails_marked_not_sent": 4,
    }


def test_no_updated_at_moves_no_tracking_code_appears_and_both_triggers_end_on(backlog):
    before = _applications_state(backlog)
    assert _trigger_states() == {name: "O" for name in TRIGGERS}
    _run(*WINDOW_ARGS, "--apply")
    after = _applications_state(backlog)
    for key, row in after.items():
        assert row["updated_at"] == before[key]["updated_at"], f"{key}: updated_at moved"
        assert row["public_tracking_code"] == before[key]["public_tracking_code"], f"{key}: tracking code changed"
        assert row["submitted_at"] == before[key]["submitted_at"]
        assert row["status"] == before[key]["status"]
    assert after[str(backlog["submitted_without_code"].pk)]["public_tracking_code"] is None
    assert _trigger_states() == {name: "O" for name in TRIGGERS}


def test_a_second_apply_changes_nothing(backlog):
    _run(*WINDOW_ARGS, "--apply")
    after_first = _snapshot(backlog)
    output = _run("--apply")
    assert "already applied" in output
    assert _snapshot(backlog) == after_first
    # The same window, named again, is accepted; a different one is refused.
    assert "already applied" in _run(*WINDOW_ARGS, "--apply")
    with pytest.raises(CommandError, match="--grace-days"):
        _run("--apply", "--grace-days", "21")
    assert _snapshot(backlog) == after_first


def _audit_at(moment: datetime) -> None:
    # audit_logs refuses UPDATE, so each row is written at its moment instead.
    with freeze_time(moment):
        AuditLog.objects.create(entity_type="application", action="update", changes={}, retention_category="standard")


def test_the_outage_start_defaults_to_the_newest_activity():
    """The newest of the activity columns no boot script writes, here an audit row."""
    newest = datetime(2026, 10, 9, 13, 42, tzinfo=UTC)
    for moment in (datetime(2026, 10, 2, 8, tzinfo=UTC), newest):
        _audit_at(moment)
    queued = EmailQueue.objects.create(recipient_email="older@example.com", subject="s", body="b", status="sent")
    EmailQueue.objects.filter(pk=queued.pk).update(created_at=datetime(2026, 10, 8, 23, tzinfo=UTC))
    output = _run("--first-boot", FIRST_BOOT.isoformat())
    assert f"outage start : {newest.isoformat()}" in output
    assert "the newest activity before the latest gap of 72 hours or more (audit_logs.created_at)" in output


def test_activity_written_after_the_boot_does_not_move_the_default_start():
    """F1-R1-7: the new server writes activity once web is up; the default ignores it.

    The restored data's newest activity is 9 October. After the first boot on
    1 December an operator signs in and students register, and the dry run runs on
    4 December. The outage start is still 9 October: the newest activity before the
    latest gap of 72 hours or more, not the newest activity overall (round 1 took
    3 December here and would have repaired nothing).
    """
    restored_newest = datetime(2026, 10, 9, 13, 42, tzinfo=UTC)
    for moment in (datetime(2026, 10, 2, 8, tzinfo=UTC), restored_newest):
        _audit_at(moment)
    after_boot = (FIRST_BOOT + timedelta(hours=1), FIRST_BOOT + timedelta(days=2, hours=2))
    for moment in after_boot:
        _audit_at(moment)
    with freeze_time(FIRST_BOOT + timedelta(days=3, hours=4)):
        output = _run()
    assert f"outage start : {restored_newest.isoformat()}" in output
    assert f"activity resumed at {after_boot[0].isoformat()}" in output


def test_apply_needs_the_outage_start_the_dry_run_printed(backlog):
    """F1-R1-7: --apply takes the window the counts were shared for, never a fresh default."""
    restored_newest = datetime(2026, 10, 9, 13, 42, tzinfo=UTC)
    _audit_at(restored_newest)
    with freeze_time(FIRST_BOOT), pytest.raises(CommandError, match="--apply needs --outage-start"):
        _run("--apply")
    assert not Setting.objects.filter(key=SETTING_KEY).exists()
    assert AuditLog.objects.filter(action__startswith="outage_recovery.").count() == 0

    with freeze_time(FIRST_BOOT):
        dry_run = _run()
    printed = next(line.strip() for line in dry_run.splitlines() if "outage_recovery --apply" in line)
    assert printed == (
        f"python manage.py outage_recovery --apply --outage-start {restored_newest.isoformat()} "
        "--grace-days 14 --stale-email-days 7"
    )
    with freeze_time(FIRST_BOOT):
        _run(*printed.split()[3:])
    [record] = Setting.objects.filter(key=SETTING_KEY)
    assert record.value["outage_start"] == restored_newest.isoformat()


def test_email_the_new_server_queued_is_never_marked_not_sent(backlog):
    """F1-R1-7: mail queued after the outage start is the new server's, held by the hold.

    Applied 11 days after the first boot, the 7-day cutoff reaches past the boot; a
    message the new server queued on its second day must still go out when the hold
    lifts. Only mail queued before the outage start can be outage mail.
    """
    row = EmailQueue.objects.create(
        recipient_email="new-server@example.com", subject="Synthetic", body="<p>Synthetic</p>", status="pending",
    )
    EmailQueue.objects.filter(pk=row.pk).update(created_at=FIRST_BOOT + timedelta(days=1))
    with freeze_time(FIRST_BOOT + timedelta(days=11)):
        _run("--outage-start", OUTAGE_START.isoformat(), "--apply")
    row.refresh_from_db()
    assert (row.status, row.error_message or "") == ("pending", "")
    assert EmailQueue.objects.get(pk=backlog["email_pending_old"].pk).status == "failed"


def test_data_without_an_outage_shaped_gap_is_refused():
    """Activity with no gap of 72 hours or more is not data restored after an outage.

    Round 1 tested this with the backlog, whose rows were all created just now; the
    backlog does hold an outage-shaped gap (its newest pre-outage row is 9 October),
    which the default now finds, so this test builds activity with no such gap.
    """
    with freeze_time(FIRST_BOOT):
        for hours in (50, 26, 3):
            _audit_at(FIRST_BOOT - timedelta(hours=hours))
        with pytest.raises(CommandError, match="does not look like data restored after an outage"):
            _run()


def test_data_without_any_activity_is_refused():
    with freeze_time(FIRST_BOOT), pytest.raises(CommandError, match="holds no activity timestamp"):
        _run()


def test_the_lifecycle_tasks_honour_the_recorded_window(backlog):
    from apps.applications.tasks import (
        condition_expiry_task,
        draft_expiry_reminder_task,
        interview_auto_complete_task,
    )
    from django.core.cache import cache

    _run(*WINDOW_ARGS, "--apply")
    for name in ("condition_expiry_task", "draft_expiry_reminder_task", "interview_auto_complete_task"):
        cache.delete(f"celery_lock:{name}")

    with freeze_time(FIRST_BOOT + timedelta(hours=3)):
        interview_auto_complete_task.run()
        condition_expiry_task.run()
        draft_expiry_reminder_task.run()
    interviews = dict(ApplicationInterview.objects.values_list("id", "status"))
    assert interviews[backlog["interview_in_window"].pk] == "scheduled", "never auto-completed"
    assert interviews[backlog["interview_before_outage"].pk] == "completed"
    conditions = dict(ApplicationCondition.objects.values_list("id", "status"))
    assert conditions[backlog["cond_pending_in_window"].pk] == "pending", "its deadline moved"
    assert conditions[backlog["cond_before_outage"].pk] == "expired", "due before the outage: not repaired"
    drafts = dict(Application.objects.filter(status__in=["draft", "expired"]).values_list("id", "status"))
    assert drafts[backlog["draft_inside_outage"].pk] == "draft", "idle only from the first boot"
    assert drafts[backlog["draft_overdue_before_outage"].pk] == "expired", "expired before the outage"

    with freeze_time(FIRST_BOOT + timedelta(days=31)):
        cache.delete("celery_lock:draft_expiry_reminder_task")
        draft_expiry_reminder_task.run()
    assert Application.objects.get(pk=backlog["draft_inside_outage"].pk).status == "expired"

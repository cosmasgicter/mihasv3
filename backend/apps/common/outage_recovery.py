"""Repairs for the first boot after an outage (fixall F1.3).

Decided 2026-11-30 under the owner's full approval: students must not lose
deadlines that passed while the platform was offline, and nothing may expire a
payment that may have succeeded. The first boot starts web and the worker only,
with ``OUTBOUND_EMAIL_HOLD`` on and no beat container. ``manage.py
outage_recovery`` then reports, and with ``--apply`` repairs, what fell due inside
the outage window ``[outage_start, first_boot)``:

* condition deadlines and enrolment-confirmation deadlines that fell due inside it
  move to ``first_boot + grace_days``;
* draft expiry counts from ``first_boot`` instead of the old activity, for every
  draft whose 30-day expiry had not passed when the outage started. No draft row
  is written: the window is recorded once, in the ``settings`` row
  ``outage_recovery``, and ``draft_expiry_reminder_task`` reads it;
* interviews whose time passed inside it are left ``scheduled`` and reported: the
  status vocabulary has no "needs rescheduling" value (``rescheduled`` means staff
  already moved it to a new time), and nothing may mark them ``completed``, so
  ``interview_auto_complete_task`` skips them while the record exists;
* queued emails older than ``stale_email_days`` at the first boot are marked
  ``failed`` with the reason "outage" and are never sent;
* pending payments are only counted: the expiry sweep asks the provider first.

Every change is audited through ``TenantAuditService`` with ids and dates only.
``applications.updated_at`` never moves and no tracking code is added: the one
write to ``applications`` (the enrolment deadline) runs with the
``update_applications_updated_at`` and ``set_application_defaults_trigger``
triggers turned off, as the Spec A task 3.15 repair does. A second ``--apply``
changes nothing, because the window is read back from the record.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from typing import Optional

from django.db import connection, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

logger = logging.getLogger(__name__)

SETTING_KEY = "outage_recovery"
DEFAULT_GRACE_DAYS = 14
DEFAULT_STALE_EMAIL_DAYS = 7
#: A draft expires after this many idle days (``draft_expiry_reminder_task``).
DRAFT_EXPIRY_DAYS = 30
#: A default outage start this close to the first boot means the data was not
#: restored after an outage; the operator must name the start instead.
MIN_DEFAULT_OUTAGE_AGE = timedelta(hours=1)
OUTAGE_EMAIL_REASON = "outage: queued before the platform went offline; not sent after it came back"

#: Activity timestamps that no boot script writes (checked against every script
#: from June 2026 on), so the newest one marks when the old server stopped.
#: ``applications.updated_at`` is left out on purpose: a boot script's UPDATE on
#: ``applications`` fires its trigger and moves it to the boot time.
ACTIVITY_COLUMNS: tuple[tuple[str, str], ...] = (
    ("audit_logs", "created_at"),
    ("login_attempts", "attempted_at"),
    ("device_sessions", "last_activity"),
    ("email_queue", "created_at"),
    ("notifications", "created_at"),
    ("application_status_history", "created_at"),
    ("payments", "created_at"),
    ("applications", "created_at"),
    ("applications", "submitted_at"),
)

APPLICATION_TRIGGERS = ("update_applications_updated_at", "set_application_defaults_trigger")
ENROLLMENT_STATES = ("approved", "conditionally_approved")
QUEUED_EMAIL_STATES = ("pending", "processing", "retrying")

ACTION_CONDITION_MOVED = "outage_recovery.condition_deadline_moved"
ACTION_ENROLLMENT_MOVED = "outage_recovery.enrollment_deadline_moved"
ACTION_EMAIL_NOT_SENT = "outage_recovery.email_not_sent"
ACTION_APPLIED = "outage_recovery.applied"


class OutageRecoveryError(Exception):
    """An input the command refuses, with a message for the operator."""


@dataclass(frozen=True)
class RecoveryWindow:
    outage_start: datetime
    first_boot: datetime
    grace_days: int = DEFAULT_GRACE_DAYS
    stale_email_days: int = DEFAULT_STALE_EMAIL_DAYS
    applied_at: Optional[datetime] = None

    @property
    def new_deadline(self) -> datetime:
        return self.first_boot + timedelta(days=self.grace_days)

    @property
    def draft_floor_from(self) -> datetime:
        """Drafts last active at or after this had not expired when the outage began."""
        return self.outage_start - timedelta(days=DRAFT_EXPIRY_DAYS)

    @property
    def email_cutoff(self) -> datetime:
        return self.first_boot - timedelta(days=self.stale_email_days)

    def draft_idle_since(self, updated_at: datetime) -> datetime:
        """When a draft's idle time starts counting: the first boot for an outage draft."""
        if self.draft_floor_from <= updated_at < self.first_boot:
            return self.first_boot
        return updated_at

    def as_setting(self) -> dict:
        return {
            "outage_start": self.outage_start.isoformat(),
            "first_boot": self.first_boot.isoformat(),
            "grace_days": self.grace_days,
            "stale_email_days": self.stale_email_days,
            "applied_at": (self.applied_at or timezone.now()).isoformat(),
        }


def _aware(value: datetime) -> datetime:
    return value if timezone.is_aware(value) else timezone.make_aware(value, dt_timezone.utc)


def recorded_window() -> Optional[RecoveryWindow]:
    """The applied recovery's window, or ``None`` when no recovery was applied.

    Read by ``draft_expiry_reminder_task`` and ``interview_auto_complete_task``. A
    record that cannot be read is logged and treated as absent.
    """
    from apps.common.models import Setting

    try:
        value = Setting.objects.filter(key=SETTING_KEY).values_list("value", flat=True).first()
    except Exception:  # noqa: BLE001 - a lookup failure must not stop a scheduled task
        logger.warning("outage_recovery: could not read the recovery record", exc_info=True)
        return None
    if not value:
        return None
    try:
        return RecoveryWindow(
            outage_start=_aware(parse_datetime(value["outage_start"])),
            first_boot=_aware(parse_datetime(value["first_boot"])),
            grace_days=int(value.get("grace_days", DEFAULT_GRACE_DAYS)),
            stale_email_days=int(value.get("stale_email_days", DEFAULT_STALE_EMAIL_DAYS)),
            applied_at=_aware(parse_datetime(value["applied_at"])) if value.get("applied_at") else None,
        )
    except (KeyError, TypeError, ValueError):
        logger.warning("outage_recovery: the recovery record is not readable; ignoring it")
        return None


def newest_activity(before: datetime) -> tuple[Optional[datetime], Optional[str]]:
    """The newest activity timestamp no later than ``before``, and where it was found."""
    newest: Optional[datetime] = None
    source: Optional[str] = None
    for table, column in ACTIVITY_COLUMNS:
        try:
            with transaction.atomic(), connection.cursor() as cursor:
                # Table and column names are the constants above, never input.
                cursor.execute(f'SELECT max("{column}") FROM "{table}" WHERE "{column}" <= %s', [before])
                value = cursor.fetchone()[0]
        except Exception:  # noqa: BLE001 - a table an old copy lacks is skipped
            logger.info("outage_recovery: no %s.%s to read", table, column)
            continue
        if value is not None:
            value = _aware(value)
            if newest is None or value > newest:
                newest, source = value, f"{table}.{column}"
    return newest, source


def resolve_window(
    *,
    outage_start: Optional[datetime],
    first_boot: Optional[datetime],
    grace_days: Optional[int],
    stale_email_days: Optional[int],
) -> tuple[RecoveryWindow, str, bool]:
    """Decide the window. Returns ``(window, where the outage start came from, already applied)``.

    Once a recovery is applied its recorded window is reused, so later runs see
    the same window and change nothing. An explicit value that disagrees with the
    record is refused rather than silently ignored.
    """
    recorded = recorded_window()
    if recorded is not None:
        clashes = []
        if outage_start is not None and _aware(outage_start) != recorded.outage_start:
            clashes.append("--outage-start")
        if first_boot is not None and _aware(first_boot) != recorded.first_boot:
            clashes.append("--first-boot")
        if grace_days is not None and grace_days != recorded.grace_days:
            clashes.append("--grace-days")
        if stale_email_days is not None and stale_email_days != recorded.stale_email_days:
            clashes.append("--stale-email-days")
        if clashes:
            raise OutageRecoveryError(
                f"a recovery was already applied at {recorded.applied_at.isoformat() if recorded.applied_at else 'an unknown time'} "
                f"with outage start {recorded.outage_start.isoformat()}, first boot {recorded.first_boot.isoformat()}, "
                f"{recorded.grace_days} grace days and {recorded.stale_email_days} stale-email days; "
                f"{', '.join(clashes)} disagree with it"
            )
        return recorded, "the recorded recovery", True

    boot = _aware(first_boot) if first_boot is not None else timezone.now()
    grace = DEFAULT_GRACE_DAYS if grace_days is None else grace_days
    stale = DEFAULT_STALE_EMAIL_DAYS if stale_email_days is None else stale_email_days
    if grace < 1:
        raise OutageRecoveryError("--grace-days must be at least 1")
    if stale < 1:
        raise OutageRecoveryError("--stale-email-days must be at least 1")
    if outage_start is not None:
        start, source = _aware(outage_start), "--outage-start"
    else:
        start, column = newest_activity(boot)
        if start is None:
            raise OutageRecoveryError("the data holds no activity timestamp; pass --outage-start")
        source = f"the newest activity in the data ({column})"
        if boot - start < MIN_DEFAULT_OUTAGE_AGE:
            raise OutageRecoveryError(
                f"the newest activity in the data ({column}, {start.isoformat()}) is less than an hour "
                "before the first boot, so this does not look like data restored after an outage; "
                "pass --outage-start"
            )
    if start >= boot:
        raise OutageRecoveryError("the outage start must be before the first boot")
    return RecoveryWindow(start, boot, grace, stale), source, False


# ---------------------------------------------------------------------------
# What falls inside the window
# ---------------------------------------------------------------------------


def _conditions(window: RecoveryWindow):
    from apps.applications.condition_evidence_service import CONDITION_STUDENT_OWED_STATES
    from apps.applications.models import ApplicationCondition

    # A date deadline falls due at the end of its day, which is inside the window
    # exactly when outage_start.date() <= deadline < first_boot.date().
    return ApplicationCondition.objects.filter(
        status__in=sorted(CONDITION_STUDENT_OWED_STATES),
        deadline__gte=window.outage_start.date(),
        deadline__lt=window.first_boot.date(),
    ).select_related("application").order_by("deadline", "id")


def _enrollments(window: RecoveryWindow):
    from apps.applications.models import Application

    return Application.objects.filter(
        status__in=ENROLLMENT_STATES,
        enrollment_confirmation_deadline__gte=window.outage_start,
        enrollment_confirmation_deadline__lt=window.first_boot,
    ).order_by("enrollment_confirmation_deadline", "id")


def _drafts(window: RecoveryWindow):
    from apps.applications.models import Application

    return Application.objects.filter(
        status="draft",
        updated_at__gte=window.draft_floor_from,
        updated_at__lt=window.first_boot,
    )


def _interviews(window: RecoveryWindow):
    from apps.applications.models import ApplicationInterview

    return ApplicationInterview.objects.filter(
        status="scheduled",
        scheduled_at__gte=window.outage_start,
        scheduled_at__lt=window.first_boot,
    ).order_by("scheduled_at", "id")


def _stale_emails(window: RecoveryWindow):
    from apps.common.models import EmailQueue

    return EmailQueue.objects.filter(
        status__in=QUEUED_EMAIL_STATES,
        created_at__lt=window.email_cutoff,
    ).order_by("created_at", "id")


def _pending_payments():
    from apps.documents.models import Payment

    return Payment.objects.filter(status="pending")


def count(window: RecoveryWindow) -> dict[str, int]:
    """The rows each category would change (or, for the last three, report). Read-only."""
    expiry_cutoff = window.first_boot - timedelta(days=DRAFT_EXPIRY_DAYS)
    drafts = _drafts(window)
    return {
        "condition_deadlines_to_move": _conditions(window).count(),
        "enrollment_deadlines_to_move": _enrollments(window).count(),
        "drafts_whose_expiry_counts_from_first_boot": drafts.count(),
        "of_which_would_expire_at_the_next_run": drafts.filter(updated_at__lt=expiry_cutoff).count(),
        "interviews_left_scheduled_for_rescheduling": _interviews(window).count(),
        "stale_queued_emails_to_mark_not_sent": _stale_emails(window).count(),
        "pending_payments_left_to_the_expiry_sweep": _pending_payments().count(),
        "of_which_pending_over_24_hours": _pending_payments()
        .filter(created_at__lt=window.first_boot - timedelta(hours=24))
        .count(),
    }


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------


def _audit(action: str, entity_type: str, entity_id, *, institution_id=None, metadata: dict) -> None:
    from apps.catalog.tenant_audit_service import TenantAuditService

    TenantAuditService.record_event(
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        actor_id=None,
        actor_role="system",
        institution_id=institution_id,
        metadata={"command": "outage_recovery", **metadata},
        retention_category="security" if action == ACTION_APPLIED else "standard",
    )


def _set_enrollment_deadlines(application_ids: list, deadline: datetime) -> int:
    """One UPDATE with the two ``applications`` BEFORE triggers off, as Spec A 3.15 does.

    ``update_applications_updated_at`` would move ``updated_at`` (retiring an issued
    slip's fingerprint) and ``set_application_defaults_trigger`` would give a
    submitted row without a tracking code a new one. Only triggers in the default
    enabled state are turned off, and only those are turned back on. Catalog
    changes are transactional, so no other session sees them off; the caller's
    transaction holds the lock until it commits.
    """
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        cursor.execute(
            "SELECT tgname FROM pg_trigger WHERE tgrelid = 'applications'::regclass "
            "AND NOT tgisinternal AND tgenabled = 'O' AND tgname = ANY(%s)",
            [list(APPLICATION_TRIGGERS)],
        )
        turned_off = [row[0] for row in cursor.fetchall()]
        for name in turned_off:
            cursor.execute(f'ALTER TABLE applications DISABLE TRIGGER "{name}"')
        cursor.execute(
            "UPDATE applications SET enrollment_confirmation_deadline = %s WHERE id = ANY(%s::uuid[])",
            [deadline, [str(value) for value in application_ids]],
        )
        changed = cursor.rowcount
        for name in turned_off:
            cursor.execute(f'ALTER TABLE applications ENABLE TRIGGER "{name}"')
    return changed


def apply(window: RecoveryWindow, *, record_exists: bool = False) -> dict[str, int]:
    """Make the changes and record the window, in one transaction. Returns what changed.

    With ``record_exists`` (a later run, on the recorded window) the record is not
    written again and, when nothing matched, nothing at all is written.
    """
    from apps.applications.models import ApplicationCondition
    from apps.common.models import EmailQueue, Setting

    now = timezone.now()
    new_deadline = window.new_deadline
    new_condition_deadline: date = new_deadline.date()
    reported = count(window)
    with transaction.atomic():
        with connection.cursor() as cursor:
            # Earlier writes in this transaction must not leave deferred checks
            # queued on ``applications``: Postgres refuses ALTER TABLE then.
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

        enrollments = list(_enrollments(window).values("id", "enrollment_confirmation_deadline", "institution_ref_id"))
        moved_enrollments = _set_enrollment_deadlines([row["id"] for row in enrollments], new_deadline) if enrollments else 0
        for row in enrollments:
            _audit(
                ACTION_ENROLLMENT_MOVED, "application", row["id"], institution_id=row["institution_ref_id"],
                metadata={
                    "from": row["enrollment_confirmation_deadline"].isoformat(),
                    "to": new_deadline.isoformat(),
                },
            )

        conditions = list(_conditions(window))
        for condition in conditions:
            old = condition.deadline
            ApplicationCondition.objects.filter(pk=condition.pk).update(deadline=new_condition_deadline, updated_at=now)
            _audit(
                ACTION_CONDITION_MOVED, "application_condition", condition.pk,
                institution_id=getattr(condition.application, "institution_ref_id", None),
                metadata={
                    "application_id": str(condition.application_id),
                    "from": old.isoformat(),
                    "to": new_condition_deadline.isoformat(),
                },
            )

        emails = list(_stale_emails(window).values("id", "status", "created_at"))
        if emails:
            EmailQueue.objects.filter(pk__in=[row["id"] for row in emails], status__in=QUEUED_EMAIL_STATES).update(
                status="failed", error_message=OUTAGE_EMAIL_REASON,
            )
        for row in emails:
            _audit(
                ACTION_EMAIL_NOT_SENT, "email_queue", row["id"],
                metadata={"reason": "outage", "from_status": row["status"], "queued_at": row["created_at"].isoformat()},
            )

        if not record_exists:
            record = RecoveryWindow(window.outage_start, window.first_boot, window.grace_days, window.stale_email_days, now)
            Setting.objects.create(
                key=SETTING_KEY,
                value=record.as_setting(),
                description=(
                    "Written by manage.py outage_recovery --apply. Draft expiry counts from first_boot for drafts "
                    "last active inside the outage, and interviews scheduled inside it are not auto-completed. "
                    "Do not edit."
                ),
                category="operations",
                is_public=False,
                created_at=now,
                updated_at=now,
            )
        changed = {
            "condition_deadlines_moved": len(conditions),
            "enrollment_deadlines_moved": moved_enrollments,
            "stale_queued_emails_marked_not_sent": len(emails),
        }
        if record_exists and not any(changed.values()):
            return changed
        _audit(
            ACTION_APPLIED, "platform", None,
            metadata={
                "outage_start": window.outage_start.isoformat(),
                "first_boot": window.first_boot.isoformat(),
                "grace_days": window.grace_days,
                "stale_email_days": window.stale_email_days,
                "changed": changed,
                "reported": {
                    key: reported[key]
                    for key in (
                        "drafts_whose_expiry_counts_from_first_boot",
                        "interviews_left_scheduled_for_rescheduling",
                        "pending_payments_left_to_the_expiry_sweep",
                    )
                },
            },
        )
    logger.info("outage_recovery applied: %s", changed)
    return changed

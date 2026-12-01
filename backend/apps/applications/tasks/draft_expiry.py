"""Draft expiry reminder and cleanup task."""

import logging
from datetime import timedelta

from celery import shared_task
from django.db import DatabaseError
from django.db.models import Q
from django.utils import timezone

from ._locks import acquire_task_lock, release_task_lock

logger = logging.getLogger(__name__)

# Bound the per-run work so a single sweep stays cheap and predictable
# (system-performance-hardening R6.4: process at most 50 records per run).
MAX_DRAFTS_PER_RUN = 50

EXPIRY_AGE_DAYS = 30

# Drafts the database refused to expire (fixall F2.11, finding W4-R1-2, decided
# 2026-11-30 under the owner's full approval) are kept out of the following runs'
# slices for this long, then tried once more, so they cannot hold the 50-row slice
# run after run. The ids live in the shared cache with when each was refused; a lost
# cache only means they are tried, and reported, again.
REFUSED_DRAFTS_CACHE_KEY = "draft_expiry:refused"
REFUSED_DRAFT_RETRY_AFTER_SECONDS = 7 * 24 * 60 * 60


def _idle_before(cutoff, window=None) -> Q:
    """Drafts whose idle time started before ``cutoff``.

    Idle time normally starts at ``updated_at``. After an outage recovery
    (``manage.py outage_recovery --apply``, fixall F1.3, decided 2026-11-30 under
    the owner's full approval) it starts at the recorded first boot for a draft
    last active inside the outage, so a draft does not expire for time the
    platform was offline. No draft row is written for this: ``window`` is the
    recorded recovery, read once per run.
    """
    idle = Q(updated_at__lt=cutoff)
    if window is not None and window.first_boot >= cutoff:
        # Their idle time starts at the first boot, which is not before ``cutoff``.
        idle &= ~Q(updated_at__gte=window.draft_floor_from, updated_at__lt=window.first_boot)
    return idle


def _cannot_expire(expiry_cutoff, window=None) -> Q:
    """Drafts old enough to expire that the database would refuse to expire.

    Spec B task 6.5 (option B, decided 2026-11-21 under the owner's full
    approval). ``chk_applications_canonical_assignment`` lets a row leave
    ``draft`` only with all four canonical ids, or when it is quarantined, so an
    unassigned 30-day draft cannot become ``expired``. Before this, one such
    draft in the batch made the whole bulk transition fail, and every draft in
    the run stayed unexpired. They are left as drafts (quarantine stays reserved
    for the backfill and operator actions), counted in the log, and kept out of
    the run's slice so they can never fill it. Being past the reminder window,
    they get no reminder either.
    """
    missing_an_id = (
        Q(institution_ref__isnull=True)
        | Q(canonical_program__isnull=True)
        | Q(program_offering__isnull=True)
        | Q(intake_ref__isnull=True)
    )
    return _idle_before(expiry_cutoff, window) & Q(assignment_quarantined=False) & missing_an_id


def _count_unexpirable_drafts(application_model, expiry_cutoff, window=None):
    """How many drafts this run skips because they cannot expire (log only)."""
    try:
        return application_model.objects.filter(
            _cannot_expire(expiry_cutoff, window), status="draft"
        ).count()
    except Exception:  # noqa: BLE001 - a count for the log must never stop the sweep
        logger.warning("draft_expiry_reminder_task: could not count unassigned drafts", exc_info=True)
        return None


def _recently_refused(now) -> dict[str, float]:
    """Drafts refused within the retry window: ``{id: refused_at (epoch seconds)}``."""
    try:
        from django.core.cache import cache

        stored = cache.get(REFUSED_DRAFTS_CACHE_KEY) or {}
    except Exception:  # noqa: BLE001 - a lost list only means another try
        logger.warning("draft_expiry_reminder_task: could not read the refused drafts", exc_info=True)
        return {}
    oldest = now.timestamp() - REFUSED_DRAFT_RETRY_AFTER_SECONDS
    return {
        str(key): float(at)
        for key, at in dict(stored).items()
        if isinstance(at, (int, float)) and at > oldest
    }


def _remember_refused(refused_ids, known: dict[str, float], now) -> None:
    """Add ``refused_ids`` to ``known`` (still-due entries) as the list the next runs skip."""
    entries = dict(known)
    entries.update({str(draft_id): now.timestamp() for draft_id in refused_ids})
    try:
        from django.core.cache import cache

        cache.set(REFUSED_DRAFTS_CACHE_KEY, entries, timeout=REFUSED_DRAFT_RETRY_AFTER_SECONDS)
    except Exception:  # noqa: BLE001 - the sweep's own result must not depend on it
        logger.warning("draft_expiry_reminder_task: could not record the refused drafts", exc_info=True)


def _report_refused(refused: int, attempted: int) -> None:
    """Tell GlitchTip that drafts could not be expired: counts only, no ids or PII.

    The batch was refused and so was the one-at-a-time retry for these rows, which
    points at a cause outside the rows (for example a restored database without the
    system actor). The task's WARNING logs reach no error tracker, so this is the one
    report (finding W4-R1-2).
    """
    try:
        import sentry_sdk

        sentry_sdk.capture_message(
            f"draft_expiry_reminder_task: {refused} of {attempted} draft(s) could not be expired "
            "(the batch and the one-at-a-time retry were both refused)",
            level="error",
            tags={"task": "draft_expiry_reminder_task", "outcome": "expiry_refused"},
            extras={"refused": refused, "attempted": attempted},
        )
    except Exception:  # noqa: BLE001 - reporting must never change the sweep
        logger.warning("draft_expiry_reminder_task: could not report the refusal to GlitchTip", exc_info=True)


def _expire_drafts(drafts, *, transition_applications_bulk, application_model, changed_by):
    """Expire ``drafts``, one row at a time if the batch is refused.

    The batch is one bulk update in one transaction, so a single row the
    database refuses would roll back every row in it. When that happens the
    drafts are re-read and expired one by one, each in its own transaction, so
    a refused row costs only itself. Returns ``(transitioned, refused_ids)``;
    when any row is still refused, the count is reported to GlitchTip.
    """
    kwargs = {
        "new_status": "expired",
        "changed_by": changed_by,
        "notes": "Draft expired after 30 days of inactivity.",
        "ip_address": "",
        "user_agent": "celery/draft_expiry_reminder_task",
    }
    try:
        return transition_applications_bulk(drafts, **kwargs), []
    except DatabaseError:
        logger.warning(
            "draft_expiry_reminder_task: the batch expiry of %d draft(s) was refused; "
            "expiring them one at a time",
            len(drafts),
            exc_info=True,
        )
    transitioned = []
    refused_ids = []
    # The bulk helper changed the in-memory rows before the refused write, so
    # read them again rather than reusing them.
    for application in application_model.objects.filter(
        id__in=[draft.id for draft in drafts], status="draft"
    ):
        try:
            transitioned.extend(transition_applications_bulk([application], **kwargs))
        except DatabaseError:
            refused_ids.append(application.id)
    if refused_ids:
        logger.warning("draft_expiry_reminder_task: %d draft(s) could not be expired", len(refused_ids))
        _report_refused(len(refused_ids), len(drafts))
    return transitioned, refused_ids


@shared_task(bind=True, max_retries=0, soft_time_limit=300, time_limit=360)
def draft_expiry_reminder_task(self):
    """Send reminders for stale drafts and expire drafts older than 30 days.

    Runs daily at 06:00 UTC.
    - Drafts with no updates in 7+ days: send reminder notification + email.
    - Drafts 27-30 days old: include urgency indicator ("Your draft will expire in X days").
    - Drafts 30+ days old: transition to 'expired' status and notify student.

    Persistence is batched (system-performance-hardening R6.4): the 30-day
    expiry transitions are applied with a single bulk update + bulk history
    insert via ``transition_applications_bulk``, and every reminder/expiry
    notification and email is written with one bulk insert each. Reminder
    deduplication uses a single lookup instead of one ``exists()`` per draft.
    Requirements: 4.1-4.3, 4.9
    """
    if not acquire_task_lock("draft_expiry_reminder_task"):
        logger.info("draft_expiry_reminder_task: skipped (already running)")
        return
    try:
        from apps.applications.models import Application
        from apps.applications.services import (
            SYSTEM_ACTOR_ID,
            transition_applications_bulk,
        )
        from apps.common.models import Notification
        from apps.common.outage_recovery import recorded_window
        from apps.common.outbox import create_notifications_bulk, queue_emails_bulk

        logger.info("draft_expiry_reminder_task: starting")

        now = timezone.now()
        seven_days_ago = now - timedelta(days=7)
        expiry_cutoff = now - timedelta(days=EXPIRY_AGE_DAYS)
        # After an outage recovery, idle time for drafts last active inside the
        # outage counts from the first boot (fixall F1.3).
        window = recorded_window()

        def idle_since(app):
            return window.draft_idle_since(app.updated_at) if window is not None else app.updated_at

        # Drafts that cannot expire (unassigned, 30+ days) are kept out of the
        # slice, so they can never fill it and starve the drafts that can. So are
        # drafts the database refused to expire in an earlier run, until their
        # retry is due (fixall F2.11). The slice is taken oldest first, in a stable
        # order, so which drafts a run reaches does not depend on the table's layout.
        refused_before = _recently_refused(now)
        stale_drafts = list(
            Application.objects.filter(
                ~_cannot_expire(expiry_cutoff, window),
                _idle_before(seven_days_ago, window),
                status="draft",
            )
            .exclude(id__in=list(refused_before))
            .order_by("updated_at", "id")[:MAX_DRAFTS_PER_RUN]
        )
        skipped_unassigned = _count_unexpirable_drafts(Application, expiry_cutoff, window)
        if skipped_unassigned:
            logger.info(
                "draft_expiry_reminder_task: skipped %d unassigned draft(s) older than %d days "
                "(the database refuses to expire a draft without its canonical ids)",
                skipped_unassigned,
                EXPIRY_AGE_DAYS,
            )

        # Split the candidates into the 30-day expiry cohort and the reminder
        # cohort (mutually exclusive).
        expiring_drafts = []
        reminder_drafts = []
        for app in stale_drafts:
            if (now - idle_since(app)).days >= EXPIRY_AGE_DAYS:
                expiring_drafts.append(app)
            else:
                reminder_drafts.append(app)

        notification_specs = []
        email_specs = []

        # --- 30-day expiry cohort: one bulk transition + bulk notify/email ---
        expired_count = 0
        expiry_failed = 0
        refused_now = []
        if expiring_drafts:
            transitioned, refused_now = _expire_drafts(
                expiring_drafts,
                transition_applications_bulk=transition_applications_bulk,
                application_model=Application,
                changed_by=SYSTEM_ACTOR_ID,
            )
            expiry_failed = len(refused_now)
            expired_count = len(transitioned)
            for app, _old in transitioned:
                notification_specs.append(
                    {
                        "user_id": app.user_id,
                        "title": "Application Draft Expired",
                        "message": (
                            f"Your draft application for {app.program} ({app.intake}) "
                            f"has expired after 30 days of inactivity. "
                            f"You may start a new application at any time."
                        ),
                        "type": "warning",
                        "priority": "high",
                        "action_url": "/student/dashboard",
                        "idempotency_key": f"draft_expired_{app.id}",
                    }
                )
                email_specs.append(
                    {
                        "recipient_email": app.email,
                        "subject": "Application Draft Expired",
                        "body": (
                            f"<p>Dear {app.full_name},</p>"
                            f"<p>Your draft application for <strong>{app.program}</strong> "
                            f"({app.intake}) has expired after 30 days of inactivity.</p>"
                            f"<p>You may start a new application at any time.</p>"
                            f"<p>Best regards,<br>Beanola Admissions</p>"
                        ),
                    }
                )

        # --- Reminder cohort: one batched dedup lookup, then bulk notify/email ---
        reminders_sent = 0
        if reminder_drafts:
            today_stamp = now.strftime("%Y-%m-%d")
            dedup_keys = {
                app.id: f"draft_reminder_{app.id}_{today_stamp}" for app in reminder_drafts
            }
            already_sent = set(
                Notification.objects.filter(
                    idempotency_key__in=list(dedup_keys.values()),
                ).values_list("idempotency_key", flat=True)
            )

            for app in reminder_drafts:
                dedup_key = dedup_keys[app.id]
                if dedup_key in already_sent:
                    continue

                # The message states the real time since the last update; the
                # expiry countdown runs from when the idle time started.
                days_since_update = (now - app.updated_at).days
                days_until_expiry = EXPIRY_AGE_DAYS - (now - idle_since(app)).days
                if days_until_expiry <= 3:
                    urgency_msg = (
                        f" Your draft will expire in {days_until_expiry} "
                        f"day{'s' if days_until_expiry != 1 else ''}."
                    )
                else:
                    urgency_msg = ""

                message = (
                    f"Your draft application for {app.program} ({app.intake}) "
                    f"has not been updated in {days_since_update} days. "
                    f"Please log in to complete and submit your application.{urgency_msg}"
                )

                notification_specs.append(
                    {
                        "user_id": app.user_id,
                        "title": "Complete Your Application Draft",
                        "message": message,
                        "type": "info",
                        "priority": "high" if days_until_expiry <= 3 else "normal",
                        "action_url": f"/student/application/{app.id}",
                        "idempotency_key": dedup_key,
                    }
                )

                email_subject = (
                    "Your Application Draft Will Expire Soon"
                    if days_until_expiry <= 3
                    else "Reminder: Complete Your Application"
                )
                email_specs.append(
                    {
                        "recipient_email": app.email,
                        "subject": email_subject,
                        "body": (
                            f"<p>Dear {app.full_name},</p>"
                            f"<p>{message}</p>"
                            f"<p>Best regards,<br>Beanola Admissions</p>"
                        ),
                    }
                )
                reminders_sent += 1

        # --- Flush all side-effects with one bulk insert per table ---
        if notification_specs:
            try:
                create_notifications_bulk(notification_specs)
            except Exception:
                logger.exception("draft_expiry_reminder_task: bulk notification insert failed")
        if email_specs:
            try:
                queue_emails_bulk(email_specs)
            except Exception:
                logger.exception("draft_expiry_reminder_task: bulk email insert failed")

        # The next runs skip what was refused now, until its retry is due. Entries
        # past their retry are already dropped from ``refused_before``.
        if refused_now:
            _remember_refused(refused_now, refused_before, now)

        if reminders_sent or expired_count:
            logger.info(
                "draft_expiry_reminder_task: sent %d reminders, expired %d drafts",
                reminders_sent,
                expired_count,
            )
        return {
            # A run that could not expire a draft it should have says so (W4-R1-2).
            "status": "failed" if expiry_failed else "ok",
            "reminders_sent": reminders_sent,
            "expired": expired_count,
            "expiry_failed": expiry_failed,
            "skipped_unassigned": skipped_unassigned or 0,
            "skipped_refused": len(refused_before),
        }
    finally:
        release_task_lock("draft_expiry_reminder_task")

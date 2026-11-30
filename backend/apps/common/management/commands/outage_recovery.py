"""Report, and with --apply repair, what fell due while the platform was offline.

Runs once on the first boot after an outage, with web and the worker up, beat not
created and OUTBOUND_EMAIL_HOLD on (docs/runbooks/new-server-deploy.md, section
6). Dry run by default. The rules and their reasons are in
``apps/common/outage_recovery.py`` (fixall F1.3, decided 2026-11-30 under the
owner's full approval).

    python manage.py outage_recovery                      # dry run: counts, and the --apply command to run
    python manage.py outage_recovery --apply --outage-start 2026-10-09T14:00:00+00:00 --grace-days 14 --stale-email-days 7

``--apply`` needs ``--outage-start``: the dry run works out the default and prints
the exact command, so the window repaired is the window whose counts the schools
saw (F1-R1-7). A second ``--apply``, with or without flags, reuses the recorded
window and changes nothing.
"""
from __future__ import annotations

from datetime import datetime
from datetime import timezone as dt_timezone

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.common import outage_recovery as recovery

LABELS = {
    "condition_deadlines_to_move": "condition deadlines that fell due in the outage (moved)",
    "enrollment_deadlines_to_move": "enrolment-confirmation deadlines that fell due in the outage (moved)",
    "drafts_whose_expiry_counts_from_first_boot": "drafts last active in the outage window (expiry counts from the first boot)",
    "of_which_would_expire_at_the_next_run": "  of which would otherwise expire at the next run",
    "interviews_left_scheduled_for_rescheduling": "interviews whose time passed in the outage (left scheduled, never auto-completed: reschedule them)",
    "stale_queued_emails_to_mark_not_sent": "queued emails older than the stale-email days, queued before the outage (marked not sent, reason outage)",
    "pending_payments_left_to_the_expiry_sweep": "pending payments (left alone: the expiry sweep asks the provider first)",
    "of_which_pending_over_24_hours": "  of which pending more than 24 hours at the first boot",
}


def _moment(value: str) -> datetime:
    parsed = parse_datetime(value)
    if parsed is None:
        raise ValueError(f"not an ISO 8601 date and time: {value!r}")
    return parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed, dt_timezone.utc)


class Command(BaseCommand):
    help = (
        "Report, and with --apply repair, what fell due while the platform was offline: "
        "condition and enrolment deadlines, draft expiry, past interviews and stale queued email."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--apply", action="store_true",
            help="Make the changes. Without it nothing is written. Needs --outage-start (the dry run prints the command).",
        )
        parser.add_argument(
            "--outage-start", type=_moment, default=None,
            help=(
                "When the old server stopped (ISO 8601). Dry-run default: the newest activity before the latest "
                f"gap of {int(recovery.MIN_OUTAGE_GAP.total_seconds() // 3600)} hours or more in the data."
            ),
        )
        parser.add_argument(
            "--first-boot", type=_moment, default=None,
            help=(
                "The end of the outage window: when lifecycle processing resumes, normally this --apply run "
                "just before beat starts (ISO 8601). Default: now."
            ),
        )
        parser.add_argument(
            "--grace-days", type=int, default=None,
            help=f"Days after the first boot that moved deadlines get. Default: {recovery.DEFAULT_GRACE_DAYS}.",
        )
        parser.add_argument(
            "--stale-email-days", type=int, default=None,
            help=(
                "Mail the old server queued that is older than this at the first boot is never sent. "
                f"Default: {recovery.DEFAULT_STALE_EMAIL_DAYS}."
            ),
        )

    def handle(self, *args, **options):
        try:
            window, source, already_applied = recovery.resolve_window(
                outage_start=options["outage_start"],
                first_boot=options["first_boot"],
                grace_days=options["grace_days"],
                stale_email_days=options["stale_email_days"],
                for_apply=options["apply"],
            )
        except recovery.OutageRecoveryError as exc:
            raise CommandError(str(exc)) from exc

        mode = "APPLY" if options["apply"] else "DRY RUN"
        self.stdout.write(f"outage_recovery: {mode}")
        self.stdout.write(f"  outage start : {window.outage_start.isoformat()}  (from {source})")
        self.stdout.write(f"  first boot   : {window.first_boot.isoformat()}")
        self.stdout.write(
            f"  grace days   : {window.grace_days}  -> moved deadlines become {window.new_deadline.isoformat()}"
        )
        self.stdout.write(
            f"  stale emails : queued no later than the outage start and before {window.email_cutoff.isoformat()} "
            f"({window.stale_email_days} days)"
        )
        if already_applied:
            applied = window.applied_at.isoformat() if window.applied_at else "an unknown time"
            self.stdout.write(f"  recorded     : a recovery was applied at {applied}; its window is reused")

        counts = recovery.count(window)
        for key, label in LABELS.items():
            self.stdout.write(f"  {counts[key]:>6}  {label}")

        if not options["apply"]:
            self.stdout.write(self.style.WARNING("DRY RUN: nothing was changed."))
            if not already_applied:
                self.stdout.write("To repair exactly this window, run:")
                self.stdout.write(
                    "  " + recovery.apply_command(window, first_boot_given=options["first_boot"] is not None)
                )
                self.stdout.write(
                    "  (without --first-boot the window ends when --apply runs, so deadlines that fall due "
                    "between this dry run and --apply are repaired too)"
                )
            return

        changed = recovery.apply(window, record_exists=already_applied)
        if not any(changed.values()) and already_applied:
            self.stdout.write(self.style.SUCCESS("Nothing to change: the recovery was already applied."))
            return
        for key, value in changed.items():
            self.stdout.write(f"  changed: {key} = {value}")
        self.stdout.write(self.style.SUCCESS("outage_recovery applied."))

"""The outbound email hold (fixall F1.3, decided 2026-11-30 under the owner's full approval).

The first boot after the outage starts web and the worker with
``OUTBOUND_EMAIL_HOLD`` on: the platform sends nothing, and every queued
``EmailQueue`` row is left as it is (``pending`` stays ``pending``, a ``retrying``
row keeps its retry count) so it is sent once the hold is lifted. The one direct
send outside the queue, the duplicate-registration notice, is skipped. The hold
is off unless the environment turns it on; production does not force it.
"""
from __future__ import annotations

import re
import uuid
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from django.conf import settings
from django.test import override_settings
from django.utils import timezone

from apps.common.models import EmailQueue
from apps.common.tasks import (
    EMAIL_STATUS_PENDING,
    EMAIL_STATUS_PROCESSING,
    EMAIL_STATUS_RETRYING,
    process_pending_emails_task,
    send_email_task,
)

pytestmark = pytest.mark.django_db

# Both providers configured, so only the hold can explain a send that does not happen.
PROVIDERS = {"EMAIL_HOST_USER": "smtp-user", "RESEND_API_KEY": "re_synthetic"}


def _queued(status: str, *, age: timedelta, retry_count: int = 0) -> EmailQueue:
    row = EmailQueue.objects.create(
        recipient_email=f"hold.{uuid.uuid4().hex[:8]}@example.com",
        subject="Synthetic",
        body="<p>Synthetic</p>",
        status=status,
        retry_count=retry_count,
        error_message="",
    )
    EmailQueue.objects.filter(pk=row.pk).update(created_at=timezone.now() - age)
    row.refresh_from_db()
    return row


def _state(row: EmailQueue) -> tuple:
    row.refresh_from_db()
    return (row.status, row.retry_count, row.error_message, row.sent_at)


def test_the_hold_is_off_unless_the_environment_turns_it_on():
    assert settings.OUTBOUND_EMAIL_HOLD is False
    prod = Path(settings.BASE_DIR) / "config" / "settings" / "prod.py"
    assert not re.search(r"^\s*OUTBOUND_EMAIL_HOLD\s*=", prod.read_text(), re.MULTILINE), (
        "production must not force the hold; the runbook turns it on for the first boot"
    )


@override_settings(OUTBOUND_EMAIL_HOLD=True, **PROVIDERS)
@pytest.mark.parametrize("status,retries", [(EMAIL_STATUS_PENDING, 0), (EMAIL_STATUS_RETRYING, 2)])
def test_a_held_email_is_not_sent_and_the_row_is_left_as_it_was(status, retries):
    row = _queued(status, age=timedelta(minutes=30), retry_count=retries)
    before = _state(row)
    with patch("apps.common.tasks._send_via_smtp") as smtp, patch("apps.common.tasks._send_via_resend") as resend:
        send_email_task.run(str(row.id))
    smtp.assert_not_called()
    resend.assert_not_called()
    assert _state(row) == before


@override_settings(OUTBOUND_EMAIL_HOLD=True, **PROVIDERS)
def test_the_sweep_dispatches_and_reclaims_nothing_while_held():
    pending = _queued(EMAIL_STATUS_PENDING, age=timedelta(hours=3))
    retrying = _queued(EMAIL_STATUS_RETRYING, age=timedelta(hours=3), retry_count=1)
    processing = _queued(EMAIL_STATUS_PROCESSING, age=timedelta(hours=3))
    before = {row.pk: _state(row) for row in (pending, retrying, processing)}
    with patch("apps.common.tasks.send_email_task.delay") as delay:
        process_pending_emails_task.run()
    delay.assert_not_called()
    assert {row.pk: _state(row) for row in (pending, retrying, processing)} == before


@override_settings(OUTBOUND_EMAIL_HOLD=False, **PROVIDERS)
def test_without_the_hold_the_queued_email_is_sent():
    row = _queued(EMAIL_STATUS_PENDING, age=timedelta(minutes=30))
    with patch("apps.common.tasks._send_via_smtp", return_value=True) as smtp:
        send_email_task.run(str(row.id))
    smtp.assert_called_once()


def test_email_queued_during_the_hold_goes_out_with_the_sweep_once_the_hold_lifts():
    """Found by the F1.9 rehearsal: ``queue_email`` left ``created_at`` NULL.

    The column's database default never applies, because Django inserts the model's
    NULL. The sweep picks pending rows by ``created_at < now - 2 minutes``, so a NULL
    row was never swept: an email held while the hold was on (or one whose dispatch
    failed because the broker was down) stayed pending for ever after the hold lifted.
    """
    from freezegun import freeze_time

    from apps.common.outbox import queue_email

    with override_settings(OUTBOUND_EMAIL_HOLD=True, **PROVIDERS):
        row = queue_email(recipient_email="held.reset@example.com", subject="Synthetic", body="<p>Synthetic</p>",
                          dispatch=False)
        send_email_task.run(str(row.id))  # what the on-commit dispatch runs: held, left pending
    row.refresh_from_db()
    assert row.status == EMAIL_STATUS_PENDING
    assert row.created_at is not None, "queue_email must record when the email was queued"

    with override_settings(OUTBOUND_EMAIL_HOLD=False, **PROVIDERS), freeze_time(timezone.now() + timedelta(minutes=5)), \
            patch("apps.common.tasks.send_email_task.delay") as delay:
        process_pending_emails_task.run()
    assert [call.args[0] for call in delay.call_args_list] == [str(row.id)], "the sweep re-dispatches the held email"


@override_settings(OUTBOUND_EMAIL_HOLD=True, RATELIMIT_ENABLE=False)
def test_the_duplicate_registration_notice_is_not_sent_while_held(client):
    from apps.accounts.models import Profile

    email = f"hold.existing.{uuid.uuid4().hex[:8]}@example.com"
    now = timezone.now()
    Profile.objects.create(
        id=uuid.uuid4(), email=email, first_name="Held", last_name="Student",
        role="student", is_active=True, created_at=now, updated_at=now,
    )
    with patch("django.core.mail.send_mail") as send_mail:
        response = client.post(
            "/api/v1/auth/register/",
            {
                "email": email, "password": "SyntheticPass123!", "first_name": "Held",
                "last_name": "Student", "phone": "0971234567",
            },
            content_type="application/json",
        )
    assert response.status_code == 201, response.content
    send_mail.assert_not_called()

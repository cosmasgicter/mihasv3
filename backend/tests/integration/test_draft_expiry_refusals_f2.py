"""Draft expiry when the database refuses (fixall-2026-11-30, item F2.11).

Finding W4-R1-2: when the bulk transition and the one-at-a-time retry both failed,
``draft_expiry_reminder_task`` logged two warnings and returned normally, and the
WARNING logs reach no error tracker, so GlitchTip heard nothing. The refused rows
stayed in the run's 50-row slice, so 50 of them would hold it every day.

Decided 2026-11-30 under the owner's full approval:

- a refusal the retry cannot clear is reported to GlitchTip with counts only (no
  id, name, email or application number), and the run's result says ``failed``;
- a refused draft is kept out of the next runs' slices until its retry is due
  (seven days), and the slice is taken oldest first in a stable order.
"""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.db import IntegrityError
from django.utils import timezone

from apps.applications.models import Application
from tests.tenant_fixtures import build_application, build_tenant_world, user_triggers_disabled

pytestmark = pytest.mark.django_db

REFUSED_LIST_KEY = "draft_expiry:refused"


@pytest.fixture(autouse=True)
def system_actor_profile(db):
    """The system actor the expiry writes as (as in ``test_draft_expiry_assignment_6_5.py``)."""
    import uuid

    from apps.accounts.models import Profile
    from apps.applications.services import SYSTEM_ACTOR_ID

    profile, _ = Profile.objects.get_or_create(
        id=uuid.UUID(SYSTEM_ACTOR_ID),
        defaults={
            "email": "system@mihas.internal",
            "role": "super_admin",
            "is_active": False,
            "first_name": "System",
            "last_name": "Actor",
        },
    )
    return profile


@pytest.fixture(autouse=True)
def empty_refusal_list():
    cache.delete(REFUSED_LIST_KEY)
    yield
    cache.delete(REFUSED_LIST_KEY)


def _draft(world, *, days_old: int) -> Application:
    application = build_application(
        student=world.student,
        institution=world.institution,
        canonical_program=world.canonical_program,
        offering=world.offering,
        intake=world.intake,
    )
    with user_triggers_disabled():
        Application.objects.filter(id=application.id).update(
            updated_at=timezone.now() - timedelta(days=days_old)
        )
    application.refresh_from_db()
    return application


def _run():
    from apps.applications.tasks import draft_expiry_reminder_task

    return draft_expiry_reminder_task()


def _status(application) -> str:
    return Application.objects.values_list("status", flat=True).get(id=application.id)


def _refusing(*refused_ids):
    """A ``transition_applications_bulk`` that refuses every batch holding a refused id.

    With no ids it refuses everything: the batch and every one-row retry.
    """
    from apps.applications import services

    real_bulk = services.transition_applications_bulk
    refused = {str(i) for i in refused_ids}

    def bulk(applications, **kwargs):
        applications = list(applications)
        if not refused or any(str(a.id) in refused for a in applications):
            raise IntegrityError("simulated refusal")
        return real_bulk(applications, **kwargs)

    return patch("apps.applications.services.transition_applications_bulk", side_effect=bulk)


def test_a_refusal_the_retry_cannot_clear_is_reported_with_counts_only():
    world = build_tenant_world(with_application=False)
    first = _draft(world, days_old=35)
    second = _draft(world, days_old=36)

    with _refusing(), patch("sentry_sdk.capture_message") as capture:
        result = _run()

    # Reported once, with counts (before the fix: never reported).
    capture.assert_called_once()
    assert result["status"] == "failed"
    assert result["expiry_failed"] == 2
    assert _status(first) == _status(second) == "draft"
    message = capture.call_args.args[0]
    kwargs = capture.call_args.kwargs
    assert kwargs["level"] == "error"
    assert "2 of 2 draft(s) could not be expired" in message
    assert kwargs["extras"] == {"refused": 2, "attempted": 2}
    reported = f"{message} {kwargs!r}"
    for application in (first, second):
        for personal in (
            str(application.id),
            application.email,
            application.full_name,
            application.application_number,
            application.public_tracking_code,
        ):
            assert personal not in reported


def test_a_run_with_nothing_refused_reports_nothing_and_says_ok():
    world = build_tenant_world(with_application=False)
    draft = _draft(world, days_old=35)

    with patch("sentry_sdk.capture_message") as capture:
        result = _run()

    assert _status(draft) == "expired"
    assert result["status"] == "ok"
    assert result["expiry_failed"] == 0
    capture.assert_not_called()


def test_a_refused_draft_does_not_hold_the_next_runs_slice():
    world = build_tenant_world(with_application=False)
    refused = _draft(world, days_old=36)
    other = _draft(world, days_old=35)

    with patch("apps.applications.tasks.draft_expiry.MAX_DRAFTS_PER_RUN", 1), _refusing(
        refused.id
    ), patch("sentry_sdk.capture_message"):
        first_run = _run()
        second_run = _run()

    # The next run skips the refused draft, so its slice reaches the other one
    # (before the fix: the refused draft took the one-row slice again).
    assert _status(other) == "expired"
    assert _status(refused) == "draft"
    # The first run's one-row slice is the oldest draft, which is refused.
    assert first_run["expiry_failed"] == 1
    assert first_run["status"] == "failed"
    assert second_run["skipped_refused"] == 1
    assert second_run["status"] == "ok"
    # The list holds ids and times, nothing else.
    stored = cache.get(REFUSED_LIST_KEY)
    assert list(stored) == [str(refused.id)]
    assert isinstance(stored[str(refused.id)], float)


def test_a_refused_draft_is_tried_again_once_its_retry_is_due():
    world = build_tenant_world(with_application=False)
    refused = _draft(world, days_old=36)

    with _refusing(refused.id), patch("sentry_sdk.capture_message"):
        assert _run()["expiry_failed"] == 1
    # Eight days later the retry is due; whatever refused it has been fixed.
    cache.set(REFUSED_LIST_KEY, {str(refused.id): (timezone.now() - timedelta(days=8)).timestamp()})

    result = _run()

    assert result["skipped_refused"] == 0
    assert _status(refused) == "expired"

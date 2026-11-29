"""Draft expiry on the real schema (Spec B task 6.5, option B).

``chk_applications_canonical_assignment`` lets a row leave ``draft`` only with
all four canonical ids, or when it is quarantined. ``draft_expiry_reminder_task``
used to expire its whole 30-day cohort in one bulk update, so a single
unassigned draft made the update fail and no draft in the run expired.

Decided 2026-11-21 under the owner's full approval: unassigned drafts are
skipped and counted (no personal data in the log), they are kept out of the
run's slice so they cannot starve it, they get neither the expiry message nor a
daily reminder, and a row the database still refuses costs only itself.
"""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import IntegrityError
from django.utils import timezone

from apps.applications.models import Application
from apps.common.models import EmailQueue, Notification
from tests.tenant_fixtures import build_application, build_tenant_world, user_triggers_disabled

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def system_actor_profile(db):
    """The system actor the expiry writes as (``backend/scripts/system_actor_seed.sql``).

    The test database is schema-only: the baseline's history already names the
    seed script, so the session does not run it. Same row as the seed, as in
    ``tests/integration/test_system_actor_transitions.py``.
    """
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


def _draft(world, *, days_old: int, assigned: bool = True) -> Application:
    application = build_application(
        student=world.student,
        institution=world.institution,
        canonical_program=world.canonical_program,
        offering=world.offering,
        intake=world.intake,
        with_canonical_ids=assigned,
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


def _messages_for(application) -> tuple[int, int]:
    notifications = Notification.objects.filter(idempotency_key__contains=str(application.id)).count()
    emails = EmailQueue.objects.filter(recipient_email=application.email).count()
    return notifications, emails


def test_an_unassigned_old_draft_no_longer_stops_the_others_from_expiring():
    world = build_tenant_world(with_application=False)
    assigned = _draft(world, days_old=35)
    unassigned = _draft(world, days_old=35, assigned=False)

    result = _run()

    assert _status(assigned) == "expired"
    assert _status(unassigned) == "draft"
    assert result["expired"] >= 1
    assert result["skipped_unassigned"] >= 1
    assert result["expiry_failed"] == 0


def test_a_skipped_draft_gets_neither_the_expiry_message_nor_a_reminder():
    world = build_tenant_world(with_application=False)
    unassigned = _draft(world, days_old=35, assigned=False)

    _run()
    _run()

    assert _messages_for(unassigned) == (0, 0)


def test_unassigned_old_drafts_cannot_fill_the_slice():
    world = build_tenant_world(with_application=False)
    _draft(world, days_old=40, assigned=False)
    _draft(world, days_old=41, assigned=False)
    assigned = _draft(world, days_old=35)

    with patch("apps.applications.tasks.draft_expiry.MAX_DRAFTS_PER_RUN", 1):
        result = _run()

    assert _status(assigned) == "expired"
    assert result["expired"] == 1
    assert result["skipped_unassigned"] >= 2


def test_a_row_the_database_refuses_costs_only_itself():
    """When the batch is refused, the drafts are expired one at a time."""
    from apps.applications import services

    world = build_tenant_world(with_application=False)
    first = _draft(world, days_old=35)
    refused = _draft(world, days_old=36)
    real_bulk = services.transition_applications_bulk

    def bulk(applications, **kwargs):
        applications = list(applications)
        if len(applications) > 1 or applications[0].id == refused.id:
            raise IntegrityError("simulated refusal")
        return real_bulk(applications, **kwargs)

    with patch("apps.applications.services.transition_applications_bulk", side_effect=bulk):
        result = _run()

    assert _status(first) == "expired"
    assert _status(refused) == "draft"
    assert result["expiry_failed"] == 1
    assert result["expired"] >= 1

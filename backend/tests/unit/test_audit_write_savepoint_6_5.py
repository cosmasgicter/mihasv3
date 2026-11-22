"""A refused audit row must not break the caller's transaction (Spec B task 6.5).

``PaymentAuditService.record_payment_event`` and ``TenantAuditService.record_event``
promise to never raise, so that a payment transition or a tenant write is never
undone by an audit problem. On PostgreSQL that promise needs a savepoint: without
one a failed INSERT aborts the whole surrounding transaction, the swallowed error
comes back as ``TransactionManagementError`` on the caller's next query, and the
transition is rolled back after all.

The real schema made this reachable: ``audit_logs.actor_id`` has a foreign key to
``profiles`` (``audit_logs_actor_id_fkey``), which the model-built test database
never had. These tests write an event whose actor is not a profile inside an
atomic block and check that the block's own work survives.
"""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction

from apps.catalog.tenant_audit_service import TenantAuditService
from apps.common.models import AuditLog
from apps.documents.payment_audit_service import PaymentAuditService
from tests.tenant_fixtures import build_profile

pytestmark = pytest.mark.django_db


def _not_a_profile() -> uuid.UUID:
    return uuid.uuid4()


def test_the_actor_foreign_key_exists_in_the_test_database():
    """The precondition the rest of this file relies on."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'audit_logs'::regclass AND conname = 'audit_logs_actor_id_fkey'"
        )
        row = cursor.fetchone()
    assert row is not None and "REFERENCES profiles(id)" in row[0]


def test_a_refused_payment_event_leaves_the_callers_transaction_usable():
    with transaction.atomic():
        student = build_profile(role="student")
        PaymentAuditService.record_payment_event(
            action="payment.transitioned",
            payment_id=uuid.uuid4(),
            application_id=None,
            actor_id=_not_a_profile(),
            actor_role="admin",
            metadata={"from": "pending", "to": "successful"},
        )
        # The caller's next statement still runs, and its earlier work is intact.
        assert type(student).objects.filter(pk=student.pk).exists()
        assert not AuditLog.objects.filter(action="payment.transitioned").exists()


def test_a_refused_tenant_event_leaves_the_callers_transaction_usable():
    with transaction.atomic():
        staff = build_profile(role="admin")
        TenantAuditService.record_event(
            action="tenant.config.updated",
            entity_type="institution",
            entity_id=uuid.uuid4(),
            actor_id=_not_a_profile(),
            actor_role="admin",
            metadata={"field": "brand_name"},
        )
        assert type(staff).objects.filter(pk=staff.pk).exists()
        assert not AuditLog.objects.filter(action="tenant.config.updated").exists()


def test_an_accepted_event_inside_a_transaction_is_still_written():
    with transaction.atomic():
        actor = build_profile(role="admin")
        PaymentAuditService.record_payment_event(
            action="payment.initiated",
            payment_id=uuid.uuid4(),
            application_id=None,
            actor_id=actor.id,
            actor_role="admin",
            metadata={},
        )
        TenantAuditService.record_event(
            action="tenant.config.updated",
            entity_type="institution",
            entity_id=uuid.uuid4(),
            actor_id=actor.id,
            actor_role="admin",
        )
        assert AuditLog.objects.filter(action="payment.initiated", actor_id=actor.id).count() == 1
        assert AuditLog.objects.filter(action="tenant.config.updated", actor_id=actor.id).count() == 1

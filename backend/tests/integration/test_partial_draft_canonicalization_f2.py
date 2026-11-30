"""A partially assigned draft with payment activity repairs on Continue (fixall F2.1).

Finding W4-R1-3, a regression on ``main``: a draft holding some, not all, of its
four canonical ids was classed a ``reassignment`` by the reroute command, so once
the wizard sent the reroute on Continue (Spec B task 6.5) a draft with any
``payments`` row was refused with ``ASSIGNMENT_LOCKED_BY_PAYMENT`` and could not
leave the personal step, although its programme and intake had not moved.

Decided 2026-11-30 under the owner's full approval: "same programme and intake,
ids missing" is ``canonicalization`` for a partial draft as for a legacy one, which
the payment lock allows. These tests drive the real endpoint,
``POST /api/v1/applications/drafts/{id}/change-selection/``, on the SQL-built
schema for every partial shape (1 to 3 of the 4 ids held), with no payment, a
pending payment and a successful one, and check that the boundary still holds: a
draft whose held id, or whose display snapshot for a dimension without an id,
names another choice stays locked by its payment, unchanged.
"""
from __future__ import annotations

import itertools

import pytest
from rest_framework.test import APIClient

from apps.accounts.authentication import JWTUser
from apps.applications.models import Application
from apps.applications.services import submit_application
from apps.documents.models import ApplicationDocument, ApplicationGrade, Payment
from tests.tenant_fixtures import (
    build_document,
    build_grades,
    build_intake,
    build_payment,
    build_program_intake,
    build_tenant_world,
)

pytestmark = pytest.mark.django_db

ID_COLUMNS = ("institution_ref_id", "canonical_program_id", "program_offering_id", "intake_ref_id")
#: Every partial shape: the ids the draft holds, 1 to 3 of the 4 (14 shapes).
PARTIAL_SHAPES = [held for size in (1, 2, 3) for held in itertools.combinations(ID_COLUMNS, size)]
#: ``None`` is no payment row; the others are any payment activity (R10.5).
PAYMENTS = [None, "pending", "successful"]


def _shape_id(held) -> str:
    return "+".join(column.replace("_ref_id", "").replace("_id", "") for column in held)


def _client(profile) -> APIClient:
    client = APIClient()
    client.force_authenticate(
        user=JWTUser(
            {
                "user_id": str(profile.id),
                "email": profile.email,
                "role": profile.role,
                "first_name": profile.first_name,
                "last_name": profile.last_name,
                "token_type": "access",
            }
        )
    )
    return client


def _reroute(world, *, intake=None):
    return _client(world.student).post(
        f"/api/v1/applications/drafts/{world.application.id}/change-selection/",
        {"program_id": str(world.canonical_program.id), "intake_id": str((intake or world.intake).id)},
        format="json",
    )


def _row(application_id) -> dict:
    return {
        key: (str(value) if value is not None else None)
        for key, value in Application.objects.filter(id=application_id)
        .values(*ID_COLUMNS, "institution", "program", "intake", "assignment_version", "version")
        .get()
        .items()
    }


def _expected_ids(world) -> dict:
    return {
        "institution_ref_id": str(world.institution.id),
        "canonical_program_id": str(world.canonical_program.id),
        "program_offering_id": str(world.offering.id),
        "intake_ref_id": str(world.intake.id),
    }


def _evidence(application_id) -> dict:
    return {
        "payments": sorted(
            (str(pid), status)
            for pid, status in Payment.objects.filter(application_id=application_id).values_list("id", "status")
        ),
        "documents": sorted(
            str(i) for i in ApplicationDocument.objects.filter(application_id=application_id).values_list("id", flat=True)
        ),
        "grades": sorted(
            str(i) for i in ApplicationGrade.objects.filter(application_id=application_id).values_list("id", flat=True)
        ),
    }


def _partial_world(held, payment):
    world = build_tenant_world(application_status="draft")
    Application.objects.filter(id=world.application.id).update(
        **{column: None for column in ID_COLUMNS if column not in held}
    )
    if payment is not None:
        build_payment(application=world.application, status=payment)
    build_document(application=world.application, document_type="nrc")
    build_grades(application=world.application, count=5)
    world.application.refresh_from_db()
    return world


@pytest.mark.parametrize("payment", PAYMENTS, ids=lambda value: f"payment-{value or 'none'}")
@pytest.mark.parametrize("held", PARTIAL_SHAPES, ids=_shape_id)
def test_the_same_programme_and_intake_completes_the_draft(held, payment):
    world = _partial_world(held, payment)
    before = _evidence(world.application.id)

    response = _reroute(world)

    assert response.status_code == 200, response.content
    summary = response.json()["data"]["change_summary"]
    assert summary["classification"] == "canonicalization"
    assert summary["cleared_fields"] == []
    row = _row(world.application.id)
    assert {column: row[column] for column in ID_COLUMNS} == _expected_ids(world)
    # Payments (with their status), documents and grades stay attached.
    assert _evidence(world.application.id) == before


@pytest.mark.parametrize("payment", PAYMENTS, ids=lambda value: f"payment-{value or 'none'}")
def test_the_repaired_draft_submits_and_a_second_reroute_changes_nothing(payment):
    """The W4-R1-3 cohort: programme and intake ids, no offering, no school."""
    world = _partial_world(("canonical_program_id", "intake_ref_id"), payment)
    Application.objects.filter(id=world.application.id).update(payment_status="verified")
    assert _reroute(world).status_code == 200
    after_first = _row(world.application.id)

    again = _reroute(world)

    assert again.status_code == 200, again.content
    assert again.json()["data"]["change_summary"]["classification"] == "unchanged"
    assert _row(world.application.id) == after_first
    world.application.refresh_from_db()
    submitted, old_status = submit_application(application=world.application, changed_by=str(world.student.id))
    assert (old_status, submitted.status) == ("draft", "submitted")


class TestTheLockStillHoldsForAnotherChoice:
    """The payment lock (R10.5) is unchanged for a draft whose selection moves."""

    def _assert_locked(self, world, response, before_row, before_evidence):
        assert response.status_code == 409, response.content
        assert response.json()["code"] == "ASSIGNMENT_LOCKED_BY_PAYMENT"
        assert _row(world.application.id) == before_row
        assert _evidence(world.application.id) == before_evidence

    def test_a_held_intake_id_that_names_another_intake(self):
        world = _partial_world(("canonical_program_id", "intake_ref_id"), "pending")
        other_intake = build_intake()
        build_program_intake(offering=world.offering, intake=other_intake)
        before_row, before_evidence = _row(world.application.id), _evidence(world.application.id)

        response = _reroute(world, intake=other_intake)

        self._assert_locked(world, response, before_row, before_evidence)

    def test_a_school_display_that_names_another_school_without_a_school_id(self):
        world = _partial_world(("canonical_program_id", "intake_ref_id"), "successful")
        Application.objects.filter(id=world.application.id).update(institution="Another School")
        before_row, before_evidence = _row(world.application.id), _evidence(world.application.id)

        response = _reroute(world)

        self._assert_locked(world, response, before_row, before_evidence)

    def test_without_payment_the_same_move_is_a_reassignment(self):
        world = _partial_world(("canonical_program_id", "intake_ref_id"), None)
        other_intake = build_intake()
        build_program_intake(offering=world.offering, intake=other_intake)

        response = _reroute(world, intake=other_intake)

        assert response.status_code == 200, response.content
        assert response.json()["data"]["change_summary"]["classification"] == "reassignment"
        assert _row(world.application.id)["intake_ref_id"] == str(other_intake.id)

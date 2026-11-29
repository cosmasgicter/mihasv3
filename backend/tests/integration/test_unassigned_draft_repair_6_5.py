"""Repairing an unassigned draft through the reroute command (Spec B task 6.5).

Decided 2026-11-29 under the owner's full approval: submission refuses a draft
without its four canonical ids (``ASSIGNMENT_REQUIRED``), and the wizard repairs
such a draft by sending the one reroute command,
``POST /api/v1/applications/drafts/{id}/change-selection/``, on Continue. These
tests prove the server half:

* a legacy draft whose display labels match is classed ``canonicalization``,
  which is allowed even with payment activity, and keeps its payments,
  documents and grades attached;
* the repair is idempotent: the same command again changes nothing;
* a partially assigned draft (programme and intake ids, no offering) is
  completed;
* after the repair the draft submits.
"""
from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.accounts.authentication import JWTUser
from apps.applications.models import Application
from apps.applications.services import submit_application
from apps.documents.models import ApplicationDocument, ApplicationGrade, Payment
from tests.tenant_fixtures import build_document, build_grades, build_payment, build_tenant_world

pytestmark = pytest.mark.django_db

CANONICAL_ID_COLUMNS = ("institution_ref_id", "canonical_program_id", "program_offering_id", "intake_ref_id")


def _url(application_id) -> str:
    return f"/api/v1/applications/drafts/{application_id}/change-selection/"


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


def _ids(application_id) -> dict:
    return {
        column: (str(value) if value else None)
        for column, value in Application.objects.filter(id=application_id).values(*CANONICAL_ID_COLUMNS).get().items()
    }


def _evidence(application_id) -> dict:
    return {
        "payments": sorted(str(i) for i in Payment.objects.filter(application_id=application_id).values_list("id", flat=True)),
        "documents": sorted(
            str(i) for i in ApplicationDocument.objects.filter(application_id=application_id).values_list("id", flat=True)
        ),
        "grades": sorted(
            str(i) for i in ApplicationGrade.objects.filter(application_id=application_id).values_list("id", flat=True)
        ),
    }


def _expected_ids(world) -> dict:
    return {
        "institution_ref_id": str(world.institution.id),
        "canonical_program_id": str(world.canonical_program.id),
        "program_offering_id": str(world.offering.id),
        "intake_ref_id": str(world.intake.id),
    }


def _reroute(world):
    return _client(world.student).post(
        _url(world.application.id),
        {"program_id": str(world.canonical_program.id), "intake_id": str(world.intake.id)},
        format="json",
    )


class TestLegacyDraftWithPaymentActivity:
    def _world(self):
        world = build_tenant_world(application_status="draft", with_canonical_ids=False)
        build_payment(application=world.application, status="successful")
        build_document(application=world.application, document_type="nrc")
        build_grades(application=world.application, count=5)
        return world

    def test_the_reroute_repairs_it_and_keeps_its_evidence(self):
        world = self._world()
        before = _evidence(world.application.id)
        assert all(value is None for value in _ids(world.application.id).values())

        response = _reroute(world)

        assert response.status_code == 200, response.content
        summary = response.json()["data"]["change_summary"]
        assert summary["classification"] == "canonicalization"
        assert _ids(world.application.id) == _expected_ids(world)
        assert _evidence(world.application.id) == before
        assert len(before["payments"]) == 1 and len(before["documents"]) == 1 and len(before["grades"]) == 5

    def test_the_repair_is_idempotent(self):
        world = self._world()
        assert _reroute(world).status_code == 200
        after_first = Application.objects.filter(id=world.application.id).values(
            *CANONICAL_ID_COLUMNS, "assignment_version", "version", "configuration_version"
        ).get()

        again = _reroute(world)

        assert again.status_code == 200, again.content
        summary = again.json()["data"]["change_summary"]
        assert summary["changed"] is False
        assert summary["classification"] == "unchanged"
        assert (
            Application.objects.filter(id=world.application.id).values(
                *CANONICAL_ID_COLUMNS, "assignment_version", "version", "configuration_version"
            ).get()
            == after_first
        )

    def test_after_the_repair_the_draft_submits(self):
        world = self._world()
        assert _reroute(world).status_code == 200
        world.application.refresh_from_db()

        submitted, old_status = submit_application(
            application=world.application, changed_by=str(world.student.id)
        )

        assert old_status == "draft"
        assert submitted.status == "submitted"


class TestPartiallyAssignedDraft:
    def test_programme_and_intake_without_an_offering_is_completed_and_submits(self):
        world = build_tenant_world(application_status="draft")
        Application.objects.filter(id=world.application.id).update(
            program_offering_id=None, institution_ref_id=None, payment_status="verified"
        )
        build_document(application=world.application, document_type="nrc")
        build_grades(application=world.application, count=5)

        response = _reroute(world)

        assert response.status_code == 200, response.content
        assert _ids(world.application.id) == _expected_ids(world)
        world.application.refresh_from_db()
        submitted, _old = submit_application(application=world.application, changed_by=str(world.student.id))
        assert submitted.status == "submitted"

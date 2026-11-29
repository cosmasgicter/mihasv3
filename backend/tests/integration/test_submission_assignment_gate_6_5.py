"""The submission assignment gate on the real schema (Spec B task 6.5, option B).

Since task 6.2 the test database is built from the verified baseline, which has
``chk_applications_canonical_assignment``: a row may leave ``draft`` only with
all four canonical ids (institution, canonical programme, offering, intake), or
when it is explicitly quarantined. Before this gate, submitting a draft without
them reached the database, which refused the row, and the student got a 500.

Decided 2026-11-21 (option B, fail closed) and 2026-11-29, both under the
owner's full approval:

* no school offering assigned → ``ASSIGNMENT_REQUIRED`` (409), something the
  student fixes by choosing the programme and intake again; a log line and a
  counter, no GlitchTip event;
* an offering assigned but another id missing → ``ASSIGNMENT_UNAVAILABLE`` (409),
  platform data the student cannot fix; also a GlitchTip event without
  personal data;
* readiness reports the same blocker through the same evaluator, and reports
  nothing to GlitchTip;
* the row is left unchanged, ``admin_force`` included;
* a refused submission is not replayed from the idempotency cache once the
  draft is fixed.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from apps.accounts.authentication import JWTUser
from apps.applications import readiness_service
from apps.applications.models import Application, ApplicationStatusHistory
from apps.applications.services import ApplicationSubmissionError, submit_application
from apps.common.models import IdempotencyKey
from tests.tenant_fixtures import build_document, build_grades, build_tenant_world

pytestmark = pytest.mark.django_db

SUBMIT_URL = "/api/v1/applications/{id}/submit/"
READINESS_URL = "/api/v2/student/applications/{id}/readiness/"
CANONICAL_ID_COLUMNS = ("institution_ref_id", "canonical_program_id", "program_offering_id", "intake_ref_id")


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


def _submittable_world(**kwargs):
    """A draft whose payment, identity-document and grade gates all pass."""
    world = build_tenant_world(application_status="draft", **kwargs)
    Application.objects.filter(id=world.application.id).update(payment_status="verified")
    world.application.refresh_from_db()
    build_document(application=world.application, document_type="nrc")
    build_grades(application=world.application, count=5)
    return world


def _clear_ids(application, *columns):
    """Remove canonical ids from a draft (the constraint exempts drafts)."""
    Application.objects.filter(id=application.id).update(**{column: None for column in columns})
    application.refresh_from_db()


def _row(application_id) -> dict:
    row = Application.objects.filter(id=application_id).values(
        "status", "version", "updated_at", "submitted_at", "public_tracking_code", *CANONICAL_ID_COLUMNS
    ).get()
    row["history"] = ApplicationStatusHistory.objects.filter(application_id=application_id).count()
    return row


def _submit(world, **kwargs):
    return submit_application(application=world.application, changed_by=str(world.student.id), **kwargs)


class TestAssignmentRequired:
    def test_a_draft_without_its_canonical_ids_is_refused_and_left_unchanged(self):
        world = _submittable_world(with_canonical_ids=False)
        before = _row(world.application.id)

        with pytest.raises(ApplicationSubmissionError) as excinfo:
            _submit(world)

        assert excinfo.value.code == "ASSIGNMENT_REQUIRED"
        assert excinfo.value.status_code == 409
        assert excinfo.value.retryable is False
        assert _row(world.application.id) == before

    def test_the_submit_endpoint_answers_409_in_the_submission_envelope(self):
        world = _submittable_world(with_canonical_ids=False)

        response = _client(world.student).post(
            SUBMIT_URL.format(id=world.application.id), {"confirm_submission": True}, format="json"
        )

        assert response.status_code == 409, response.content
        body = response.json()
        assert body["success"] is False
        assert body["code"] == "ASSIGNMENT_REQUIRED"
        assert "school" in body["error"].lower()

    def test_admin_force_is_refused_too_because_the_database_would_refuse_it(self):
        world = _submittable_world(with_canonical_ids=False)
        before = _row(world.application.id)

        with pytest.raises(ApplicationSubmissionError) as excinfo:
            submit_application(
                application=world.application, changed_by=str(world.staff.id), admin_force=True
            )

        assert excinfo.value.code == "ASSIGNMENT_REQUIRED"
        assert _row(world.application.id) == before

    def test_a_missing_offering_is_required_even_when_the_other_ids_are_present(self):
        world = _submittable_world()
        _clear_ids(world.application, "program_offering_id")

        with pytest.raises(ApplicationSubmissionError) as excinfo:
            _submit(world)

        assert excinfo.value.code == "ASSIGNMENT_REQUIRED"

    def test_it_logs_and_counts_without_a_glitchtip_event(self):
        world = _submittable_world(with_canonical_ids=False)

        with patch("sentry_sdk.capture_message") as capture, patch(
            "apps.applications.services.emit_metric"
        ) as metric:
            with pytest.raises(ApplicationSubmissionError):
                _submit(world)

        capture.assert_not_called()
        metric.assert_called_once()
        name, = metric.call_args.args
        assert name == "submission_assignment_refused"
        assert metric.call_args.kwargs["code"] == "ASSIGNMENT_REQUIRED"
        assert metric.call_args.kwargs["application_id"] == str(world.application.id)
        reported = repr(metric.call_args)
        assert world.application.email not in reported
        assert world.application.full_name not in reported

    def test_a_quarantined_draft_is_not_refused_for_its_assignment(self):
        """The constraint lets a quarantined row through, so the gate does too."""
        world = _submittable_world(with_canonical_ids=False)
        Application.objects.filter(id=world.application.id).update(assignment_quarantined=True)
        world.application.refresh_from_db()

        submitted, old_status = _submit(world)

        assert old_status == "draft"
        assert submitted.status == "submitted"


class TestAssignmentUnavailable:
    def test_an_offering_without_its_other_ids_is_refused_and_reported(self):
        world = _submittable_world()
        _clear_ids(world.application, "intake_ref_id")
        before = _row(world.application.id)

        with patch("sentry_sdk.capture_message") as capture:
            with pytest.raises(ApplicationSubmissionError) as excinfo:
                _submit(world)

        assert excinfo.value.code == "ASSIGNMENT_UNAVAILABLE"
        assert excinfo.value.status_code == 409
        assert _row(world.application.id) == before
        capture.assert_called_once()
        event = repr(capture.call_args)
        assert "ASSIGNMENT_UNAVAILABLE" in event
        assert capture.call_args.kwargs["tags"]["missing_ids"] == "intake_id"
        # No personal data and no identifier in the event.
        for value in (
            world.application.email,
            world.application.full_name,
            world.application.phone,
            str(world.application.id),
            str(world.student.id),
            world.institution.name,
        ):
            assert value not in event

    def test_a_glitchtip_failure_does_not_change_the_answer(self):
        world = _submittable_world()
        _clear_ids(world.application, "institution_ref_id")

        with patch("sentry_sdk.capture_message", side_effect=RuntimeError("glitchtip down")):
            with pytest.raises(ApplicationSubmissionError) as excinfo:
                _submit(world)

        assert excinfo.value.code == "ASSIGNMENT_UNAVAILABLE"


class TestReadiness:
    def test_readiness_reports_the_same_blocker_and_cannot_submit(self):
        world = _submittable_world(with_canonical_ids=False)

        readiness = readiness_service.evaluate_readiness(world.application)

        assert readiness.can_submit is False
        codes = [blocker.code for blocker in readiness.blockers]
        assert codes[0] == "ASSIGNMENT_REQUIRED"
        blocker = readiness.blockers[0]
        assert blocker.category == "assignment"
        assert set(blocker.details["missing"]) == {
            "institution_id",
            "canonical_program_id",
            "program_offering_id",
            "intake_id",
        }
        first_action = readiness.allowed_next_actions[0]
        assert first_action["action"] == "change-selection"
        assert first_action["step"] == "program"
        assert first_action["blocker_code"] == "ASSIGNMENT_REQUIRED"

    def test_the_readiness_endpoint_agrees_and_reports_nothing(self):
        world = _submittable_world()
        _clear_ids(world.application, "canonical_program_id")

        with patch("sentry_sdk.capture_message") as capture, patch(
            "apps.applications.services.emit_metric"
        ) as metric:
            response = _client(world.student).get(READINESS_URL.format(id=world.application.id))

        assert response.status_code == 200, response.content
        data = response.json()["data"]
        assert data["can_submit"] is False
        assert [blocker["code"] for blocker in data["blockers"]][0] == "ASSIGNMENT_UNAVAILABLE"
        actions = [action["action"] for action in data["allowed_next_actions"]]
        assert "contact-admissions" in actions
        capture.assert_not_called()
        metric.assert_not_called()

    def test_a_fully_assigned_draft_has_no_assignment_blocker(self):
        world = _submittable_world()

        readiness = readiness_service.evaluate_readiness(world.application)

        assert readiness.can_submit is True
        assert not [blocker for blocker in readiness.blockers if blocker.category == "assignment"]


class TestIdempotentRetryAfterTheFix:
    def test_a_refused_submit_is_not_replayed_once_the_draft_is_fixed(self):
        world = _submittable_world()
        ids = {column: getattr(world.application, column) for column in CANONICAL_ID_COLUMNS}
        _clear_ids(world.application, *CANONICAL_ID_COLUMNS)
        client = _client(world.student)
        key = f"submit-{world.application.id}"

        refused = client.post(
            SUBMIT_URL.format(id=world.application.id),
            {"confirm_submission": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )
        assert refused.status_code == 409, refused.content
        assert refused.json()["code"] == "ASSIGNMENT_REQUIRED"
        record = IdempotencyKey.objects.get(idempotency_key=key)
        assert record.status == IdempotencyKey.FAILED
        assert record.response_body is None

        # The student fixes the draft (the wizard's reroute restores the ids)
        # and the client retries the identical command with the same key.
        Application.objects.filter(id=world.application.id).update(**ids)
        retried = client.post(
            SUBMIT_URL.format(id=world.application.id),
            {"confirm_submission": True},
            format="json",
            HTTP_IDEMPOTENCY_KEY=key,
        )

        assert retried.status_code == 200, retried.content
        assert retried.json()["data"]["status"] == "submitted"
        record.refresh_from_db()
        assert record.status == IdempotencyKey.COMPLETED
        assert (
            ApplicationStatusHistory.objects.filter(
                application_id=world.application.id, new_status="submitted"
            ).count()
            == 1
        )

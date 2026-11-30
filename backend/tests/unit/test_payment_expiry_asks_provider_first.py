"""The expiry sweep asks the provider before it expires a payment (fixall F1.3).

Decided 2026-11-30 under the owner's full approval: nothing may expire a payment
that may have succeeded. ``PaymentService.expire_stale``, which
``poll_pending_payments_task`` runs every ten minutes, checks every stale
``pending`` payment with the provider through ``verify``, the single verification
path, before it expires anything:

* provider says successful -> ``successful`` (the integrity gate still decides);
* provider says failed -> ``failed``;
* provider unreachable, or the collection still pending -> stays ``pending``;
* provider has no collection under the reference (HTTP 404) -> ``expired``;
* no provider reference at all (nothing was ever sent) -> ``expired`` without a call.

The sweep's provider calls are bounded per run and come out of the poll's own
batch of ten (R6.1); a payment the provider has not decided is asked about again
an hour later, so the next undecided payments get their turn.
"""
from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone

from apps.documents.payment_helpers import _call_lenco_collection_status
from tests.tenant_fixtures import create_legacy_application

pytestmark = pytest.mark.django_db

_VER = "apps.documents.payment_service_mixins._verification"
LENCO = {"LENCO_API_SECRET_KEY": "sk_synthetic", "LENCO_API_BASE_URL": "https://api.lenco.example/access/v2/"}
TRANSPORT_ERROR = "Unable to reach payment provider. Please try again later."


@pytest.fixture(autouse=True)
def _only_these_payments():
    from apps.documents.models import Payment

    Payment.objects.all().delete()
    # The sweep's rotation cursor lives in the cache; start each test from the oldest.
    for key in ("celery_lock:poll_pending_payments_task", "payment:expiry_cursor"):
        cache.delete(key)
    yield
    for key in ("celery_lock:poll_pending_payments_task", "payment:expiry_cursor"):
        cache.delete(key)


def _payment(*, age_hours: float, reference: str | None = "auto"):
    from apps.accounts.models import Profile
    from apps.documents.models import Payment

    now = timezone.now()
    token = uuid.uuid4().hex[:8]
    profile = Profile.objects.create(
        id=uuid.uuid4(), email=f"expiry-{token}@example.com", first_name="Expiry",
        last_name="Probe", role="student", is_active=True, created_at=now, updated_at=now,
    )
    application = create_legacy_application(
        id=uuid.uuid4(), application_number=f"APP-{now:%Y%m%d}-{token.upper()}", user=profile,
        full_name="Expiry Probe", date_of_birth=now.date().replace(year=2000), sex="Male",
        phone="+260977000000", email=profile.email, residence_town="Lusaka", nationality="Zambian",
        country="Zambia", program="Expiry Program", intake="January 2025", institution="MIHAS",
        status="submitted", payment_status="pending_review", version=1, created_at=now, updated_at=now,
    )
    created = now - timedelta(hours=age_hours)
    payment = Payment.objects.create(
        id=uuid.uuid4(), application=application, user=profile, amount=Decimal("153.00"),
        currency="ZMW", status="pending",
        transaction_reference=(f"BNL-{application.application_number}-{token}" if reference == "auto" else reference or ""),
        metadata={"snapshot": {
            "expected_amount": "153.00", "currency": "ZMW", "residency_category": "local",
            "program_code": "EXP", "intake_id": None, "waiver_applied": False,
            "original_amount": "153.00", "fee_source": "program_fee",
        }},
        created_at=created, updated_at=created,
    )
    Payment.objects.filter(pk=payment.pk).update(created_at=created, updated_at=created)
    payment.refresh_from_db()
    return payment


def _provider(status: str, payment, amount: str = "153.00") -> dict:
    return {
        "status": status, "reference": payment.transaction_reference, "amount": amount,
        "currency": "ZMW", "lencoReference": f"LNC-{uuid.uuid4().hex[:10]}", "type": "mobile-money",
    }


def _audits(payment, action):
    from apps.common.models import AuditLog

    return list(AuditLog.objects.filter(entity_type="payment", entity_id=payment.id, action=action))


def _sweep():
    from apps.documents.payment_service import PaymentService

    service = PaymentService()
    return service.expire_stale(older_than_hours=24, batch_cap=50), service


@override_settings(**LENCO)
def test_successful_at_the_provider_is_settled_not_expired():
    payment = _payment(age_hours=30)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=(_provider("successful", payment), None)):
        expired, service = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status, service.expiry_provider_checks) == (0, "successful", 1)
    assert _audits(payment, "payment.expired_by_reconciliation") == []


@override_settings(**LENCO)
def test_failed_at_the_provider_is_failed_not_expired():
    payment = _payment(age_hours=30)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=(_provider("failed", payment), None)):
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status) == (0, "failed")


@override_settings(**LENCO)
@pytest.mark.parametrize(
    "answer",
    [(None, TRANSPORT_ERROR), "pending", "pay-offline", "3ds-auth-required"],
    ids=["unreachable", "pending", "pay-offline", "3ds-auth-required"],
)
def test_an_unreachable_or_undecided_provider_leaves_it_pending(answer):
    payment = _payment(age_hours=30)
    returned = answer if isinstance(answer, tuple) else (_provider(answer, payment), None)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=returned) as provider:
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status, provider.call_count) == (0, "pending", 1)
    assert _audits(payment, "payment.expired_by_reconciliation") == []


def test_without_provider_credentials_it_stays_pending():
    """No secret key means the provider cannot be asked, which is not a 'no'."""
    payment = _payment(age_hours=30)
    with override_settings(LENCO_API_SECRET_KEY="", LENCO_API_BASE_URL=""):
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status) == (0, "pending")


@override_settings(**LENCO)
def test_a_success_the_integrity_gate_refuses_stays_pending_with_a_risk_flag():
    payment = _payment(age_hours=30)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=(_provider("successful", payment, amount="100.00"), None)):
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status) == (0, "pending")
    assert [flag["type"] for flag in payment.metadata.get("risk_flags", [])] == ["amount_mismatch"]


@override_settings(**LENCO)
def test_no_collection_at_the_provider_is_expired_and_recorded():
    from apps.documents.payment_helpers import LENCO_COLLECTION_NOT_FOUND

    payment = _payment(age_hours=30)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=(None, LENCO_COLLECTION_NOT_FOUND)):
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status) == (1, "expired")
    [reconciliation] = _audits(payment, "payment.expired_by_reconciliation")
    assert reconciliation.changes["provider_answer"] == "provider_has_no_collection"
    [transition] = _audits(payment, "payment.transitioned")
    assert (transition.changes["source"], transition.changes["target_status"], transition.changes["reason"]) == (
        "reconciliation", "expired", "provider_has_no_collection",
    )


@override_settings(**LENCO)
def test_a_payment_with_no_provider_reference_is_expired_without_a_call():
    payment = _payment(age_hours=30, reference=None)
    with patch(f"{_VER}._call_lenco_collection_status") as provider:
        expired, service = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status, provider.call_count, service.expiry_provider_checks) == (1, "expired", 0, 0)
    [reconciliation] = _audits(payment, "payment.expired_by_reconciliation")
    assert reconciliation.changes["provider_answer"] == "no_provider_reference"


@override_settings(**LENCO)
def test_a_recent_pending_payment_is_not_checked():
    payment = _payment(age_hours=2)
    with patch(f"{_VER}._call_lenco_collection_status") as provider:
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status, provider.call_count) == (0, "pending", 0)


@override_settings(**LENCO)
def test_provider_checks_are_bounded_per_run_and_rotate():
    from apps.documents.payment_service_mixins._admin import EXPIRY_PROVIDER_CHECKS_PER_RUN

    payments = [_payment(age_hours=30 + index) for index in range(EXPIRY_PROVIDER_CHECKS_PER_RUN + 3)]
    asked: list[str] = []

    def unreachable(reference, *args, **kwargs):
        asked.append(reference)
        return None, TRANSPORT_ERROR

    with patch(f"{_VER}._call_lenco_collection_status", side_effect=unreachable):
        _, first = _sweep()
        first_run = list(asked)
        _, second = _sweep()
        _, third = _sweep()
    assert first.expiry_provider_checks == EXPIRY_PROVIDER_CHECKS_PER_RUN
    oldest_first = [p.transaction_reference for p in sorted(payments, key=lambda p: p.created_at)]
    assert first_run == oldest_first[:EXPIRY_PROVIDER_CHECKS_PER_RUN]
    # The next run asks about the payments the first run could not reach, not the same ones.
    assert second.expiry_provider_checks == 3
    assert asked[EXPIRY_PROVIDER_CHECKS_PER_RUN:] == oldest_first[EXPIRY_PROVIDER_CHECKS_PER_RUN:]
    assert third.expiry_provider_checks == 0
    assert {p.status for p in payments} == {"pending"}


@override_settings(**LENCO)
def test_undecided_payments_cannot_starve_the_ones_after_them():
    """Every stale payment is asked once per ceil(N / 5) runs, however many stay undecided.

    F1-R1-11: each run asks at most 5 and an undecided payment is asked again after an
    hour, so a fixed oldest-first slice of 50 re-asked the oldest 30 for ever once
    they stayed undecided, and the rows after them were never asked. The sweep now
    rotates through the stale payments, so 40 undecided ones are all asked in 8 runs
    ten minutes apart, and each is asked again only after the others.
    """
    from freezegun import freeze_time

    from apps.documents.payment_service_mixins._admin import EXPIRY_PROVIDER_CHECKS_PER_RUN

    payments = [_payment(age_hours=30 + index) for index in range(40)]
    asked: list[str] = []

    def undecided(reference, *args, **kwargs):
        asked.append(reference)
        return {"status": "pending", "reference": reference, "amount": "153.00", "currency": "ZMW"}, None

    runs = -(-len(payments) // EXPIRY_PROVIDER_CHECKS_PER_RUN)
    with patch(f"{_VER}._call_lenco_collection_status", side_effect=undecided), freeze_time(
        timezone.now(), tick=False,
    ) as clock:
        for _ in range(runs):
            _sweep()
            clock.tick(timedelta(minutes=10))
        first_cycle = list(asked)
        for _ in range(runs):
            _sweep()
            clock.tick(timedelta(minutes=10))

    references = {p.transaction_reference for p in payments}
    assert len(first_cycle) == runs * EXPIRY_PROVIDER_CHECKS_PER_RUN
    assert set(first_cycle) == references, (
        f"{len(references - set(first_cycle))} stale payments were never asked in {runs} runs"
    )
    assert sorted(asked.count(ref) for ref in references) == [2] * len(references), (
        "each payment is asked again only after every other one has had its turn"
    )
    assert {p.status for p in payments} == {"pending"}


@override_settings(**LENCO)
def test_the_poll_takes_the_sweeps_calls_out_of_its_batch():
    from apps.documents import tasks as documents_tasks

    for index in range(6):
        _payment(age_hours=30 + index)
    for index in range(10):
        _payment(age_hours=1 + index / 10)
    with patch(f"{_VER}._call_lenco_collection_status", return_value=(None, TRANSPORT_ERROR)) as provider:
        documents_tasks.poll_pending_payments_task()
    assert provider.call_count == 10, "one run makes at most 10 provider calls (R6.1)"


#: Lenco's documented answer for a reference it holds no collection under: the 404
#: example of GET /collections/status/{reference} in its v2.0 OpenAPI definition
#: (https://lenco-api.readme.io/v2.0/reference/get-collection-by-reference), sent with
#: the JSON content type every Lenco response has (its Getting Started page).
LENCO_NOT_FOUND_BODY = {"status": False, "message": "Payment details was not found", "data": None}
JSON = "application/json; charset=utf-8"


def _response(status_code: int, body=None, content_type: str | None = None):
    response = MagicMock()
    response.status_code = status_code
    response.headers = {"Content-Type": content_type} if content_type else {}
    if isinstance(body, Exception):
        response.json.side_effect = body
    elif body is not None:
        response.json.return_value = body
    if status_code >= 400:
        import requests

        response.raise_for_status.side_effect = requests.HTTPError(f"{status_code}")
    else:
        response.raise_for_status.return_value = None
        if body is None:
            response.json.return_value = {"data": {"status": "pending"}}
    return response


def test_lencos_own_404_is_reported_as_no_collection_without_a_retry():
    from apps.documents.payment_helpers import LENCO_COLLECTION_NOT_FOUND

    with patch("requests.get", return_value=_response(404, LENCO_NOT_FOUND_BODY, JSON)) as get:
        data, error = _call_lenco_collection_status("BNL-REF", "sk", "https://api.lenco.example", 10, max_retries=2)
    assert (data, error, get.call_count) == (None, LENCO_COLLECTION_NOT_FOUND, 1)


def test_lencos_404_with_its_resource_not_found_error_code_is_no_collection():
    """An error answer may add ``errorCode``; "11" is Lenco's "Resource not found"."""
    from apps.documents.payment_helpers import LENCO_COLLECTION_NOT_FOUND

    body = {**LENCO_NOT_FOUND_BODY, "errorCode": "11"}
    with patch("requests.get", return_value=_response(404, body, JSON)):
        assert _call_lenco_collection_status("BNL-REF", "sk", "https://api.lenco.example", 10) == (
            None, LENCO_COLLECTION_NOT_FOUND,
        )


NOT_LENCOS_404 = {
    # A proxy or web server in between: an HTML error page.
    "html error page": (ValueError("not JSON"), "text/html"),
    # A route that does not exist on the server the base URL names (the harness adapter's shape).
    "json without lenco's envelope": ({"error": "not_found", "path": "/collections/status/BNL-REF"}, JSON),
    "envelope saying status true": ({**LENCO_NOT_FOUND_BODY, "status": True}, JSON),
    "envelope carrying data": ({**LENCO_NOT_FOUND_BODY, "data": {"status": "successful"}}, JSON),
    "envelope without a message": ({"status": False, "data": None}, JSON),
    "a different error code": ({**LENCO_NOT_FOUND_BODY, "errorCode": "13"}, JSON),
    "lenco's body under another content type": (LENCO_NOT_FOUND_BODY, "text/plain"),
    "no content type at all": (LENCO_NOT_FOUND_BODY, None),
    "a json list": ([LENCO_NOT_FOUND_BODY], JSON),
}


@pytest.mark.parametrize("case", sorted(NOT_LENCOS_404))
def test_a_404_that_is_not_lencos_own_answer_is_a_transport_failure_and_is_retried(case):
    """Only Lenco's documented 404 body means "no collection"; any other 404 is not an answer.

    Before fixall F1 round 2 every HTTP 404 counted as "no collection", so a wrong
    ``LENCO_API_BASE_URL``, a provider route change or a proxy's error page would
    have let the expiry sweep expire payments that may have succeeded (F1-R1-6).
    """
    body, content_type = NOT_LENCOS_404[case]
    with patch("requests.get", return_value=_response(404, body, content_type)) as get:
        data, error = _call_lenco_collection_status("BNL-REF", "sk", "https://api.lenco.example", 10, max_retries=2)
    assert (data, error, get.call_count) == (None, TRANSPORT_ERROR, 3)


@override_settings(**LENCO)
def test_the_sweep_leaves_a_payment_pending_on_a_404_that_is_not_lencos():
    payment = _payment(age_hours=30)
    proxy_404 = _response(404, ValueError("not JSON"), "text/html")
    with patch("requests.get", return_value=proxy_404):
        expired, service = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status, service.expiry_provider_checks) == (0, "pending", 1)
    assert _audits(payment, "payment.expired_by_reconciliation") == []


@override_settings(**LENCO)
def test_the_sweep_expires_a_payment_on_lencos_own_404():
    payment = _payment(age_hours=30)
    with patch("requests.get", return_value=_response(404, LENCO_NOT_FOUND_BODY, JSON)):
        expired, _ = _sweep()
    payment.refresh_from_db()
    assert (expired, payment.status) == (1, "expired")


def test_a_server_error_is_still_a_transport_failure_and_is_retried():
    with patch("requests.get", return_value=_response(503)) as get:
        data, error = _call_lenco_collection_status("BNL-REF", "sk", "https://api.lenco.example", 10, max_retries=2)
    assert (data, error, get.call_count) == (None, TRANSPORT_ERROR, 3)

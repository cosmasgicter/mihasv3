"""Two first quotes for one application at once (found while verifying fixall F2.4).

The harness logged ``POST /api/v1/payments/quote/`` answering 503 while a browser
spec opened the wizard's payment step: ``IntegrityError`` on
``uq_payment_fee_quotes_one_active``. ``FeeQuoteService.create_quote`` locks the
live quote with ``SELECT ... FOR UPDATE`` before it mints, but a first quote has no
row to lock, so two concurrent requests (a double mount of the payment step, two
tabs, a quick retry) both mint and the slower insert fails.

The fix keeps the lock and treats that one constraint as "the other request minted
it first": the slower request returns the quote the faster one committed, so both
callers see the same price and nothing answers 5xx. Pinned here against real
PostgreSQL with one connection per request; the two threads line up on a barrier
just before the lookup, so the race is the one the harness hit.
"""
from __future__ import annotations

import threading
import uuid
from decimal import Decimal

import pytest
from django.db import connection, connections
from django.utils import timezone

from apps.documents import fee_quote_service as fee_quote_module
from apps.documents.fee_quote_service import QUOTE_ACTIVE, FeeQuoteService
from apps.documents.models import FeeQuote, ProgramFee
from tests.tenant_fixtures import build_tenant_world

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(connection.vendor != "postgresql", reason="row locks and unique indexes are PostgreSQL behaviour"),
]

BARRIER_TIMEOUT_SECONDS = 30


def _world_with_fee(amount: str = "153.00"):
    world = build_tenant_world(application_status="draft")
    now = timezone.now()
    ProgramFee.objects.create(
        id=uuid.uuid4(),
        program=world.offering,
        fee_type="application",
        residency_category="local",
        amount=Decimal(amount),
        currency="ZMW",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    return world


def _mint_concurrently(application, actor_id, count: int, monkeypatch) -> list:
    """Run ``create_quote`` from ``count`` threads that meet just before the lookup."""
    barrier = threading.Barrier(count, timeout=BARRIER_TIMEOUT_SECONDS)
    real_filter = FeeQuote.objects.select_for_update

    def lined_up_select_for_update(*args, **kwargs):
        # Every request reaches the locked lookup together, so none sees another's row.
        barrier.wait()
        return real_filter(*args, **kwargs)

    monkeypatch.setattr(fee_quote_module.FeeQuote.objects, "select_for_update", lined_up_select_for_update)
    results: list = [None] * count

    def mint(index: int) -> None:
        try:
            results[index] = FeeQuoteService().create_quote(application, actor_id=actor_id)
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions
            results[index] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=mint, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def test_two_first_quotes_at_once_return_one_quote(monkeypatch):
    world = _world_with_fee()

    results = _mint_concurrently(world.application, world.student.id, 2, monkeypatch)

    errors = [r for r in results if isinstance(r, BaseException)]
    assert errors == [], f"a concurrent first quote failed: {errors!r}"
    assert {str(r.id) for r in results} and len({str(r.id) for r in results}) == 1, (
        "both requests are answered with the one live quote"
    )
    live = FeeQuote.objects.filter(application_id=world.application.id, fee_type="application", status=QUOTE_ACTIVE)
    assert live.count() == 1
    assert str(live.get().total_amount) == str(results[0].total_amount)


def test_four_first_quotes_at_once_return_one_quote(monkeypatch):
    world = _world_with_fee()

    results = _mint_concurrently(world.application, world.student.id, 4, monkeypatch)

    assert [r for r in results if isinstance(r, BaseException)] == []
    assert len({str(r.id) for r in results}) == 1
    assert FeeQuote.objects.filter(application_id=world.application.id, status=QUOTE_ACTIVE).count() == 1


def test_a_lone_first_quote_is_unchanged():
    world = _world_with_fee()

    quote = FeeQuoteService().create_quote(world.application, actor_id=world.student.id)
    again = FeeQuoteService().create_quote(world.application, actor_id=world.student.id)

    assert again.id == quote.id, "a live, valid quote is reused, as before"
    assert FeeQuote.objects.filter(application_id=world.application.id, status=QUOTE_ACTIVE).count() == 1

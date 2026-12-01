"""Student numbers under concurrent enrolments (fixall-2026-11-30, item F2.12).

``next_student_number`` had the first-use race that W1 fixed for application
numbers (finish-2026-11-21, problem 4; ``test_application_number_concurrency.py``):

1. The helper creates the per-(code, year) sequence with ``CREATE SEQUENCE IF NOT
   EXISTS``, which fails in every concurrent first caller but one. The application
   read that as "helper unavailable" and fell back to counting rows. Fixed by
   ``backend/scripts/2026_11_30_01_student_number_race_safe.sql``.
2. The count-based fallback gives concurrent enrolments the same number, and the
   second write failed on the student-number unique constraint, inside the
   enrolment's own transaction. ``assign_student_number_if_needed`` now writes in a
   savepoint and, on that constraint only, retries with a fresh number, a bounded
   number of times.

Real Postgres 17, one connection per concurrent enrolment, lined up on a barrier
at the exact point each race needs: just before the helper call (cause 1), or just
after every enrolment has drawn its number and before any has written it (cause 2).
"""
from __future__ import annotations

import logging
import threading

import pytest
from django.db import IntegrityError, connection, connections
from django.utils import timezone

from apps.applications import _view_helpers
from apps.applications.models import Application
from tests.tenant_fixtures import build_application, build_profile, build_tenant_world

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql",
        reason="the allocation helper and the races are PostgreSQL behaviour",
    ),
]

HELPER_UNAVAILABLE = "next_student_number SQL helper unavailable"
NUMBER_TAKEN = "student number already taken"
BARRIER_TIMEOUT_SECONDS = 60


class _Records(logging.Handler):
    """Collects the allocation path's log messages from every thread."""

    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())

    def count(self, fragment: str) -> int:
        return sum(fragment in message for message in self.messages)


@pytest.fixture
def allocation_log():
    logger = logging.getLogger(_view_helpers.__name__)
    handler = _Records()
    logger.addHandler(handler)
    try:
        yield handler
    finally:
        logger.removeHandler(handler)


def _enrolled_applications(world, count: int) -> list[Application]:
    return [
        build_application(
            student=build_profile(role="student"),
            institution=world.institution,
            canonical_program=world.canonical_program,
            offering=world.offering,
            intake=world.intake,
            status="enrolled",
        )
        for _ in range(count)
    ]


def _assign_concurrently(applications: list[Application]) -> list:
    """Assign each application its number from its own thread and connection."""
    results: list = [None] * len(applications)

    def assign(index: int) -> None:
        try:
            results[index] = _view_helpers.assign_student_number_if_needed(applications[index])
        except BaseException as exc:  # noqa: BLE001 - surfaced by the assertions
            results[index] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=assign, args=(i,)) for i in range(len(applications))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    return results


def _stored_numbers(applications: list[Application]) -> list[str | None]:
    return list(
        Application.objects.filter(id__in=[a.id for a in applications]).values_list(
            "student_number", flat=True
        )
    )


def _prefix(world) -> str:
    return f"{world.institution.code.upper()}/{timezone.now().year % 100:02d}/"


def test_concurrent_first_use_of_a_new_code_takes_numbers_from_the_sequence(
    monkeypatch, allocation_log
):
    """Cause 1: eight enrolments reach the helper at once for a code it has never seen.

    Before the race-safe helper, the callers that lost the ``CREATE SEQUENCE IF NOT
    EXISTS`` race fell back to counting rows, and collided on the write. Each thread
    opens its connection and resolves the code before the barrier, so the eight
    helper calls start together; three rounds, each on a code never seen, because
    the race needs the calls to overlap inside one creator's transaction.
    """
    workers = 8
    rounds = 3
    real_generate = _view_helpers._generate_student_number
    for _round in range(rounds):
        world = build_tenant_world(with_application=False)
        applications = _enrolled_applications(world, workers)
        barrier = threading.Barrier(workers, timeout=BARRIER_TIMEOUT_SECONDS)
        first_draw = threading.local()

        def generate_together(institution_name="", barrier=barrier, first_draw=first_draw):
            # Only each enrolment's first draw waits: a retry must not wait for the others.
            if not getattr(first_draw, "done", False):
                first_draw.done = True
                _view_helpers._resolve_institution_code(institution_name)
                barrier.wait()
            return real_generate(institution_name)

        monkeypatch.setattr(_view_helpers, "_generate_student_number", generate_together)

        results = _assign_concurrently(applications)

        failures = [r for r in results if not isinstance(r, str)]
        assert failures == [], f"concurrent enrolments did not all get a number: {failures!r}"
        prefix = _prefix(world)
        assert set(results) == {f"{prefix}{n:05d}" for n in range(1, workers + 1)}, sorted(results)
        assert sorted(_stored_numbers(applications)) == sorted(results)
    assert allocation_log.count(HELPER_UNAVAILABLE) == 0, allocation_log.messages
    assert allocation_log.count(NUMBER_TAKEN) == 0, allocation_log.messages


def test_concurrent_enrolments_on_the_count_fallback_all_get_a_number(
    monkeypatch, allocation_log
):
    """Cause 2: with no helper, concurrent enrolments are handed the same number.

    The barrier holds every enrolment after it has drawn its first count-based number
    and before any of them writes it, so all of them hold ``.../00001``. Exactly
    ``STUDENT_NUMBER_ASSIGN_ATTEMPTS`` enrolments compete: each collision means
    another enrolment kept that number, so none needs more attempts.
    """
    world = build_tenant_world(with_application=False)
    # The retry's bound, checked against the constant at the end so a run without
    # the retry fails on the collision itself.
    workers = 5
    applications = _enrolled_applications(world, workers)
    barrier = threading.Barrier(workers, timeout=BARRIER_TIMEOUT_SECONDS)
    real_generate = _view_helpers._generate_student_number
    first_draw = threading.local()

    def generate_then_wait(institution_name=""):
        number = real_generate(institution_name)
        if not getattr(first_draw, "done", False):
            first_draw.done = True
            barrier.wait()
        return number

    monkeypatch.setattr(_view_helpers, "_generate_student_number", generate_then_wait)

    with connection.cursor() as cursor:
        cursor.execute(
            "ALTER FUNCTION next_student_number(text, integer) "
            "RENAME TO next_student_number_hidden_by_test"
        )
    try:
        results = _assign_concurrently(applications)
    finally:
        with connection.cursor() as cursor:
            cursor.execute(
                "ALTER FUNCTION next_student_number_hidden_by_test(text, integer) "
                "RENAME TO next_student_number"
            )

    failures = [r for r in results if not isinstance(r, str)]
    assert failures == [], f"concurrent enrolments did not all get a number: {failures!r}"
    prefix = _prefix(world)
    assert len(set(results)) == workers, sorted(results)
    assert all(
        n.startswith(prefix) and len(n) == len(prefix) + 5 and n[len(prefix):].isdigit()
        for n in results
    ), sorted(results)
    assert sorted(_stored_numbers(applications)) == sorted(results)
    # The path under test really ran: every enrolment fell back, and the first
    # round of writes collided for all but one of them.
    assert allocation_log.count(HELPER_UNAVAILABLE) >= workers, allocation_log.messages
    assert allocation_log.count(NUMBER_TAKEN) >= workers - 1, allocation_log.messages
    assert _view_helpers.STUDENT_NUMBER_ASSIGN_ATTEMPTS == workers


def test_a_failed_write_leaves_the_enclosing_transaction_usable(monkeypatch):
    """The write is in a savepoint: a duplicate does not abort the enrolment's transaction."""
    from django.db import transaction

    world = build_tenant_world(with_application=False)
    taken, fresh = _enrolled_applications(world, 2)
    Application.objects.filter(id=taken.id).update(student_number=f"{_prefix(world)}00001")
    draws = iter([f"{_prefix(world)}00001", f"{_prefix(world)}00002"])
    monkeypatch.setattr(_view_helpers, "_generate_student_number", lambda _name="": next(draws))

    with transaction.atomic():
        number = _view_helpers.assign_student_number_if_needed(fresh)
        # Still usable inside the same transaction after the duplicate.
        assert Application.objects.filter(id=fresh.id).exists()

    assert number == f"{_prefix(world)}00002"
    assert Application.objects.values_list("student_number", flat=True).get(id=fresh.id) == number


def test_the_retry_recognises_only_a_student_number_constraint():
    """The retry keys on the real PostgreSQL constraint names, and nothing else."""
    world = build_tenant_world(with_application=False)
    first, second = _enrolled_applications(world, 2)
    Application.objects.filter(id=first.id).update(student_number="BNL/26/00001")

    with pytest.raises(IntegrityError) as duplicate_number:
        Application.objects.filter(id=second.id).update(student_number="BNL/26/00001")
    assert _view_helpers._is_student_number_conflict(duplicate_number.value)

    with pytest.raises(IntegrityError) as duplicate_application_number:
        Application.objects.filter(id=second.id).update(
            application_number=first.application_number
        )
    assert not _view_helpers._is_student_number_conflict(duplicate_application_number.value)

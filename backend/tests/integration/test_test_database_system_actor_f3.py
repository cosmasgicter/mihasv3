"""The backend test database holds the system actor, as every real database does.

fixall F3.1, finding W4-R1-4 (decided 2026-11-30 under the owner's full approval).
``backend/scripts/system_actor_seed.sql`` inserts the inactive profile whose id is
``SYSTEM_ACTOR_ID``, and every automated status change writes that id into a column
with a foreign key to ``profiles``. The verified baseline is schema-only and its
``migration_history`` already names the seed, so ``apply_sql_migrations`` never runs
it on a database built from the baseline. ``harness_bootstrap`` seeds it (Spec B task
6.6); the test session did not, so an automated transition in a test either failed on
the foreign key or, where product code swallows the error, left a state no real
environment has.

Two places restore it: ``build_test_database`` when it builds the session database,
and the clean-up after every transactional test, which empties every
``managed = False`` table, ``profiles`` included.
"""

from __future__ import annotations

import pytest
from django.db import connection

from apps.applications.services import SYSTEM_ACTOR_ID

#: What ``backend/scripts/system_actor_seed.sql`` writes.
SEEDED = ("system@mihas.internal", "super_admin", False, "System", "Actor")


def _system_actor() -> tuple | None:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT email, role, is_active, first_name, last_name FROM profiles WHERE id = %s",
            [SYSTEM_ACTOR_ID],
        )
        return cursor.fetchone()


@pytest.mark.django_db
def test_the_session_database_holds_the_system_actor():
    assert _system_actor() == SEEDED


@pytest.mark.django_db(transaction=True)
def test_the_clean_up_after_a_transactional_test_puts_the_system_actor_back():
    from tests.sql_test_database import reset_unmanaged_tables

    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM profiles")
        assert cursor.fetchone()[0] >= 1
    reset_unmanaged_tables(connection)
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM profiles")
        # Emptied, then the seed: the system actor is the only profile left.
        assert cursor.fetchone()[0] == 1
    assert _system_actor() == SEEDED


@pytest.mark.django_db(transaction=True)
def test_an_automated_transition_records_the_system_actor():
    """The foreign key the seed exists for: a status change written as the system actor."""
    from apps.applications.models import ApplicationStatusHistory
    from apps.applications.services import transition_application_status
    from tests.tenant_fixtures import build_tenant_world

    world = build_tenant_world(application_status="submitted")
    transition_application_status(
        application=world.application,
        new_status="under_review",
        changed_by=SYSTEM_ACTOR_ID,
        notes="fixall F3.1 probe",
    )
    history = ApplicationStatusHistory.objects.filter(application=world.application).order_by("-created_at").first()
    assert history is not None
    assert str(history.changed_by_id) == SYSTEM_ACTOR_ID

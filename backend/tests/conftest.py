"""Shared pytest fixtures for the Beanola Django API test suite."""

import os

import django
import pytest

# Configure Django settings before anything else
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ.setdefault("TESTING", "1")

django.setup()

from rest_framework.test import APIClient, APIRequestFactory  # noqa: E402
from django.core.cache import cache  # noqa: E402
from django.db import connection  # noqa: E402


def pytest_collection_modifyitems(session, config, items):
    """Run each collected test once (fixall F3.6, finding W3-R1-6).

    pytest drops a directory named twice on the command line, but it collects a
    file once for every time it is named, so a selection that lists a file twice
    ran each of its tests twice. For a ``@given`` method the second run has a new
    instance as ``self``, and Hypothesis's ``differing_executors`` health check
    fails it: ``test_capability_endpoint_shape.py`` in finish-2026-11-21 W3. The
    first item of each node id is kept and the others are reported as deselected,
    so the run's summary counts them. ``--keep-duplicates`` keeps every item, as
    asked.
    """
    if config.getoption("keepduplicates", False):
        return
    seen: set[str] = set()
    kept, duplicates = [], []
    for item in items:
        (duplicates if item.nodeid in seen else kept).append(item)
        seen.add(item.nodeid)
    if duplicates:
        config.hook.pytest_deselected(items=duplicates)
        items[:] = kept


@pytest.fixture(scope="session", autouse=True)
def _guard_test_database_host():
    """Abort before the test database is created when the host is not local.

    Student-journey-repair task 2.1 (clause 3.16). Autouse session fixtures are
    instantiated ahead of pytest-django's ``django_db_setup``, so a refused host
    never reaches ``CREATE DATABASE``.
    """
    from django.conf import settings

    from tests.db_host_guard import assert_test_database_host_is_local

    assert_test_database_host_is_local(settings.DATABASES)
    yield


@pytest.fixture(scope="session")
def django_db_setup(
    request,
    django_test_environment,
    django_db_modify_db_settings,
    django_db_blocker,
    _guard_test_database_host,
):
    """Build each test database from the verified baseline plus the SQL scripts.

    Spec B task 6.2 (Requirement 7.1, 7.6; design section 7 point 4). Replaces
    pytest-django's ``django_db_setup``, and with it the session fixture that
    created the ``managed = False`` tables from the models. The order is in
    ``tests/sql_test_database.py``. A server older than Postgres 17, a failing
    baseline statement, an empty ``search_path`` or a failing script stops the
    session with a message that names the check and never a URL. Requests Spec
    A's host guard first, so a refused host never reaches ``CREATE DATABASE``.
    """
    from django.core.management import call_command
    from django.core.management.base import CommandError

    from apps.common.sql_baseline import BaselineError
    from tests.sql_test_database import build_test_database

    with django_db_blocker.unblock():
        try:
            original_name = build_test_database(
                connection,
                call_command=call_command,
                database_url=os.environ.get("DATABASE_URL"),
            )
        except (BaselineError, CommandError) as exc:
            # shouldstop first: a pytest-xdist worker that only exits leaves the
            # controller with an unfinished item and an INTERNALERROR; with it the
            # controller stops the whole run and prints this message.
            request.session.shouldstop = str(exc)
            pytest.exit(str(exc), returncode=pytest.ExitCode.USAGE_ERROR)
    yield
    with django_db_blocker.unblock():
        connection.creation.destroy_test_db(original_name, verbosity=0)


@pytest.fixture(scope="session", autouse=True)
def _assert_isolated_test_infrastructure():
    """Fail early when the test run could touch a shared broker, result backend or JTI database.

    Task 6.3 (R7.4). The values come from ``config/settings/base.py``'s
    ``_is_testing`` block, because settings are loaded before any ``conftest.py``.
    This fixture only asserts they are in effect. Failures name the setting and,
    for the JTI database, the expected number; they never print a URL.
    """
    import re
    from urllib.parse import urlsplit

    from django.conf import settings

    assert settings.CELERY_BROKER_URL == "memory://", "CELERY_BROKER_URL must be memory:// under test"
    assert settings.CELERY_RESULT_BACKEND == "cache+memory://", (
        "CELERY_RESULT_BACKEND must be cache+memory:// under test"
    )
    worker = os.environ.get("PYTEST_XDIST_WORKER", "")
    match = re.fullmatch(r"gw(\d+)", worker)
    expected = 9 + int(match.group(1)) if match else 8
    actual = urlsplit(settings.JTI_REDIS_URL).path.lstrip("/")
    assert actual == str(expected), f"JTI_REDIS_URL must use Redis database {expected} for this worker"
    yield


@pytest.fixture(autouse=True)
def _truncate_unmanaged_tables_after_transactional_tests(request, django_db_blocker):
    """Empty ``managed = False`` tables after every transactional test.

    Task 6.3 (R7.5). Django's flush resets the tables of managed models only, so
    rows a transactional test wrote to an unmanaged table survived into the next
    test. Non-transactional tests roll back and need nothing. Managed tables
    (``django_content_type`` and ``auth_permission`` included) and the two history
    tables are left alone. The clean-up is ``tests/sql_test_database.py``'s
    ``reset_unmanaged_tables``, which also seeds the system actor again
    (``profiles`` is one of the tables it empties; fixall F3.1).
    """
    yield
    from django.test import TransactionTestCase, TestCase

    instance = getattr(request, "instance", None)
    is_unittest_transactional = isinstance(instance, TransactionTestCase) and not isinstance(
        instance, TestCase
    )
    marker = request.node.get_closest_marker("django_db")
    marked_transactional = bool(marker and marker.kwargs.get("transaction"))
    if (
        not marked_transactional
        and "transactional_db" not in request.fixturenames
        and not is_unittest_transactional
    ):
        return
    from tests.sql_test_database import reset_unmanaged_tables

    with django_db_blocker.unblock():
        reset_unmanaged_tables(connection)


@pytest.fixture(autouse=True)
def _reset_rate_limit_cache():
    """Clear the shared cache before every test.

    The django-ratelimit ``RateLimitMiddleware`` stores per-IP request counts
    in the default cache. Without a reset between tests the coarse buckets
    accumulate across the suite and unrelated tests start seeing 429
    ``RATE_LIMITED`` responses (they pass in isolation but fail in a full
    run). Clearing the cache per test keeps rate-limit state isolated without
    disabling the middleware, so the limiter's own tests still exercise it.
    """
    cache.clear()
    yield
    cache.clear()


@pytest.fixture()
def api_client():
    """Return a DRF APIClient instance for making test requests."""
    return APIClient()


@pytest.fixture()
def api_request_factory():
    """Return a DRF APIRequestFactory for building request objects."""
    return APIRequestFactory()


# ---------------------------------------------------------------------------
# Multi-tenant (Beanola) shared fixtures — spec multi-tenant-beanola-admissions
# ---------------------------------------------------------------------------


@pytest.fixture()
def tenant_world(db):
    """Build one fully-linked tenant object graph against the test DB.

    Returns a ``TenantWorld`` dataclass exposing institution, canonical
    program, offering, intake, program-intake, student, application, staff,
    membership, and access-grant rows. Requires the pytest-django ``db``
    fixture so the ``managed=False`` tenant tables (built from the SQL
    baseline and scripts by ``django_db_setup``) are available.
    """
    from tests.tenant_fixtures import build_tenant_world

    return build_tenant_world()


@pytest.fixture()
def tenant_world_factory(db):
    """Return the ``build_tenant_world`` callable for parametrised builds.

    Lets a test create several independent or canonical-sharing worlds with
    custom priorities, residency rules, capacity, or grant scopes.
    """
    from tests.tenant_fixtures import build_tenant_world

    return build_tenant_world


@pytest.fixture()
def two_tenant_worlds(db):
    """Build two independent tenant worlds that share one canonical program."""
    from tests.tenant_fixtures import build_two_tenant_worlds

    return build_two_tenant_worlds()

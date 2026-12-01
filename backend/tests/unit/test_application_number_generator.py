"""Application-number generator tests.

Verifies the canonical Postgres-sequence path AND the legacy fallback
preserve the format invariant ``{CODE}{YEAR}{5-digit-zero-padded}``.

These tests do not touch the DB — they patch the connection cursor and
the institution resolver.
"""

from __future__ import annotations

import os
import pytest
import re

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
os.environ["TESTING"] = "1"

django.setup()

from unittest.mock import patch  # noqa: E402


@pytest.fixture(autouse=True)
def _noop_atomic_for_sql_helper():
    """Make the savepoint wrapper in the SQL-helper path a no-op.

    ``_generate_application_number`` / ``_generate_student_number`` wrap their
    ``SELECT next_*()`` call in ``transaction.atomic()`` (savepoint) so a
    missing function rolls back without poisoning the outer transaction. These
    tests patch a fake ``connection`` and never touch a real DB, so the real
    ``transaction.atomic`` (which would require DB access) is replaced with a
    passthrough context manager.
    """
    import contextlib
    from unittest.mock import patch as _patch

    @contextlib.contextmanager
    def _passthrough(*a, **k):
        yield

    with _patch("django.db.transaction.atomic", _passthrough):
        yield



@pytest.fixture(autouse=True)
def _passthrough_access_scope_autouse():
    """Neutralise multi-tenant application scoping for these tests.

    The admin review / document / export paths now route through
    ``AccessScopeService().filter_applications`` (multi-tenant Beanola). These
    tests predate that scoping and assert review/notification/export behaviour
    for an admin actor, so the scope service returns the queryset unchanged
    (document_views imports it at module level; other call sites import it
    lazily from apps.catalog.services).
    """
    from unittest.mock import patch as _patch
    targets = []
    try:
        import apps.applications.document_views as _document_views
        # Only patch the module-level name if it is still there. Task 9.4 moved
        # ``document_views`` onto the shared ``resolve_scoped_application`` seam and
        # dropped its module-level ``AccessScopeService`` import, at which point this
        # fixture began raising ``AttributeError`` **at setup** and every case in this
        # file errored rather than ran. Guarding the patch target (rather than only
        # the import) is what makes the fixture describe the code that exists. The
        # remaining ``apps.catalog.services.AccessScopeService`` target below is the
        # real seam: ``resolve_scoped_application`` imports it lazily from there.
        # (admissions-v2 GATE-13.1-02, closed by task 13.6.)
        if hasattr(_document_views, "AccessScopeService"):
            targets.append("apps.applications.document_views.AccessScopeService")
    except Exception:
        pass
    targets.append("apps.catalog.services.AccessScopeService")
    mocks = []
    import contextlib
    with contextlib.ExitStack() as stack:
        for t in targets:
            m = stack.enter_context(_patch(t))
            m.return_value.filter_applications.side_effect = lambda qs, _user: qs
            m.return_value.filters_for_user.return_value = __import__(
                "apps.catalog.services", fromlist=["ScopeFilters"]
            ).ScopeFilters(True, set(), set(), set())
        yield



_FORMAT_RE = re.compile(r"^[A-Z]{2,8}\d{4}\d{5}$")


class _FakeCursor:
    def __init__(self, return_value):
        self._return_value = return_value
        self.captured_args: list = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql, args=None):
        self.captured_args.append(args)

    def fetchone(self):
        if callable(self._return_value):
            return self._return_value(self.captured_args[-1])
        return self._return_value


class _FakeConnection:
    def __init__(self, cursor: _FakeCursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


class TestApplicationNumberGenerator:
    def test_format_invariant_via_sql_function(self):
        """SQL helper returns a properly formatted number.

        The clock is frozen in 2026 (fixall F2.13): the helper is passed the current
        year, so asserting 2026 against the real clock failed from 2027-01-01.
        """
        from datetime import datetime, timezone as dt_timezone

        frozen_now = datetime(2026, 6, 15, 12, 0, tzinfo=dt_timezone.utc)
        cursor = _FakeCursor(("MIHAS202600042",))
        with patch(
            "apps.applications._view_helpers._resolve_institution_code",
            return_value="MIHAS",
        ), patch(
            "django.db.connection", _FakeConnection(cursor)
        ), patch("django.utils.timezone.now", return_value=frozen_now):
            from apps.applications._view_helpers import _generate_application_number
            result = _generate_application_number("MIHAS Original Name")

        assert result == "MIHAS202600042"
        assert _FORMAT_RE.match(result), f"format invariant violated: {result}"
        assert cursor.captured_args[-1] == ["MIHAS", 2026]  # noqa: E501  # plus year integration test below

    def test_format_invariant_for_KATC(self):
        """SQL helper handles a different institution code correctly."""
        from datetime import datetime
        year = datetime.now().year
        cursor = _FakeCursor(lambda args: (f"{args[0]}{args[1]}00007",))
        with patch(
            "apps.applications._view_helpers._resolve_institution_code",
            return_value="KATC",
        ), patch(
            "django.db.connection", _FakeConnection(cursor)
        ):
            from apps.applications._view_helpers import _generate_application_number
            result = _generate_application_number("Kalulushi Trade College")

        expected = f"KATC{year}00007"
        assert result == expected
        assert _FORMAT_RE.match(result), result

    def test_legacy_fallback_path_preserves_format(self):
        """If the SQL function call raises, fallback path still returns the format."""
        from datetime import datetime
        year = datetime.now().year

        # Simulate the cursor.execute raising — the helper falls back.
        class _RaisingCursor:
            def __enter__(self):
                return self
            def __exit__(self, *_args):
                return False
            def execute(self, *_args, **_kwargs):
                raise Exception("function next_application_number does not exist")
            def fetchone(self):
                return None

        class _RaisingConn:
            def cursor(self):
                return _RaisingCursor()

        with patch(
            "apps.applications._view_helpers._resolve_institution_code",
            return_value="MIHAS",
        ), patch(
            "django.db.connection", _RaisingConn()
        ), patch(
            "apps.applications._view_helpers.Application"
        ) as model_mock:
            qs_mock = model_mock.objects.filter.return_value
            qs_mock.count.return_value = 0
            qs_mock.exists.return_value = False

            from apps.applications._view_helpers import _generate_application_number
            result = _generate_application_number("MIHAS")

        assert _FORMAT_RE.match(result), f"fallback format invariant: {result}"
        assert result.startswith(f"MIHAS{year}"), result


class _DriverUniqueViolation(Exception):
    """Stands in for psycopg2's UniqueViolation: carries ``diag.constraint_name``."""

    def __init__(self, constraint: str):
        from types import SimpleNamespace

        super().__init__(f'duplicate key value violates unique constraint "{constraint}"')
        self.diag = SimpleNamespace(constraint_name=constraint)


def _integrity_error(constraint: str):
    """An IntegrityError wrapping a driver error that names ``constraint``,
    the way Django wraps psycopg2's."""
    from django.db import IntegrityError

    error = IntegrityError(f'duplicate key value violates unique constraint "{constraint}"')
    error.__cause__ = _DriverUniqueViolation(constraint)
    return error


class TestCreateApplicationWithNumber:
    """The bounded retry on ``applications_application_number_key`` (problem 4).

    Real concurrency against PostgreSQL is covered by
    ``tests/integration/test_application_number_concurrency.py``; these pin the
    retry's rules without a database.
    """

    NUMBER_TAKEN = "applications_application_number_key"

    def test_a_taken_number_is_replaced_and_the_insert_retried(self):
        from apps.applications import _view_helpers

        created = object()
        with patch("apps.applications._view_helpers.Application") as model, patch(
            "apps.applications._view_helpers._generate_application_number",
            return_value="BNL202600002",
        ) as generate:
            model.objects.create.side_effect = [_integrity_error(self.NUMBER_TAKEN), created]
            result = _view_helpers._create_application_with_number(
                {"application_number": "BNL202600001", "full_name": "A"}, "Some School"
            )

        assert result is created
        generate.assert_called_once_with("Some School")
        assert [c.kwargs for c in model.objects.create.call_args_list] == [
            {"application_number": "BNL202600001", "full_name": "A"},
            {"application_number": "BNL202600002", "full_name": "A"},
        ]

    def test_any_other_integrity_error_is_raised_at_once(self):
        from django.db import IntegrityError

        from apps.applications import _view_helpers

        with patch("apps.applications._view_helpers.Application") as model, patch(
            "apps.applications._view_helpers._generate_application_number"
        ) as generate:
            model.objects.create.side_effect = _integrity_error(
                "applications_public_tracking_code_key"
            )
            with pytest.raises(IntegrityError):
                _view_helpers._create_application_with_number(
                    {"application_number": "BNL202600001"}, ""
                )

        assert model.objects.create.call_count == 1
        generate.assert_not_called()

    def test_the_retry_is_bounded(self):
        from django.db import IntegrityError

        from apps.applications import _view_helpers

        attempts = _view_helpers.APPLICATION_NUMBER_INSERT_ATTEMPTS
        with patch("apps.applications._view_helpers.Application") as model, patch(
            "apps.applications._view_helpers._generate_application_number",
            return_value="BNL202600009",
        ) as generate:
            model.objects.create.side_effect = _integrity_error(self.NUMBER_TAKEN)
            with pytest.raises(IntegrityError):
                _view_helpers._create_application_with_number(
                    {"application_number": "BNL202600001"}, ""
                )

        assert attempts == 5
        assert model.objects.create.call_count == attempts
        assert generate.call_count == attempts - 1

    def test_the_callers_kwargs_are_not_rewritten(self):
        from apps.applications import _view_helpers

        create_kwargs = {"application_number": "BNL202600001"}
        with patch("apps.applications._view_helpers.Application") as model, patch(
            "apps.applications._view_helpers._generate_application_number",
            return_value="BNL202600002",
        ):
            model.objects.create.side_effect = [_integrity_error(self.NUMBER_TAKEN), object()]
            _view_helpers._create_application_with_number(create_kwargs, "")

        assert create_kwargs == {"application_number": "BNL202600001"}

    def test_sqlite_is_recognised_by_its_message(self):
        from django.db import IntegrityError

        from apps.applications import _view_helpers

        sqlite_style = IntegrityError("UNIQUE constraint failed: applications.application_number")
        other = IntegrityError("UNIQUE constraint failed: applications.public_tracking_code")
        assert _view_helpers._is_application_number_conflict(sqlite_style)
        assert not _view_helpers._is_application_number_conflict(other)

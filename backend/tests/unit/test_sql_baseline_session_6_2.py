"""The test-database build from the SQL baseline (Spec B task 6.2, design section 7 points 3 and 4).

Pins the four rules the session depends on:

* the loader skips a comment-only fragment, such as the trailer ``pg_dump`` ends with;
* the version check refuses a server below 170000 and a non-PostgreSQL connection,
  and answers through the maintenance connection when the configured database
  does not exist;
* the ``search_path`` check refuses an empty value, and the build runs it on the
  fresh session after the load and before ``migrate``;
* no message prints a URL, a host or a password.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from django.db import DEFAULT_DB_ALIAS, connection, connections

from apps.common import sql_baseline
from apps.common.sql_baseline import (
    POSTGRES_17_REQUIRED,
    BaselineError,
    baseline_statements,
    is_comment_only,
    load_baseline,
    require_postgres_17,
    require_search_path,
)

PG_DUMP_TRAILER_FIXTURE = """\
--
-- PostgreSQL database dump
--

SELECT pg_catalog.set_config('search_path', '', false);

CREATE FUNCTION public.f() RETURNS integer
    LANGUAGE plpgsql
    AS $$ BEGIN RETURN 1; END; $$;

CREATE TABLE public.t (
    id integer NOT NULL
);

--
-- PostgreSQL database dump complete
--

"""

SECRET_URL = "postgresql://someone:s3cret-pass@db.internal.example:6543/prod"


class _RecordingCursor:
    def __init__(self, rows=None):
        self.executed: list[str] = []
        self._rows = list(rows or [])

    def execute(self, sql, params=None):
        self.executed.append(sql)

    def fetchone(self):
        return self._rows.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _FakeCreation:
    def __init__(self, cursor):
        self._cursor = cursor
        self.used = False

    @contextmanager
    def _nodb_cursor(self):
        self.used = True
        yield self._cursor


class _FakeConnection:
    def __init__(self, vendor="postgresql", version_rows=None, cursor=None):
        self.vendor = vendor
        self.creation = _FakeCreation(_RecordingCursor(version_rows))
        self._cursor = cursor or _RecordingCursor()

    def cursor(self):
        return self._cursor


def _assert_no_url(message: str) -> None:
    for fragment in ("://", "someone", "s3cret-pass", "db.internal.example", "6543"):
        assert fragment not in message, f"{fragment!r} leaked into {message!r}"


# --- loader ---------------------------------------------------------------------------


def test_loader_skips_the_comment_only_trailer_pg_dump_ends_with(tmp_path):
    statements = baseline_statements(PG_DUMP_TRAILER_FIXTURE)

    assert len(statements) == 3
    assert statements[0].endswith("SELECT pg_catalog.set_config('search_path', '', false)")
    assert "RETURN 1; END; $$" in statements[1], "the dollar-quoted body must stay whole"
    assert statements[2].endswith("id integer NOT NULL\n)")
    assert is_comment_only("\n--\n-- PostgreSQL database dump complete\n--\n\n")
    assert is_comment_only("/* only a block comment */\n  -- and a line comment\n")
    assert not is_comment_only("-- a comment\nSELECT 1")

    path = tmp_path / "baseline.sql"
    path.write_text(PG_DUMP_TRAILER_FIXTURE, encoding="utf-8")
    fake = _FakeConnection()
    assert load_baseline(fake, path) == 3
    assert fake.cursor().executed == statements, "the trailer must never reach the cursor"


def test_a_failing_statement_names_its_number_and_never_a_url(tmp_path):
    class _Failing(_RecordingCursor):
        def execute(self, sql, params=None):
            super().execute(sql, params)
            if "CREATE TABLE" in sql:
                raise RuntimeError("relation already exists")

    path = tmp_path / "baseline.sql"
    path.write_text(PG_DUMP_TRAILER_FIXTURE, encoding="utf-8")
    with pytest.raises(BaselineError) as caught:
        load_baseline(_FakeConnection(cursor=_Failing()), path)

    message = str(caught.value)
    assert message.startswith("baseline statement 3 of 3 failed: ")
    assert "relation already exists" in message
    _assert_no_url(message)


# --- version check --------------------------------------------------------------------


def test_version_check_refuses_postgres_16_through_the_maintenance_connection():
    fake = _FakeConnection(version_rows=[("160000",)])

    with pytest.raises(BaselineError) as caught:
        require_postgres_17(fake, SECRET_URL)

    message = str(caught.value)
    assert message == f"{POSTGRES_17_REQUIRED}: the server is Postgres 16"
    assert fake.creation.used, "the check must query through connection.creation._nodb_cursor()"
    _assert_no_url(message)


def test_version_check_accepts_170000():
    assert require_postgres_17(_FakeConnection(version_rows=[("170000",)])) == 170000


def test_version_check_refuses_a_non_postgres_connection_naming_only_the_scheme():
    fake = _FakeConnection(vendor="mysql")

    with pytest.raises(BaselineError) as caught:
        require_postgres_17(fake, "mysql://someone:s3cret-pass@db.internal.example:6543/prod")

    message = str(caught.value)
    assert message.startswith(POSTGRES_17_REQUIRED)
    assert "URL scheme: mysql" in message
    assert not fake.creation.used, "nothing may be queried before the vendor check"
    _assert_no_url(message)


def test_version_check_answers_when_the_configured_database_does_not_exist(django_db_blocker):
    if connection.vendor != "postgresql":
        pytest.skip("needs a PostgreSQL server")
    wrapper = connections[DEFAULT_DB_ALIAS]
    settings_dict = {**wrapper.settings_dict, "NAME": "spec_b_6_2_no_such_database"}
    missing = type(wrapper)(settings_dict, alias="spec_b_6_2_missing_database")
    try:
        with django_db_blocker.unblock():
            version_num = require_postgres_17(missing)
    finally:
        missing.close()

    assert version_num >= sql_baseline.MIN_SERVER_VERSION_NUM


# --- search_path check ----------------------------------------------------------------


def test_search_path_check_refuses_an_empty_search_path(django_db_blocker):
    if connection.vendor != "postgresql":
        pytest.skip("needs a PostgreSQL server")
    wrapper = connections[DEFAULT_DB_ALIAS]
    # The maintenance database, so the probe never depends on the configured one.
    probe = type(wrapper)({**wrapper.settings_dict, "NAME": "postgres"}, alias="spec_b_6_2_search_path_probe")
    try:
        with django_db_blocker.unblock():
            with probe.cursor() as cursor:
                cursor.execute("SELECT pg_catalog.set_config('search_path', '', false)")
            with pytest.raises(BaselineError) as caught:
                require_search_path(probe)
    finally:
        probe.close()

    message = str(caught.value)
    assert message.startswith("search_path check failed")
    _assert_no_url(message)


def test_search_path_check_runs_on_the_fresh_session_before_migrate(monkeypatch):
    from tests import sql_test_database

    events: list[str] = []

    class _Creation:
        def _create_test_db(self, verbosity, autoclobber, keepdb=False):
            events.append(f"create(autoclobber={autoclobber}, keepdb={keepdb})")
            return "test_probe_gw0"

    class _Connection:
        alias = "default"
        vendor = "postgresql"

        def __init__(self):
            self.settings_dict = {"NAME": "probe"}
            self.creation = _Creation()

        def close(self):
            events.append("close")

    monkeypatch.setattr(sql_test_database, "require_postgres_17", lambda conn, url=None: events.append("version"))
    monkeypatch.setattr(sql_test_database, "load_baseline", lambda conn: events.append("load"))
    monkeypatch.setattr(sql_test_database, "require_search_path", lambda conn: events.append("search_path"))
    monkeypatch.setattr(sql_test_database, "seed_system_actor", lambda conn: events.append("seed_system_actor"))

    from django.conf import settings

    monkeypatch.setitem(settings.DATABASES, "default", {**settings.DATABASES["default"]})
    fake = _Connection()
    original = sql_test_database.build_test_database(
        fake, call_command=lambda *args, **kwargs: events.append(args[0]), database_url=SECRET_URL
    )

    assert original == "probe"
    assert fake.settings_dict["NAME"] == "test_probe_gw0"
    assert events == [
        "version",
        "create(autoclobber=True, keepdb=False)",
        "close",
        "load",
        "close",
        "search_path",
        "migrate",
        "apply_sql_migrations",
        "search_path",
        "seed_system_actor",
    ]

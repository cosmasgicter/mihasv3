"""fixall F4 (CI harness-smoke shard 4): an ASGI request must not leave its database connection open.

The backend is served by uvicorn under ASGI (``backend/Dockerfile``, the harness compose file).
Django runs each ASGI request's synchronous code in its own thread
(``asgiref.ThreadSensitiveContext``), and database connections are per thread, so a
connection is never reused by a later request. With ``CONN_MAX_AGE > 0`` Django also does not
close it when the request ends, so it stays open until the thread's objects are garbage
collected. Django's documentation says persistent connections should be disabled under ASGI
(``docs/ref/databases``, "Persistent connections"; ticket #33497).

Measured on 2026-12-01: during the broad matrix the harness web container held up to 73 idle
connections (Postgres allows 100 there, production's compose file 50). On CI shard 4 Postgres
refused a connection ("FATAL: sorry, too many clients already", 09:03:12Z) and
``GET /api/v1/catalog/intakes/`` answered 500 (run 46611714445, job 142518371614).

Each test reads the value the ASGI-served settings modules actually set, in a fresh
interpreter, because the test process runs ``config.settings.dev``.
"""
from __future__ import annotations

import ast
import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from django.core.handlers.asgi import ASGIHandler
from django.db import connections
from django.http import HttpResponse
from django.test import override_settings
from django.urls import path

from tests.unit.test_startup_env_validation import _child_env

BACKEND_DIR = Path(__file__).resolve().parents[2]

#: Every settings module that the uvicorn (ASGI) process runs with.
ASGI_SETTINGS_MODULES = ("config.settings.prod", "config.settings.staging", "config.settings.harness")

_SEEN: list = []


def _probe(request):
    connection = connections["default"]
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
    _SEEN.append(connection)
    return HttpResponse("ok")


urlpatterns = [path("f4-db-probe/", _probe)]


def _conn_max_age(settings_module: str) -> int | None:
    code = (
        "import django; django.setup(); from django.conf import settings; "
        "print(repr(settings.DATABASES['default']['CONN_MAX_AGE']))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=_child_env(settings_module, empty=None),
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-800:]
    return ast.literal_eval(result.stdout.strip().splitlines()[-1])  # an int or None


@pytest.mark.parametrize("settings_module", ASGI_SETTINGS_MODULES)
def test_asgi_served_settings_keep_no_persistent_connection(settings_module):
    assert _conn_max_age(settings_module) == 0, (
        f"{settings_module} sets CONN_MAX_AGE above 0, so every ASGI request leaves its "
        "database connection open until garbage collection"
    )


async def _get(app: ASGIHandler) -> int:
    sent: list[dict] = []
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()  # no disconnect while the response is produced

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/f4-db-probe/",
        "raw_path": b"/f4-db-probe/",
        "query_string": b"",
        "headers": [(b"host", b"testserver")],
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    await app(scope, receive, send)
    return sent[0]["status"]


@pytest.mark.django_db
def test_an_asgi_request_closes_its_connection_under_the_production_setting():
    """Five requests through Django's own ASGI handler, with production's CONN_MAX_AGE.

    The probe view keeps a reference to the connection it used, so garbage collection
    cannot close it behind the test's back: what is measured is whether Django closed it.
    """
    production_max_age = _conn_max_age("config.settings.prod")
    shared = connections.settings["default"]
    previous = shared["CONN_MAX_AGE"]
    _SEEN.clear()
    try:
        shared["CONN_MAX_AGE"] = production_max_age
        with override_settings(ROOT_URLCONF=__name__, MIDDLEWARE=[], ALLOWED_HOSTS=["testserver"]):
            app = ASGIHandler()

            async def five():
                return [await _get(app) for _ in range(5)]

            statuses = asyncio.run(five())
        assert statuses == [200] * 5
        assert len(_SEEN) == 5
        assert len({id(conn) for conn in _SEEN}) == 5, "each ASGI request runs in its own thread"
        still_open = [conn for conn in _SEEN if conn.connection is not None and not conn.connection.closed]
        assert still_open == [], (
            f"{len(still_open)} of 5 requests left their connection open "
            f"(CONN_MAX_AGE={production_max_age!r})"
        )
    finally:
        shared["CONN_MAX_AGE"] = previous
        for conn in _SEEN:
            # The raw DB-API connection: each wrapper belongs to its request's thread, and an
            # open one would also keep the test database from being dropped.
            if conn.connection is not None:
                conn.connection.close()
        _SEEN.clear()

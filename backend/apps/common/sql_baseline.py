"""Load the verified baseline schema into an empty local database.

Spec B (platform-simplification-and-polish) design section 7, tasks 6.2 and 6.6.
Two local database builds use this module, in one order: load
``backend/scripts/00_full_schema.sql`` (the Neon capture of task 6.1), close the
connection, check ``search_path`` on the fresh session, then run
``migrate --noinput`` and ``apply_sql_migrations``. They are the backend test
session (``tests/conftest.py``) and ``harness_bootstrap``. Production never loads
the baseline: it boots with ``apply_sql_migrations`` alone.

Why the connection is closed after the load: every plain ``pg_dump`` preamble
runs ``SELECT pg_catalog.set_config('search_path', '', false);``, a session
setting. On that session Django's introspection would see no ``django_migrations``
and ``migrate`` would fail with "no schema has been selected to create in".

Messages from this module never contain a connection string, host or password:
the version check names only the URL scheme or the server's major version.

The baseline carries no rows, so both builds also run ``seed_system_actor``
(fixall F3.1, finding W4-R1-4): ``backend/scripts/system_actor_seed.sql`` is
named in the baseline's ``migration_history``, so ``apply_sql_migrations`` never
runs it on a database built this way.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import urlsplit

from apps.common.management.commands.apply_sql_migrations import _split_sql_statements

BASELINE_PATH = Path(__file__).resolve().parents[2] / "scripts" / "00_full_schema.sql"
SYSTEM_ACTOR_SEED_PATH = BASELINE_PATH.parent / "system_actor_seed.sql"
MIN_SERVER_VERSION_NUM = 170000
POSTGRES_17_REQUIRED = "backend tests require Postgres 17"

_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_LINE_COMMENT_RE = re.compile(r"--[^\n]*")


class BaselineError(RuntimeError):
    """The baseline could not be loaded, or the session it needs is not in place."""


def is_comment_only(fragment: str) -> bool:
    """True when ``fragment`` holds nothing but ``--`` / ``/* */`` comments and whitespace.

    ``_split_sql_statements`` returns any text after the last ``;`` as a final
    statement, and ``pg_dump`` ends with a comment-only trailer. psycopg2 raises
    "can't execute an empty query" for such a string, so the loader skips it.
    """
    without_blocks = _BLOCK_COMMENT_RE.sub("", fragment)
    return not _LINE_COMMENT_RE.sub("", without_blocks).strip()


def baseline_statements(sql: str) -> list[str]:
    """Split ``sql`` into executable statements, dropping comment-only fragments.

    The splitter keeps dollar-quoted bodies, quoted strings and comments whole.
    """
    return [statement for statement in _split_sql_statements(sql) if not is_comment_only(statement)]


def load_baseline(connection, path: Path = BASELINE_PATH) -> int:
    """Execute the baseline one statement at a time; return the number executed.

    A failing statement raises ``BaselineError`` with its number and its first
    200 characters. The baseline holds no row data except ``migration_history``
    names, so nothing sensitive can appear in the message.
    """
    statements = baseline_statements(Path(path).read_text(encoding="utf-8"))
    with connection.cursor() as cursor:
        for number, statement in enumerate(statements, start=1):
            try:
                cursor.execute(statement)
            except Exception as exc:
                raise BaselineError(
                    f"baseline statement {number} of {len(statements)} failed: "
                    f"{statement[:200]!r}: {exc.__class__.__name__}: {exc}"
                ) from exc
    return len(statements)


def seed_system_actor(connection, path: Path = SYSTEM_ACTOR_SEED_PATH) -> None:
    """Run the repository's own idempotent system-actor seed on ``connection``.

    The seed is one ``INSERT ... ON CONFLICT (id) DO NOTHING``, so a database that
    already holds the row is left as it is. Every automated status change writes
    the actor's id into a column with a foreign key to ``profiles``.
    """
    with connection.cursor() as cursor:
        cursor.execute(Path(path).read_text(encoding="utf-8"))


def require_search_path(connection) -> str:
    """Stop unless this session's ``search_path`` selects at least one schema.

    ``current_schema()`` is NULL when no schema on the path exists, which is the
    state the dump's preamble leaves behind. Returns the selected schema.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_schema(), current_setting('search_path')")
        schema, search_path = cursor.fetchone()
    if not schema:
        raise BaselineError(
            "search_path check failed: this session's search_path "
            f"({search_path!r}) names no schema, so migrate and apply_sql_migrations "
            "cannot run on it"
        )
    return schema


def require_postgres_17(connection, database_url: str | None = None) -> int:
    """Stop unless the server is PostgreSQL 17 or later; return ``server_version_num``.

    The query goes through ``connection.creation._nodb_cursor()``, the maintenance
    connection Django's own test-database creation uses, so a configured database
    that does not exist yet still gets this answer and not a connection error.
    """
    if connection.vendor != "postgresql":
        scheme = urlsplit(database_url).scheme if database_url else ""
        raise BaselineError(
            f"{POSTGRES_17_REQUIRED}: the configured database is not PostgreSQL "
            f"(URL scheme: {scheme or connection.vendor})"
        )
    with connection.creation._nodb_cursor() as cursor:
        cursor.execute("SHOW server_version_num")
        version_num = int(cursor.fetchone()[0])
    if version_num < MIN_SERVER_VERSION_NUM:
        raise BaselineError(f"{POSTGRES_17_REQUIRED}: the server is Postgres {version_num // 10000}")
    return version_num


__all__ = [
    "BASELINE_PATH",
    "BaselineError",
    "MIN_SERVER_VERSION_NUM",
    "POSTGRES_17_REQUIRED",
    "SYSTEM_ACTOR_SEED_PATH",
    "baseline_statements",
    "is_comment_only",
    "load_baseline",
    "require_postgres_17",
    "require_search_path",
    "seed_system_actor",
]

"""Build each backend test database from the verified baseline and the SQL scripts.

Spec B (platform-simplification-and-polish) task 6.2, design section 7 point 4.
``tests/conftest.py`` overrides pytest-django's ``django_db_setup`` with
``build_test_database``. Each pytest-xdist worker gets its own database (the
``_gwN`` suffix that ``django_db_modify_db_settings`` puts in ``TEST.NAME``), built
in this order:

1. stop unless the server is Postgres 17, before anything is created;
2. create the test database empty (``_create_test_db`` runs nothing) and switch
   the connection to it;
3. load ``backend/scripts/00_full_schema.sql``;
4. close the connection, because the dump's preamble emptied this session's
   ``search_path``;
5. on the fresh session, stop unless ``search_path`` names a schema (with an empty
   path ``migrate`` fails first with Django's own error, so a check placed only
   after it would never fire);
6. ``migrate --noinput`` (Django's own tables; the baseline has none) and
   ``apply_sql_migrations`` (every script newer than ``migration_history``);
7. check ``search_path`` once more.

``--reuse-db`` is not supported: every session starts from an empty database.
"""

from __future__ import annotations

import io

from apps.common.sql_baseline import load_baseline, require_postgres_17, require_search_path


def build_test_database(connection, *, call_command, database_url: str | None = None) -> str:
    """Create and build this worker's test database; return the original database NAME."""
    from django.conf import settings

    require_postgres_17(connection, database_url)
    original_name = connection.settings_dict["NAME"]
    test_name = connection.creation._create_test_db(verbosity=0, autoclobber=True, keepdb=False)
    connection.close()
    # The two NAME writes mirror Django's own create_test_db, which this replaces.
    settings.DATABASES[connection.alias]["NAME"] = test_name
    connection.settings_dict["NAME"] = test_name
    load_baseline(connection)
    connection.close()
    require_search_path(connection)
    call_command("migrate", "--noinput", verbosity=0)
    call_command("apply_sql_migrations", stdout=io.StringIO())
    require_search_path(connection)
    return original_name


__all__ = ["build_test_database"]

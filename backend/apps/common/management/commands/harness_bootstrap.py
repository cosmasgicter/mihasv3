"""harness_bootstrap — prepare a fresh throwaway DB for the local V2 E2E harness.

This is the ONLY schema/bootstrap entry point the isolated local release
harness (``.kiro/specs/admissions-v2-canonical-rebuild`` design section 16,
R18.1) uses. It is deliberately harness-only and never runs in production.

How the schema is built
-----------------------
The same way every backend test database is built (Spec B tasks 6.2 and 6.6,
design section 7 points 4 and 8): load the verified baseline
``backend/scripts/00_full_schema.sql`` (the Neon capture of task 6.1), close the
connection because the dump's preamble empties the session's ``search_path``,
check on the fresh session that ``search_path`` names a schema, then run
``migrate --noinput`` (Django's own tables, which the baseline does not carry)
and ``apply_sql_migrations`` (every script newer than the baseline's
``migration_history``). So the harness runs on the schema production runs, with
its constraints, triggers and SQL functions, not on tables built from the models.
The loader is ``apps.common.sql_baseline``, shared with the test session. A
database that already has ``migration_history`` is not loaded again, so a
restart of the harness ``web`` service is a no-op apart from any new scripts.

Steps
-----
1. Build the schema (above).
2. Seed the system actor from ``backend/scripts/system_actor_seed.sql``
   (idempotent). The baseline carries no rows, and its ``migration_history``
   already names that script, so ``apply_sql_migrations`` does not run it; every
   automated status change writes the actor's id into a column with a foreign
   key to ``profiles``.
3. Seed the canonical subject catalogue (``seed_subjects``; idempotent).
4. Seed the canonical program catalogue (platform data).
5. Create/refresh the platform super-admin from env (bcrypt-hashed; never
   printed, never stored in plaintext).

Usage (inside the backend container):

    python manage.py harness_bootstrap
    HARNESS_SUPERADMIN_EMAIL=… HARNESS_SUPERADMIN_PASSWORD=… python manage.py harness_bootstrap
"""

from __future__ import annotations

import os
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from apps.common.local_database import require_local_database
from apps.common.sql_baseline import BaselineError, load_baseline, require_search_path

SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "scripts"


class Command(BaseCommand):
    help = "Bootstrap a fresh throwaway DB for the local V2 E2E harness (schema + subjects + super-admin)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--superadmin-email",
            default=os.environ.get("HARNESS_SUPERADMIN_EMAIL", "platform-admin@harness.beanola.local"),
        )
        parser.add_argument(
            "--superadmin-password",
            default=os.environ.get("HARNESS_SUPERADMIN_PASSWORD"),
            help="Plaintext password for the seeded platform super-admin (or set "
            "HARNESS_SUPERADMIN_PASSWORD). Hashed with bcrypt before storage.",
        )
        parser.add_argument("--skip-subjects", action="store_true", default=False)

    def handle(self, *args, **opts):
        # Allowlist, first: refuse anything that is not a Local_Database (task 6.6, R1.5).
        require_local_database("harness_bootstrap")

        password = opts.get("superadmin_password")
        if not password:
            raise CommandError(
                "A super-admin password is required: pass --superadmin-password or "
                "set HARNESS_SUPERADMIN_PASSWORD."
            )

        self.stdout.write(self.style.NOTICE("[1/5] build the schema: baseline, migrate, SQL scripts"))
        try:
            loaded = self._build_schema_from_sql()
        except BaselineError as exc:
            raise CommandError(str(exc)) from exc
        if loaded is None:
            self.stdout.write("      baseline already loaded (migration_history exists); not loaded again")
        else:
            self.stdout.write(f"      loaded the baseline: {loaded} statement(s)")

        self.stdout.write(self.style.NOTICE("[2/5] seed the system actor"))
        self._seed_system_actor()

        if not opts["skip_subjects"]:
            self.stdout.write(self.style.NOTICE("[3/5] seed canonical subjects"))
            call_command("seed_subjects", verbosity=0)
        else:
            self.stdout.write(self.style.NOTICE("[3/5] skipped subjects (--skip-subjects)"))

        # Canonical programs are platform catalogue definitions (Beanola's global
        # program list), not tenant data — the same class of platform bootstrap
        # data as subjects (R18.1). Seeding them lets the clean-database tenant
        # A/B launch journey (task 4.3, R4.7) assign real offerings via the API
        # WITHOUT any pre-linked tenant offering: the journey fetches these
        # canonical programs (never a hardcoded/seed-specific id) and creates a
        # fresh offering per tenant from the SAME canonical program (the
        # realistic "same program name across two schools" isolation case).
        self.stdout.write(self.style.NOTICE("[4/5] seed canonical programs (platform catalogue)"))
        seeded = self._seed_canonical_programs()
        self.stdout.write(f"      canonical programs present: {seeded}")

        self.stdout.write(self.style.NOTICE("[5/5] create/refresh platform super-admin"))
        email = opts["superadmin_email"]
        self._ensure_super_admin(email=email, password=password)

        self.stdout.write(self.style.SUCCESS(f"harness_bootstrap complete (super-admin: {email})"))

    def _seed_system_actor(self) -> None:
        """Run the repository's own idempotent system-actor seed (ON CONFLICT DO NOTHING)."""
        sql = (SCRIPTS_DIR / "system_actor_seed.sql").read_text(encoding="utf-8")
        with connection.cursor() as cursor:
            cursor.execute(sql)

    # ------------------------------------------------------------------
    # Canonical programs — platform catalogue bootstrap (task 4.3, R4.7)
    # ------------------------------------------------------------------
    def _seed_canonical_programs(self) -> int:
        """Idempotently ensure a small canonical-program catalogue exists.

        These are global Beanola program definitions (never tenant-scoped). The
        tenant A/B launch journey assigns offerings from them via the canonical
        `POST /catalog/programs/` write path. Idempotent: re-running the harness
        never duplicates a canonical program.
        """
        from django.utils import timezone

        from apps.catalog.models import CanonicalProgram

        now = timezone.now()
        catalogue = [
            {
                "code": "CANON-DRN",
                "name": "Diploma in Registered Nursing",
                "description": "Canonical program definition shared across schools.",
                "duration_months": 36,
                "regulatory_body": "NMCZ",
            },
            {
                "code": "CANON-CM",
                "name": "Diploma in Clinical Medicine",
                "description": "Canonical program definition shared across schools.",
                "duration_months": 36,
                "regulatory_body": "HPCZ",
            },
        ]
        for spec in catalogue:
            CanonicalProgram.objects.get_or_create(
                code=spec["code"],
                defaults={
                    "name": spec["name"],
                    "description": spec["description"],
                    "duration_months": spec["duration_months"],
                    "regulatory_body": spec["regulatory_body"],
                    "is_active": True,
                    "metadata": {},
                    "created_at": now,
                    "updated_at": now,
                },
            )
        return CanonicalProgram.objects.filter(is_active=True).count()

    # ------------------------------------------------------------------
    # Schema: the baseline plus the SQL scripts (Spec B task 6.6)
    # ------------------------------------------------------------------
    def _build_schema_from_sql(self) -> int | None:
        """Load the baseline into an empty database, then migrate and apply the scripts.

        Returns the number of baseline statements loaded, or ``None`` when the
        database already has ``migration_history`` (an earlier run loaded it).
        """
        with connection.cursor() as cursor:
            cursor.execute("SELECT to_regclass('public.migration_history') IS NOT NULL")
            already_loaded = bool(cursor.fetchone()[0])
        loaded = None
        if not already_loaded:
            loaded = load_baseline(connection)
            # The dump's preamble set search_path to '' for this session.
            connection.close()
        require_search_path(connection)
        call_command("migrate", "--noinput", verbosity=0)
        call_command("apply_sql_migrations", stdout=self.stdout)
        require_search_path(connection)
        return loaded

    # ------------------------------------------------------------------
    # Platform super-admin (the only platform bootstrap data — R18.1)
    # ------------------------------------------------------------------
    def _ensure_super_admin(self, *, email: str, password: str) -> None:
        from django.utils import timezone

        from apps.accounts.models import Profile
        from apps.accounts.services import hash_password

        now = timezone.now()
        prof = Profile.objects.filter(email__iexact=email).first()
        action = "updated" if prof else "created"
        if prof is None:
            prof = Profile(email=email, created_at=now)
        prof.role = "super_admin"
        prof.is_active = True
        prof.email_verified = True
        prof.first_name = prof.first_name or "Platform"
        prof.last_name = prof.last_name or "Admin"
        prof.full_name = f"{prof.first_name} {prof.last_name}"
        prof.password_hash = hash_password(password)
        prof.password_changed_at = now
        prof.updated_at = now
        prof.save()
        self.stdout.write(self.style.SUCCESS(f"      super-admin {action}: {email} (super_admin)"))

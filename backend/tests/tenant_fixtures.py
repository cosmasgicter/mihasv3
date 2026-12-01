"""Shared multi-tenant fixture factory for the Beanola admissions test suite.

Phase 0 scaffolding for spec ``multi-tenant-beanola-admissions`` (task 1.1).

This module builds a complete tenant object graph against the **test DB**:

    Institution
      └─ CanonicalProgram
           └─ Program (school offering, linked via canonical_program_id)
                └─ Intake
                     └─ ProgramIntake (availability / capacity / priority)
                          └─ Application (with all four canonical IDs)
      └─ Profile (school staff)
           └─ UserInstitutionMembership (institution scope)
           └─ AccessGrant (institution / offering / application scope)

It is intentionally framework-light so it can be imported directly
(``from tests.tenant_fixtures import build_tenant_world``) or consumed via the
pytest fixtures registered in ``backend/tests/conftest.py``
(``tenant_world`` / ``tenant_world_factory``).

The tables backing these models are ``managed = False`` (SQL-script schema in
production). The test session builds them the same way, from the verified
baseline and the SQL scripts (``tests/sql_test_database.py``, Spec B task 6.2),
before any of these helpers run, so callers only need the pytest-django ``db``
fixture (or ``@pytest.mark.django_db``).
"""

from __future__ import annotations

import json
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import Profile
from apps.applications.models import Application
from apps.catalog.models import (
    AccessGrant,
    CanonicalProgram,
    Institution,
    InstitutionDomain,
    Intake,
    Program,
    ProgramIntake,
    UserInstitutionMembership,
)


# ---------------------------------------------------------------------------
# Result container
# ---------------------------------------------------------------------------


@dataclass
class TenantWorld:
    """A fully-linked single-tenant object graph for isolation/assignment tests."""

    institution: Institution
    canonical_program: CanonicalProgram
    offering: Program
    intake: Intake
    program_intake: ProgramIntake
    student: Profile
    application: Application | None
    staff: Profile
    membership: UserInstitutionMembership
    access_grant: AccessGrant

    @property
    def institution_id(self) -> str:
        return str(self.institution.id)

    @property
    def offering_id(self) -> str:
        return str(self.offering.id)

    @property
    def canonical_program_id(self) -> str:
        return str(self.canonical_program.id)

    @property
    def intake_id(self) -> str:
        return str(self.intake.id)

    @property
    def application_id(self) -> str | None:
        return str(self.application.id) if self.application is not None else None


# ---------------------------------------------------------------------------
# Low-level builders (each persists one row)
# ---------------------------------------------------------------------------


def _suffix() -> str:
    return uuid.uuid4().hex[:8]


def build_profile(*, role: str = "student", suffix: str | None = None, **overrides: Any) -> Profile:
    """Persist a Profile row. ``role`` is ``student`` / ``admin`` / ``reviewer`` / ``super_admin``."""
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "email": f"{role}-{sfx}@example.com",
        "role": role,
        "first_name": role.title(),
        "last_name": f"User-{sfx}",
        "phone": "+260970000000",
        "nationality": "Zambian",
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Profile.objects.create(**defaults)


def build_institution(*, suffix: str | None = None, is_active: bool = True, **overrides: Any) -> Institution:
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": f"Test School {sfx}",
        "code": f"SCH-{sfx.upper()}",
        "full_name": f"Test School {sfx} of Health Sciences",
        "slug": f"test-school-{sfx}",
        "brand_name": f"Test School {sfx}",
        "primary_color": "#0F766E",
        "secondary_color": "#334155",
        "support_email": f"support-{sfx}@example.com",
        "admissions_email": f"admissions-{sfx}@example.com",
        "is_active": is_active,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Institution.objects.create(**defaults)


def build_institution_domain(
    *,
    institution: Institution,
    hostname: str | None = None,
    is_primary: bool = True,
    is_active: bool = True,
    **overrides: Any,
) -> InstitutionDomain:
    """Persist an ``institution_domains`` row (a white-label hostname).

    Used by the host-resolution exploration tests (P10) to wire an active or
    inactive white-label domain to an institution. ``hostname`` defaults to a
    fresh unique host so callers can build several without collisions; pass an
    explicit ``hostname`` (and a second row with the same value) to model the
    duplicate-active-hostname collision case.
    """
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "institution": institution,
        "hostname": hostname if hostname is not None else f"apply-{_suffix()}.example",
        "is_primary": is_primary,
        "is_active": is_active,
        "created_at": now,
    }
    defaults.update(overrides)
    return InstitutionDomain.objects.create(**defaults)


def build_canonical_program(*, suffix: str | None = None, is_active: bool = True, **overrides: Any) -> CanonicalProgram:
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": f"Diploma in Nursing {sfx}",
        "code": f"CANON-{sfx.upper()}",
        "description": "Canonical program definition shared across schools.",
        "duration_months": 36,
        "regulatory_body": "NMCZ",
        "is_active": is_active,
        "metadata": {},
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return CanonicalProgram.objects.create(**defaults)


def build_offering(
    *,
    institution: Institution,
    canonical_program: CanonicalProgram,
    suffix: str | None = None,
    is_active: bool = True,
    offering_status: str = "active",
    assignment_priority: int = 100,
    assignment_rules: dict[str, Any] | None = None,
    **overrides: Any,
) -> Program:
    """Persist a ``programs`` row (a school offering) linked to a canonical program."""
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": f"Offering {sfx}",
        "code": f"OFFER-{sfx.upper()}",
        "description": "School-specific offering of the canonical program.",
        "institution": institution,
        "canonical_program": canonical_program,
        "duration_months": 36,
        "application_fee": Decimal("153.00"),
        "requirements": {},
        "is_active": is_active,
        "offering_status": offering_status,
        "assignment_priority": assignment_priority,
        "assignment_rules": assignment_rules,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Program.objects.create(**defaults)


def build_intake(*, suffix: str | None = None, is_active: bool = True, max_capacity: int = 100, **overrides: Any) -> Intake:
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": f"Intake {sfx}",
        "year": now.year,
        "max_capacity": max_capacity,
        "current_enrollment": 0,
        "application_deadline": (now + timedelta(days=90)).date(),
        "is_active": is_active,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Intake.objects.create(**defaults)


def build_program_intake(
    *,
    offering: Program,
    intake: Intake,
    is_active: bool = True,
    max_capacity: int | None = 100,
    current_enrollment: int = 0,
    assignment_priority: int | None = None,
    residency_rules: dict[str, Any] | None = None,
    **overrides: Any,
) -> ProgramIntake:
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "program": offering,
        "intake": intake,
        "max_capacity": max_capacity,
        "current_enrollment": current_enrollment,
        "is_active": is_active,
        "assignment_priority": assignment_priority,
        "residency_rules": residency_rules,
        "created_at": now,
    }
    defaults.update(overrides)
    return ProgramIntake.objects.create(**defaults)


_CANONICAL_ASSIGNMENT_PAIRS = (
    ("institution_ref", "institution_ref_id"),
    ("canonical_program", "canonical_program_id"),
    ("program_offering", "program_offering_id"),
    ("intake_ref", "intake_ref_id"),
)


def _fully_assigned(fields: dict[str, Any]) -> bool:
    return all(
        fields.get(obj) is not None or fields.get(attr) is not None
        for obj, attr in _CANONICAL_ASSIGNMENT_PAIRS
    )


def record_assignment_exception(application: Application, reason_code: str | None = None) -> None:
    """Give a quarantined ``applications`` row its open ledger entry.

    The admissions-v2 task 3.2 invariants want an open
    ``canonical_assignment_exceptions`` row for every quarantined application
    (``quarantined_without_ledger`` must be 0). ``no_offering_match`` is what the
    remediation backfill records for a legacy row whose display strings match no
    offering. Idempotent.
    """
    from apps.common.canonical_assignment import NO_OFFERING_MATCH, removal_path_for

    code = reason_code or NO_OFFERING_MATCH
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO canonical_assignment_exceptions "
            "(application_id, reason_code, details, removal_path) "
            "VALUES (%s, %s, %s::jsonb, %s) "
            "ON CONFLICT (application_id, reason_code) DO NOTHING",
            [str(application.id), code, json.dumps({"source": "test fixture"}), removal_path_for(code)],
        )


def create_legacy_application(**fields: Any) -> Application:
    """``Application.objects.create`` for a row that may lack canonical ids, in a state the real schema allows.

    Since admissions-v2 task 3.2 the schema refuses a non-draft application
    that lacks any of its four canonical ids unless the row is quarantined
    (``chk_applications_canonical_assignment``). Every such row in a real
    database is quarantined, with an open ledger entry, so this builder creates
    it that way. A draft, or a fully assigned row, is created as given (Spec B
    task 6.5). Product code reads the flag only where the CHECK does: the
    assignment gate (``readiness_service.evaluate_assignment``) treats a
    quarantined row as assigned and draft expiry (``_cannot_expire``) treats a
    quarantined draft as expirable, so such a row behaves there as it does in a
    real database.
    """
    if fields.get("status", "draft") != "draft" and not _fully_assigned(fields):
        fields.setdefault("assignment_quarantined", True)
    application = Application.objects.create(**fields)
    if application.assignment_quarantined:
        record_assignment_exception(application)
    if fields.get("status") == "submitted" and "submitted_at" in fields:
        # The real schema's INSERT trigger sets submitted_at = now() on a
        # submitted row; put back the moment the fixture asked for.
        with user_triggers_disabled():
            Application.objects.filter(pk=application.pk).update(submitted_at=fields["submitted_at"])
        application.submitted_at = fields["submitted_at"]
    return application


def quarantine_unassigned(application: Application, **changes: Any) -> Application:
    """Apply ``changes`` that leave a non-draft row without a canonical id, quarantining it as the real schema requires.

    For a fixture that turns an assigned row into a legacy one (for example
    ``intake_ref=None``) or moves a legacy draft out of ``draft``. One UPDATE,
    so the CHECK sees the flag and the change together; then the ledger entry.
    """
    Application.objects.filter(pk=application.pk).update(assignment_quarantined=True, **changes)
    record_assignment_exception(application)
    application.refresh_from_db()
    return application


def canonical_assignment(*, suffix: str | None = None) -> dict[str, Any]:
    """A fresh school, canonical program, offering and intake, as ``Application`` keyword arguments.

    For a fixture whose application stands for an ordinary row: since the
    canonical routing every application is created with its four canonical ids,
    and the real schema needs them before the row may leave ``draft``.
    """
    sfx = suffix or _suffix()
    institution = build_institution(suffix=sfx)
    canonical = build_canonical_program(suffix=sfx)
    offering = build_offering(institution=institution, canonical_program=canonical, suffix=sfx)
    intake = build_intake(suffix=sfx)
    return {
        "institution_ref": institution,
        "canonical_program": canonical,
        "program_offering": offering,
        "intake_ref": intake,
    }


@contextmanager
def user_triggers_disabled():
    """Run a fixture step with the user triggers off, then turn them back on.

    The real schema carries BEFORE triggers that overwrite timestamps: every
    UPDATE of ``applications`` and ``payments`` sets ``updated_at = now()``, and
    inserting or moving a row into ``submitted`` sets ``submitted_at = now()``.
    A fixture that stands for an older row (submitted 30 days ago and not
    touched since) writes those values here. Setup only: the code under test
    runs with the triggers on.

    ``session_replication_role = replica`` skips the user triggers for this
    session and takes no table lock, so tests that write from other connections
    are not blocked. It also skips foreign-key checks, so write only timestamps
    and statuses inside the block. It needs a superuser, which every local and
    CI test database has.
    """
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL session_replication_role = replica")
        yield
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL session_replication_role = origin")


def build_application(
    *,
    student: Profile,
    institution: Institution,
    canonical_program: CanonicalProgram,
    offering: Program,
    intake: Intake,
    suffix: str | None = None,
    status: str = "draft",
    with_canonical_ids: bool = True,
    **overrides: Any,
) -> Application:
    """Persist an ``applications`` row.

    When ``with_canonical_ids`` is True (the default), the four canonical FK
    columns are populated; the legacy string snapshots are always written so
    legacy-fallback read paths can be exercised too. Set
    ``with_canonical_ids=False`` to model a pre-migration legacy row; a non-draft
    one is quarantined with its ledger entry (``create_legacy_application``).
    """
    sfx = suffix or _suffix()
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "application_number": f"APP-{now.strftime('%Y%m%d')}-{sfx.upper()}",
        "public_tracking_code": f"TRK-{uuid.uuid4().hex[:12].upper()}",
        "user": student,
        "full_name": f"Applicant {sfx}",
        "nrc_number": "123456/78/9",
        "passport_number": "",
        "date_of_birth": date(2000, 1, 1),
        "sex": "Female",
        "phone": "+260970000001",
        "email": f"applicant-{sfx}@example.com",
        "residence_town": "Lusaka",
        "nationality": "Zambian",
        "country": "Zambia",
        # Legacy string snapshots (immutable display fields).
        "program": canonical_program.name,
        "intake": intake.name,
        "institution": institution.name,
        "status": status,
        "version": 1,
        "created_at": now,
        "updated_at": now,
    }
    if with_canonical_ids:
        defaults.update(
            {
                "institution_ref": institution,
                "canonical_program": canonical_program,
                "program_offering": offering,
                "intake_ref": intake,
            }
        )
    defaults.update(overrides)
    # A row missing a canonical id (a legacy row, or an override that clears one)
    # is quarantined when it is not a draft, as the real schema requires.
    return create_legacy_application(**defaults)


def grant_tenant_permissions(world, permissions) -> Profile:
    """Give ``world``'s staff actor the named mutation/export grants.

    ``build_tenant_world`` creates its staff with ``permissions: []``, which is
    the platform's **read-default** bundle: ``AdminCapabilityService`` layers a
    mutation capability on only when the membership/grant ``permissions`` names
    it ("read by default, mutate only when granted" — ``services.py``
    ``_DEFAULT_TENANT_READ_CAPABILITIES`` / ``_GRANTED_MUTATION_CAPABILITIES``).
    A test whose subject is a *command* or an *export* therefore has to say
    which grant its actor holds, exactly as ``test_review_workspace_9_4.py::_grant``
    does; otherwise the actor is refused before the subject is reached.

    ``permissions`` are the serializer allow-list values
    (``catalog/admin_serializers.GRANT_PERMISSION_ALLOWLIST``): ``view``,
    ``review``, ``manage``, ``verify_documents``, ``verify_payments``, ``export``.
    """
    allowed = {"view", "review", "manage", "verify_documents", "verify_payments", "export"}
    unknown = sorted(set(permissions) - allowed)
    assert not unknown, f"not grant permissions the platform issues: {unknown}"
    for membership in world.staff.userinstitutionmembership_set.all():
        membership.permissions = list(permissions)
        membership.save(update_fields=["permissions"])
    return world.staff


def build_membership(
    *,
    user: Profile,
    institution: Institution,
    role: str = "admin",
    is_active: bool = True,
    **overrides: Any,
) -> UserInstitutionMembership:
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user": user,
        "institution": institution,
        "role": role,
        "permissions": [],
        "is_active": is_active,
        "created_at": now,
    }
    defaults.update(overrides)
    return UserInstitutionMembership.objects.create(**defaults)


def build_access_grant(
    *,
    user: Profile,
    scope_type: str = "institution",
    institution: Institution | None = None,
    program: Program | None = None,
    application_id: str | uuid.UUID | None = None,
    expires_at: Any = None,
    is_active: bool = True,
    **overrides: Any,
) -> AccessGrant:
    """Persist an ``access_grants`` row.

    ``scope_type`` is one of ``institution`` / ``program_offering`` /
    ``application`` — the canonical vocabulary enforced by
    ``AdminAccessGrantSerializer.VALID_GRANT_SCOPE_TYPES`` and the task-3.3
    ``chk_access_grants_scope_target`` check constraint. The legacy shorthand
    ``"offering"`` is accepted and normalised to ``"program_offering"`` so
    existing callers keep working while every persisted row satisfies the
    check constraint (the runtime ``AccessScopeService`` keys off the populated
    target column, not the scope string, so this is behaviour-preserving).
    Only the column matching the scope is set unless explicitly overridden.
    """
    # Normalise the legacy ``offering`` alias to the canonical scope value so
    # the persisted row satisfies chk_access_grants_scope_target (R6.7, DATA-06).
    if scope_type == "offering":
        scope_type = "program_offering"
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "user": user,
        "scope_type": scope_type,
        "institution": institution if scope_type == "institution" else overrides.pop("institution_override", None),
        "program": program if scope_type == "program_offering" else None,
        "application_id": application_id if scope_type == "application" else None,
        "permissions": [],
        "expires_at": expires_at,
        "is_active": is_active,
        "created_at": now,
    }
    # Allow explicit institution attachment for offering/application grants
    # only when the caller passes it directly via overrides.
    defaults.update(overrides)
    return AccessGrant.objects.create(**defaults)


# ---------------------------------------------------------------------------
# High-level factory
# ---------------------------------------------------------------------------


def build_tenant_world(
    *,
    suffix: str | None = None,
    is_active: bool = True,
    offering_status: str = "active",
    assignment_priority: int = 100,
    program_intake_priority: int | None = None,
    residency_rules: dict[str, Any] | None = None,
    assignment_rules: dict[str, Any] | None = None,
    max_capacity: int | None = 100,
    current_enrollment: int = 0,
    with_application: bool = True,
    application_status: str = "draft",
    with_canonical_ids: bool = True,
    staff_role: str = "admin",
    grant_scope: str = "institution",
    grant_expires_at: Any = None,
    canonical_program: CanonicalProgram | None = None,
) -> TenantWorld:
    """Build and persist a complete single-tenant object graph.

    Pass an existing ``canonical_program`` to model two schools offering the
    *same* canonical program (used by duplicate-by-canonical and cross-tenant
    isolation tests). All other rows are created fresh per call so worlds are
    independent by default.
    """
    sfx = suffix or _suffix()

    institution = build_institution(suffix=sfx, is_active=is_active)
    canonical = canonical_program or build_canonical_program(suffix=sfx, is_active=is_active)
    offering = build_offering(
        institution=institution,
        canonical_program=canonical,
        suffix=sfx,
        is_active=is_active,
        offering_status=offering_status,
        assignment_priority=assignment_priority,
        assignment_rules=assignment_rules,
    )
    intake = build_intake(suffix=sfx, is_active=is_active, max_capacity=max_capacity or 100)
    program_intake = build_program_intake(
        offering=offering,
        intake=intake,
        is_active=is_active,
        max_capacity=max_capacity,
        current_enrollment=current_enrollment,
        assignment_priority=program_intake_priority,
        residency_rules=residency_rules,
    )

    student = build_profile(role="student", suffix=f"stu-{sfx}")
    application = None
    if with_application:
        application = build_application(
            student=student,
            institution=institution,
            canonical_program=canonical,
            offering=offering,
            intake=intake,
            suffix=sfx,
            status=application_status,
            with_canonical_ids=with_canonical_ids,
        )

    staff = build_profile(role=staff_role, suffix=f"staff-{sfx}")
    membership = build_membership(user=staff, institution=institution, role=staff_role)

    grant_kwargs: dict[str, Any] = {"user": staff, "scope_type": grant_scope, "expires_at": grant_expires_at}
    if grant_scope == "institution":
        grant_kwargs["institution"] = institution
    elif grant_scope == "offering":
        grant_kwargs["program"] = offering
    elif grant_scope == "application" and application is not None:
        grant_kwargs["application_id"] = application.id
    access_grant = build_access_grant(**grant_kwargs)

    return TenantWorld(
        institution=institution,
        canonical_program=canonical,
        offering=offering,
        intake=intake,
        program_intake=program_intake,
        student=student,
        application=application,
        staff=staff,
        membership=membership,
        access_grant=access_grant,
    )


def build_two_tenant_worlds(**kwargs: Any) -> tuple[TenantWorld, TenantWorld]:
    """Build two independent tenant worlds that share one canonical program.

    Useful for cross-tenant isolation (P6/P9) and duplicate-by-canonical
    (P11) exploration: both schools offer the same canonical program, but
    staff/memberships/applications belong to different institutions.
    """
    shared_canonical = build_canonical_program()
    world_a = build_tenant_world(canonical_program=shared_canonical, **kwargs)
    world_b = build_tenant_world(canonical_program=shared_canonical, **kwargs)
    return world_a, world_b


# ---------------------------------------------------------------------------
# Multi-offering assignment scenarios (P1/P2 — task 1.3)
# ---------------------------------------------------------------------------


@dataclass
class AssignmentCandidate:
    """One offering + its program-intake link for a shared canonical program + intake."""

    offering: Program
    program_intake: ProgramIntake

    @property
    def offering_priority(self) -> int | None:
        return self.offering.assignment_priority

    @property
    def program_intake_priority(self) -> int | None:
        return self.program_intake.assignment_priority


@dataclass
class AssignmentScenario:
    """A canonical program + intake offered by several candidate offerings.

    Used by the P1/P2 assignment exploration tests: every candidate competes
    for the same ``(canonical_program, intake)`` so ``OfferingAssignmentService``
    must pick exactly one deterministically.
    """

    institution: Institution
    canonical_program: CanonicalProgram
    intake: Intake
    candidates: list[AssignmentCandidate]

    @property
    def canonical_program_id(self) -> str:
        return str(self.canonical_program.id)

    @property
    def intake_id(self) -> str:
        return str(self.intake.id)

    @property
    def institution_id(self) -> str:
        return str(self.institution.id)

    @property
    def offerings(self) -> list[Program]:
        return [c.offering for c in self.candidates]


@dataclass
class CandidateSpec:
    """Declarative spec for one candidate offering in an assignment scenario.

    ``offering_priority`` maps to ``programs.assignment_priority`` and
    ``program_intake_priority`` maps to ``program_intakes.assignment_priority``
    (``None`` models a legacy-null priority). ``code`` lets a test pin the
    deterministic tie-break key explicitly.
    """

    offering_priority: int | None = 100
    program_intake_priority: int | None = None
    code: str | None = None
    offering_status: str = "active"
    is_active: bool = True
    assignment_rules: dict[str, Any] | None = None
    residency_rules: dict[str, Any] | None = None
    max_capacity: int | None = 100
    current_enrollment: int = 0
    program_intake_is_active: bool = True


def build_assignment_scenario(
    specs: list[CandidateSpec],
    *,
    suffix: str | None = None,
    institution: Institution | None = None,
    canonical_program: CanonicalProgram | None = None,
    intake: Intake | None = None,
    intake_max_capacity: int = 1000,
) -> AssignmentScenario:
    """Build N candidate offerings for one shared canonical program + intake.

    Each :class:`CandidateSpec` becomes one ``programs`` row (offering) plus a
    ``program_intakes`` row linking it to the single shared intake, with the
    requested offering / program-intake priorities, rules, status, and
    capacity. All candidates belong to ``institution`` (created if omitted) so
    they genuinely compete for the same assignment.
    """
    sfx = suffix or _suffix()
    inst = institution or build_institution(suffix=sfx)
    canonical = canonical_program or build_canonical_program(suffix=sfx)
    shared_intake = intake or build_intake(suffix=sfx, max_capacity=intake_max_capacity)

    candidates: list[AssignmentCandidate] = []
    for index, spec in enumerate(specs):
        candidate_sfx = f"{sfx}-{index:02d}"
        offering_kwargs: dict[str, Any] = {
            "institution": inst,
            "canonical_program": canonical,
            "suffix": candidate_sfx,
            "is_active": spec.is_active,
            "offering_status": spec.offering_status,
            "assignment_priority": spec.offering_priority,
            "assignment_rules": spec.assignment_rules,
        }
        if spec.code is not None:
            offering_kwargs["code"] = spec.code
        offering = build_offering(**offering_kwargs)
        program_intake = build_program_intake(
            offering=offering,
            intake=shared_intake,
            is_active=spec.program_intake_is_active,
            max_capacity=spec.max_capacity,
            current_enrollment=spec.current_enrollment,
            assignment_priority=spec.program_intake_priority,
            residency_rules=spec.residency_rules,
        )
        candidates.append(AssignmentCandidate(offering=offering, program_intake=program_intake))

    return AssignmentScenario(
        institution=inst,
        canonical_program=canonical,
        intake=shared_intake,
        candidates=candidates,
    )


@dataclass
class WhiteLabelScenario:
    """Several institutions each offering the *same* canonical program + intake.

    Models the white-label assignment case (R2.2): a single canonical program +
    intake is offered by ≥2 distinct institutions, each with one or more
    candidate offerings. ``OfferingAssignmentService.assign(institution_id=...)``
    must restrict candidates to exactly that institution and never fall back to
    another institution's offerings.
    """

    canonical_program: CanonicalProgram
    intake: Intake
    scenarios: list[AssignmentScenario]

    @property
    def canonical_program_id(self) -> str:
        return str(self.canonical_program.id)

    @property
    def intake_id(self) -> str:
        return str(self.intake.id)

    @property
    def institutions(self) -> list[Institution]:
        return [s.institution for s in self.scenarios]

    @property
    def all_candidates(self) -> list[AssignmentCandidate]:
        return [c for s in self.scenarios for c in s.candidates]


def build_white_label_scenario(
    per_institution_specs: list[list[CandidateSpec]],
    *,
    suffix: str | None = None,
    intake_max_capacity: int = 10_000,
) -> WhiteLabelScenario:
    """Build N institutions sharing one canonical program + intake.

    ``per_institution_specs`` is a list of :class:`CandidateSpec` lists — one
    list per institution. Every institution is created fresh (distinct
    ``institutions.id``) but all candidates link to the **same** canonical
    program and intake so they genuinely compete for the same assignment, with
    the white-label ``institution_id`` filter as the only discriminator.
    """
    sfx = suffix or _suffix()
    canonical = build_canonical_program(suffix=sfx)
    intake = build_intake(suffix=sfx, max_capacity=intake_max_capacity)
    scenarios: list[AssignmentScenario] = []
    for index, specs in enumerate(per_institution_specs):
        scenarios.append(
            build_assignment_scenario(
                specs,
                suffix=f"{sfx}-wl{index:02d}",
                canonical_program=canonical,
                intake=intake,
            )
        )
    return WhiteLabelScenario(
        canonical_program=canonical,
        intake=intake,
        scenarios=scenarios,
    )


# ---------------------------------------------------------------------------
# Access-scope helpers (P6 / P7 / P8 — task 1.5)
# ---------------------------------------------------------------------------

# Imported lazily-friendly: Payment / ApplicationDocument live in the documents
# app. They are imported at module level here because tenant_fixtures is only
# ever imported inside a configured-Django test process.
from apps.documents.models import ApplicationDocument, ApplicationGrade, Payment  # noqa: E402
from apps.catalog.models import CourseRequirement, Subject  # noqa: E402


# ---------------------------------------------------------------------------
# Canonical grade helpers (admissions-v2 task 6.5 / R11.5, STU-11)
# ---------------------------------------------------------------------------

#: Default canonical Grade 12 subject names used when seeding persisted grades.
DEFAULT_GRADE_SUBJECT_NAMES: tuple[str, ...] = (
    "English Language",
    "Mathematics",
    "Biology",
    "Chemistry",
    "Physics",
)


def build_subject(*, name: str | None = None, suffix: str | None = None, is_active: bool = True, **overrides: Any) -> Subject:
    """Persist one canonical ``subjects`` row, or reuse the catalogue row with that code.

    The real schema seeds the canonical ECZ catalogue
    (``backend/scripts/2026_07_25_01_canonical_subject_catalog.sql``) and
    ``subjects.code`` is unique. A test that names a catalogue code (``MATH``,
    ``BIO``, ...) gets that row, with the fields the test passed applied inside
    its own transaction; any other code creates a row as before (Spec B task 6.5).
    """
    sfx = suffix or _suffix()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": name or f"Subject {sfx}",
        "code": f"SUB-{sfx.upper()}",
        "category": "core",
        "is_core": True,
        "is_active": is_active,
        "curriculum_type": "ecz",
        "created_at": timezone.now(),
    }
    defaults.update(overrides)
    existing = Subject.objects.filter(code=defaults["code"]).first()
    if existing is None:
        return Subject.objects.create(**defaults)
    requested = {"is_active": is_active, **overrides}
    if name is not None:
        requested["name"] = name
    requested.pop("code", None)
    requested.pop("id", None)
    for field, value in requested.items():
        setattr(existing, field, value)
    if requested:
        existing.save(update_fields=list(requested))
    return existing


def build_grades(
    *,
    application: Application,
    count: int = 5,
    grade: int = 2,
    subjects: list[Subject] | None = None,
    is_active: bool = True,
) -> list[ApplicationGrade]:
    """Persist ``count`` unique canonical ``application_grades`` rows.

    Admissions-v2 task 6.5 (R11.5, STU-11): server readiness and submission count
    only **persisted** grades whose ``subject_id`` resolves to an active canonical
    ``Subject``, so a submittable application fixture must seed real subject rows.

    Pass ``is_active=False`` to seed grades against a subject that no longer
    resolves (the "unresolved subject never counts as complete" case).
    """
    rows = subjects or [
        build_subject(
            name=f"{DEFAULT_GRADE_SUBJECT_NAMES[index % len(DEFAULT_GRADE_SUBJECT_NAMES)]} {_suffix()}",
            is_active=is_active,
        )
        for index in range(count)
    ]
    now = timezone.now()
    return [
        ApplicationGrade.objects.create(
            id=uuid.uuid4(),
            application=application,
            subject=subject,
            grade=grade,
            created_at=now,
        )
        for subject in rows[:count]
    ]


def build_course_requirement(
    *,
    offering: Program,
    subject: Subject,
    minimum_grade: int = 5,
    is_mandatory: bool = True,
    **overrides: Any,
) -> CourseRequirement:
    """Persist one ``course_requirements`` row for an offering (eligibility rule)."""
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "program": offering,
        "subject": subject,
        "minimum_grade": minimum_grade,
        "is_mandatory": is_mandatory,
        "weight": Decimal("1.00"),
        "requirement_type": "subject",
        "created_at": timezone.now(),
    }
    defaults.update(overrides)
    return CourseRequirement.objects.create(**defaults)


def build_payment(
    *,
    application: Application,
    user: Profile | None = None,
    amount: Decimal | str = Decimal("153.00"),
    status: str = "successful",
    **overrides: Any,
) -> Payment:
    """Persist a ``payments`` row for an application.

    Used by the cross-tenant isolation tests (P6) to prove
    ``AccessScopeService.filter_payments`` never leaks another school's
    payment. ``user`` defaults to the application's owner.
    """
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "application": application,
        "user": user or application.user,
        "amount": Decimal(amount) if not isinstance(amount, Decimal) else amount,
        "currency": "ZMW",
        "status": status,
        "metadata": {},
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return Payment.objects.create(**defaults)


def build_document(
    *,
    application: Application,
    document_type: str = "nrc",
    document_name: str | None = None,
    **overrides: Any,
) -> ApplicationDocument:
    """Persist an ``application_documents`` row for an application.

    Used by the cross-tenant isolation tests (P6) to prove
    ``AccessScopeService.filter_documents`` never leaks another school's
    document.
    """
    now = timezone.now()
    defaults: dict[str, Any] = {
        "id": uuid.uuid4(),
        "application": application,
        "document_type": document_type,
        "document_name": document_name or f"{document_type}-{_suffix()}.pdf",
        "verification_status": "pending",
        "uploaded_at": now,
        "created_at": now,
        "updated_at": now,
    }
    defaults.update(overrides)
    return ApplicationDocument.objects.create(**defaults)


def build_offering_with_application(
    *,
    institution: Institution,
    canonical_program: CanonicalProgram,
    intake: Intake,
    student: Profile,
    suffix: str | None = None,
    offering_status: str = "active",
    assignment_priority: int = 100,
    application_status: str = "draft",
) -> tuple[Program, Application]:
    """Build one extra offering (+ program-intake + application) inside an
    existing institution.

    Reused by the grant-width tests (P8) to populate a single institution with
    several offerings/applications so we can prove that an offering- or
    application-scoped grant never widens to the rest of the institution.
    """
    sfx = suffix or _suffix()
    offering = build_offering(
        institution=institution,
        canonical_program=canonical_program,
        suffix=sfx,
        offering_status=offering_status,
        assignment_priority=assignment_priority,
    )
    build_program_intake(offering=offering, intake=intake)
    application = build_application(
        student=student,
        institution=institution,
        canonical_program=canonical_program,
        offering=offering,
        intake=intake,
        suffix=sfx,
        status=application_status,
    )
    return offering, application


def attach_scope(
    staff: Profile,
    world: "TenantWorld",
    kind: str,
    *,
    expires_at: Any = None,
):
    """Attach exactly one scope of ``kind`` to ``staff`` targeting ``world``.

    ``kind`` is one of:

    - ``"membership"`` — an active ``UserInstitutionMembership`` to the world's
      institution.
    - ``"institution_grant"`` — an institution-scoped ``AccessGrant``.
    - ``"offering_grant"`` — an offering-scoped ``AccessGrant`` to the world's
      single offering.
    - ``"application_grant"`` — an application-scoped ``AccessGrant`` to the
      world's application.

    Returns the created membership/grant row. ``expires_at`` only applies to
    grant kinds (memberships have no expiry column in this model).
    """
    if kind == "membership":
        return build_membership(
            user=staff, institution=world.institution, role=getattr(staff, "role", "admin")
        )
    if kind == "institution_grant":
        return build_access_grant(
            user=staff,
            scope_type="institution",
            institution=world.institution,
            expires_at=expires_at,
        )
    if kind == "offering_grant":
        return build_access_grant(
            user=staff,
            scope_type="program_offering",
            program=world.offering,
            expires_at=expires_at,
        )
    if kind == "application_grant":
        if world.application is None:
            raise ValueError("world has no application to grant access to")
        return build_access_grant(
            user=staff,
            scope_type="application",
            application_id=world.application.id,
            expires_at=expires_at,
        )
    raise ValueError(f"unknown scope kind: {kind!r}")


def build_tenant_worlds(
    count: int,
    *,
    share_canonical: bool = True,
    **kwargs: Any,
) -> list["TenantWorld"]:
    """Build ``count`` independent tenant worlds (distinct institutions).

    When ``share_canonical`` is True (the default) every world offers the same
    canonical program (the realistic multi-school case used by cross-tenant
    isolation tests); the institutions, offerings, intakes, applications, and
    staff are always distinct. Returns a list of :class:`TenantWorld`.
    """
    shared = build_canonical_program() if share_canonical else None
    worlds: list[TenantWorld] = []
    for _ in range(count):
        worlds.append(build_tenant_world(canonical_program=shared, **kwargs))
    return worlds

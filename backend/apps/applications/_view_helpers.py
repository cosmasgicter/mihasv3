"""Shared helpers for application views.

Extracted during the views module split (production-readiness-hardening, task 9.1).
"""

import hashlib
import logging
import uuid

from django.db.models import (
    Case,
    F,
    IntegerField,
    Prefetch,
    Q,
    QuerySet,
    Value,
    When,
    Window,
)
from django.db.models.functions import Coalesce, RowNumber
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.applications.models import Application
from apps.applications.serializers import (
    ApplicationDraftSerializer,
    ApplicationGradeSerializer,
    ApplicationInterviewSerializer,
    ApplicationListSerializer,
    ApplicationSerializer,
    ApplicationTrackingSerializer,
)
from apps.common.openapi_helpers import (
    ErrorResponseSerializer,
    MessageSerializer,
    StatusTransitionSerializer,
    UpdatedCountSerializer,
    envelope_serializer,
    paginated_serializer,
)
from apps.documents.models import Payment
from apps.documents.payment_constants import COMPLETED_PAYMENT_STATUSES
from apps.documents.serializers import DocumentSerializer

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Scope helpers (R5.2 / R5.9)
# ---------------------------------------------------------------------------


def _staff_can_access_application(request, application) -> bool:
    """Return True when a staff caller is in scope for ``application`` (R5.2).

    Mirrors the 404-mask pattern used by ``ApplicationDetailView`` and
    ``_get_authorized_application``: a super-admin always passes; any other
    caller must have the application present in their
    ``AccessScopeService.filter_applications`` set. This is the canonical-ID
    scope check (never ``Legacy_String_Fields``) used by staff-gated
    object endpoints that previously authorized on ``role`` alone (GAP-2, 4,
    5, 6, 7, 8). Out-of-scope callers are masked as a genuine not-found by the
    caller, so existence cannot be inferred (R5.4, R16.4).
    """
    from apps.catalog.services import AccessScopeService

    scoped = AccessScopeService().filter_applications(
        Application.objects.filter(pk=application.pk),
        request.user,
    )
    return scoped.exists()


# ---------------------------------------------------------------------------
# QuerySet helpers
# ---------------------------------------------------------------------------


def _with_payment_summary(queryset):
    """Prefetch the latest (and latest verified) payment per application.

    Replaces the seven correlated per-row payment ``Subquery`` annotations
    (R3.1) with a single window-function-bounded ``Prefetch`` of
    ``payment_set`` (R3.2). The bounded queryset keeps, per application, the
    most-recent payment row
    (``ROW_NUMBER() OVER (PARTITION BY application_id ORDER BY -updated_at,
    -created_at)`` rank 1) and the most-recent *verified* payment row, so the
    serializer derives the payment summary in Python from the prefetched rows
    (``ApplicationPaymentSummaryMixin._get_payment_summary``). The query count
    therefore does not grow with the page size (R3.4): one extra query for the
    whole page instead of seven correlated subqueries per row.

    Verified states (``verified``, ``paid``, ``successful``, ``force_approved``)
    are treated as the same verified value via ``COMPLETED_PAYMENT_STATUSES``;
    ``deferred`` is kept distinct (R3.3). No ``payment_summary_*`` annotations
    are emitted any more.
    """

    if not isinstance(queryset, QuerySet):
        return queryset

    verified_recency = Coalesce("verified_at", "updated_at", "created_at")

    # ROW_NUMBER() partitioned per application: rank 1 is the latest payment by
    # (-updated_at, -created_at), matching the previous Subquery ordering.
    bounded_payments = (
        Payment.objects.alias(
            _latest_rank=Window(
                expression=RowNumber(),
                partition_by=[F("application_id")],
                order_by=[F("updated_at").desc(), F("created_at").desc()],
            ),
            # Verified rows first (Case=0), then by paid recency, so rank 1 is
            # the latest verified payment whenever one exists for the
            # application.
            _verified_rank=Window(
                expression=RowNumber(),
                partition_by=[F("application_id")],
                order_by=[
                    Case(
                        When(status__in=COMPLETED_PAYMENT_STATUSES, then=Value(0)),
                        default=Value(1),
                        output_field=IntegerField(),
                    ).asc(),
                    verified_recency.desc(),
                ],
            ),
        )
        .filter(
            Q(_latest_rank=1)
            | (Q(_verified_rank=1) & Q(status__in=COMPLETED_PAYMENT_STATUSES))
        )
    )

    return queryset.prefetch_related(
        Prefetch("payment_set", queryset=bounded_payments)
    )


# ---------------------------------------------------------------------------
# Identifier generation
# ---------------------------------------------------------------------------

#: Platform-level, brand-neutral institution code used when no school
#: institution can be resolved for an identifier (R9.4). Beanola owns this
#: prefix; it never implies a specific school identity. Unknown/unassigned
#: institutions get ``BNL...`` identifiers rather than silently inheriting a
#: school brand.
PLATFORM_INSTITUTION_CODE = 'BNL'

#: Legacy single-tenant default. Retained ONLY for the explicitly named,
#: tested legacy resolution path (``_resolve_institution_code_legacy``) so
#: historical single-tenant call sites can be migrated deliberately. The
#: default multi-tenant path (``_resolve_institution_code``) never emits this.
_LEGACY_INSTITUTION_CODE = 'MIHAS'


def _match_institution_code(institution_name: str) -> str | None:
    """Return the resolved institution code, or ``None`` when unresolvable.

    Matches by code first, then exact name, then partial name. Treats a NULL
    ``is_active`` as active so a tenant institution row created without an
    explicit ``is_active`` (the column is nullable) still resolves instead of
    falling through to the platform/legacy fallback — the bug that produced
    ``MIHAS...`` application numbers on KATC applications.
    """
    from django.db.models import Q

    from apps.catalog.models import Institution

    if not institution_name:
        return None

    active = Q(is_active=True) | Q(is_active__isnull=True)
    candidate = institution_name.strip()
    if not candidate:
        return None

    # 1. Exact code match (caller may pass "KATC" directly).
    inst = Institution.objects.filter(active, code__iexact=candidate).first()
    if inst:
        return inst.code.upper()
    # 2. Exact name match ("Kalulushi Training Centre").
    inst = Institution.objects.filter(active, name__iexact=candidate).first()
    if inst:
        return inst.code.upper()
    # 3. Partial name match.
    inst = Institution.objects.filter(active, name__icontains=candidate).first()
    if inst:
        return inst.code.upper()
    return None


def _resolve_institution_code(institution_name: str) -> str:
    """Resolve an institution name (or code) to its short code (e.g. KATC).

    Returns the *assigned* institution's code whenever one resolves (R9.3).
    For a genuinely missing or unresolvable institution it returns the
    Beanola platform-level code ``BNL`` (R9.4) — it NEVER silently defaults to
    a school brand such as ``MIHAS``. The brand-specific legacy default lives
    behind :func:`_resolve_institution_code_legacy`.
    """
    code = _match_institution_code(institution_name)
    if code:
        return code
    return PLATFORM_INSTITUTION_CODE


def _resolve_institution_code_legacy(institution_name: str) -> str:
    """Legacy single-tenant resolver — falls back to ``MIHAS``.

    Behaviour-preserving copy of the pre-multi-tenant resolver: resolves the
    assigned institution if possible, otherwise returns the legacy ``MIHAS``
    code. This path is **opt-in only** and exists so historical single-tenant
    callers can be migrated deliberately; the brand drift guard allowlists it
    explicitly. New/default flows must use :func:`_resolve_institution_code`,
    which falls back to the brand-neutral platform code instead.
    """
    code = _match_institution_code(institution_name)
    if code:
        return code
    return _LEGACY_INSTITUTION_CODE


def _generate_application_number(institution_name: str = '') -> str:
    """Generate application number: {CODE}{YEAR}{SEQUENCE}.

    Format: MIHAS202500001, KATC202500002, etc.

    Uses a per-(institution_code, year) Postgres sequence via the SQL helper
    function ``next_application_number(p_code, p_year)`` defined in
    ``backend/scripts/application_number_sequences.sql``. Sequences are
    atomic - the previous count+attempt loop with random-hex fallback is
    eliminated.

    Falls back to the legacy count+attempt path only if the SQL function is
    not available (for example in unit tests against SQLite where the helper
    function does not exist). The fallback preserves the public API.
    """
    code = _resolve_institution_code(institution_name)
    year = timezone.now().year
    prefix = f"{code}{year}"

    # Preferred path: per-sequence atomic generation.
    try:
        from django.db import connection, transaction

        # Wrap in a savepoint so that if the SQL function is missing (older
        # schema / freshly-built test DB without the script applied), the
        # failed statement rolls back cleanly instead of poisoning the outer
        # transaction (Postgres aborts the whole transaction on error, which
        # would otherwise break the legacy count+attempt fallback below).
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT next_application_number(%s, %s)", [code, year]
                )
                result = cursor.fetchone()
                if result and result[0]:
                    return result[0]
    except Exception:
        # If the SQL function is missing (older schema, SQLite tests, etc.)
        # fall through to the legacy implementation. The legacy path is racy
        # under burst load but preserves the format in steady state.
        logger.warning(
            "next_application_number SQL helper unavailable, "
            "falling back to count+attempt for code=%s year=%s",
            code,
            year,
        )

    # Legacy fallback (kept for back-compat and SQLite test environments).
    for attempt in range(5):
        count = Application.objects.filter(
            application_number__startswith=prefix
        ).count()
        seq = str(count + 1 + attempt).zfill(5)
        candidate = f"{prefix}{seq}"
        if not Application.objects.filter(application_number=candidate).exists():
            return candidate

    # Ultimate fallback: append random hex
    return f"{prefix}{uuid.uuid4().hex[:5].upper()}"


#: Attempts at inserting a new application before a collision on its number is
#: raised. Each retry draws a fresh number.
APPLICATION_NUMBER_INSERT_ATTEMPTS = 5

#: The unique constraint on ``applications.application_number``.
APPLICATION_NUMBER_CONSTRAINT = "applications_application_number_key"


def _is_application_number_conflict(exc) -> bool:
    """True when the ``IntegrityError`` ``exc`` is a duplicate application number."""
    diag = getattr(getattr(exc, "__cause__", None), "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint is not None:
        return constraint == APPLICATION_NUMBER_CONSTRAINT
    # SQLite, and drivers without diagnostics, only name the column in the message.
    return "applications.application_number" in str(exc)


def _create_application_with_number(create_kwargs: dict, institution_name: str = '') -> Application:
    """Insert an application, drawing a new number if the one it holds is taken.

    ``_generate_application_number`` takes the number from a per-(code, year)
    sequence when the SQL helper exists; without it, it counts existing rows,
    and two concurrent creates can count the same rows. The unique constraint
    rejects the second insert. Instead of surfacing that as a 500, this retries
    with a freshly drawn number, inside a savepoint so an enclosing transaction
    stays usable. Bounded: after ``APPLICATION_NUMBER_INSERT_ATTEMPTS`` collisions
    the ``IntegrityError`` is raised. Any other integrity error is raised at once.

    What the bound guarantees on the count-based fallback: each collision means
    another create succeeded with that number, so up to
    ``APPLICATION_NUMBER_INSERT_ATTEMPTS`` concurrent creates for one code and
    year all succeed. A number from the sequence collides only with a row that
    was numbered outside it; the retry then takes the sequence's next value.
    """
    from django.db import IntegrityError, transaction

    kwargs = dict(create_kwargs)
    for attempt in range(1, APPLICATION_NUMBER_INSERT_ATTEMPTS + 1):
        try:
            with transaction.atomic():
                return Application.objects.create(**kwargs)
        except IntegrityError as exc:
            if attempt == APPLICATION_NUMBER_INSERT_ATTEMPTS or not _is_application_number_conflict(exc):
                raise
            logger.warning(
                "application number already taken; drawing another (attempt %s of %s)",
                attempt + 1,
                APPLICATION_NUMBER_INSERT_ATTEMPTS,
            )
            kwargs["application_number"] = _generate_application_number(institution_name)


def _generate_tracking_code(institution_name: str = '') -> str:
    """Generate tracking code: TRK-{CODE}{YEAR}{RANDOM}."""
    code = _resolve_institution_code(institution_name)
    year = timezone.now().year
    random_part = uuid.uuid4().hex[:6].upper()
    return f"TRK-{code}{year}{random_part}"


def _generate_student_number(institution_name: str = '') -> str:
    """Generate a student number assigned on full acceptance (enrolment).

    Format: ``{CODE}/{YY}/{SEQ5}`` e.g. ``MIHAS/26/00001`` — deliberately
    distinct from the application number (``MIHAS202600042``) so the two are
    never confused.

    Uses the per-(institution_code, year) Postgres sequence via the SQL helper
    ``next_student_number(p_code, p_year)`` defined in
    ``backend/scripts/2026_06_08_student_number.sql``. Sequences are atomic.

    Falls back to a count+attempt path only when the SQL function is
    unavailable (e.g. SQLite unit tests). The fallback preserves the format.
    """
    code = _resolve_institution_code(institution_name)
    year = timezone.now().year
    yy = f"{year % 100:02d}"
    prefix = f"{code}/{yy}/"

    # Preferred path: per-sequence atomic generation.
    try:
        from django.db import connection, transaction

        # Savepoint-wrapped so a missing SQL function rolls back cleanly
        # instead of poisoning the outer transaction (see
        # _generate_application_number for the same Postgres-abort rationale).
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT next_student_number(%s, %s)", [code, year])
                result = cursor.fetchone()
                if result and result[0]:
                    return result[0]
    except Exception:
        logger.warning(
            "next_student_number SQL helper unavailable, "
            "falling back to count+attempt for code=%s year=%s",
            code,
            year,
        )

    # Legacy fallback (SQLite tests / older schema). Racy under burst load but
    # preserves the format in steady state.
    for attempt in range(5):
        count = Application.objects.filter(
            student_number__startswith=prefix
        ).count()
        seq = str(count + 1 + attempt).zfill(5)
        candidate = f"{prefix}{seq}"
        if not Application.objects.filter(student_number=candidate).exists():
            return candidate

    # Ultimate fallback: append random hex (still slash-formatted).
    return f"{prefix}{uuid.uuid4().hex[:5].upper()}"


#: How many student numbers one assignment draws before it gives up (fixall F2.12).
STUDENT_NUMBER_ASSIGN_ATTEMPTS = 5

#: The unique constraints on ``applications.student_number``. The verified baseline
#: names it ``applications_student_number_key``; ``2026_06_08_student_number.sql``
#: adds ``uq_applications_student_number`` where that name does not exist.
STUDENT_NUMBER_CONSTRAINTS = frozenset(
    {"applications_student_number_key", "uq_applications_student_number"}
)


def _is_student_number_conflict(exc) -> bool:
    """True when the ``IntegrityError`` ``exc`` is a duplicate student number."""
    diag = getattr(getattr(exc, "__cause__", None), "diag", None)
    constraint = getattr(diag, "constraint_name", None)
    if constraint is not None:
        return constraint in STUDENT_NUMBER_CONSTRAINTS
    # SQLite, and drivers without diagnostics, only name the column in the message.
    return "applications.student_number" in str(exc)


def assign_student_number_if_needed(application) -> str | None:
    """Idempotently assign a student number to a fully-accepted application.

    Returns the (existing or newly-generated) student number, or ``None`` when
    the application is not in a terminal-accepted state. Safe to call multiple
    times — an application that already has a student number keeps it.

    Should be called inside the same transaction/lock as the status transition
    to ``enrolled`` so concurrent callers cannot double-assign.

    A number another enrolment took first is replaced (fixall F2.12, the same
    bounded retry as ``_create_application_with_number``): the write runs in a
    savepoint, so a duplicate leaves the enclosing transaction usable, and on that
    constraint only a fresh number is drawn, at most
    ``STUDENT_NUMBER_ASSIGN_ATTEMPTS`` times. Any other integrity error is raised
    at once. Each collision means another enrolment kept that number, so up to
    ``STUDENT_NUMBER_ASSIGN_ATTEMPTS`` concurrent enrolments for one code and year
    all get one, even on the count-based fallback.
    """
    if getattr(application, "student_number", None):
        return application.student_number
    from django.db import IntegrityError, transaction

    for attempt in range(1, STUDENT_NUMBER_ASSIGN_ATTEMPTS + 1):
        number = _generate_student_number(application.institution or "")
        try:
            # Persist via a targeted update so we don't clobber other in-flight writes.
            with transaction.atomic():
                Application.objects.filter(id=application.id).update(student_number=number)
        except IntegrityError as exc:
            if attempt == STUDENT_NUMBER_ASSIGN_ATTEMPTS or not _is_student_number_conflict(exc):
                raise
            logger.warning(
                "student number already taken; drawing another (attempt %s of %s)",
                attempt + 1,
                STUDENT_NUMBER_ASSIGN_ATTEMPTS,
            )
            continue
        application.student_number = number
        return number
    return None  # pragma: no cover - the loop returns or raises



# ---------------------------------------------------------------------------
# Document task helper
# ---------------------------------------------------------------------------


def _enqueue_document_task(application, task_type, task_func, request):
    """Shared helper for document generation endpoints.

    Handles idempotency check, Celery task dispatch, audit logging,
    and response construction. Used by AcceptanceLetterView and
    FinanceReceiptView to eliminate duplicated logic.

    Idempotency is **input-driven**: the Official_Document_Generator computes a
    Document_Fingerprint over the render inputs and reuses the
    Current_Official_Version when nothing changed, so it never creates duplicate
    ``system_generated`` rows on repeated requests (R6.2). This helper therefore
    only keeps a command-identity replay guard for the HTTP request (so a rapid
    double-submit returns the same ``task_id``); the previous one-hour
    wall-clock window has been removed — the generator's fingerprint lifecycle,
    not elapsed time, decides whether a new document is produced.
    """
    from apps.common.audit_network import build_audit_network_fields
    from apps.common.models import AuditLog, IdempotencyKey

    application_id = str(application.id)

    # Command-identity replay guard (server-generated key for task dedup). No
    # wall-clock TTL: input-driven idempotency is enforced by the generator's
    # Document_Fingerprint / Current_Official_Version lifecycle (R6).
    idem_key = f"{task_type}:{application_id}"
    actor_id = request.user.id
    method = "POST"
    path = f"/api/v1/applications/{application_id}/{task_type}/"

    existing = IdempotencyKey.objects.filter(
        idempotency_key=idem_key, actor_id=actor_id, method=method, path=path,
    ).first()
    if existing and existing.response_body:
        return Response(
            {"success": True, "data": existing.response_body},
            status=status.HTTP_202_ACCEPTED,
        )

    # Dispatch Celery task
    if task_func is None:
        logger.warning("%s task handler not yet available", task_type)
        return Response(
            {
                "success": False,
                "error": "Task handler not available",
                "code": "SERVICE_UNAVAILABLE",
            },
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    task = task_func.delay(application_id)

    response_data = {
        "task_id": task.id,
        "application_id": application_id,
        "status": "queued",
    }

    # Store idempotency key
    IdempotencyKey.objects.create(
        idempotency_key=idem_key,
        actor_id=actor_id,
        method=method,
        path=path,
        request_hash=hashlib.sha256(b"").hexdigest(),
        status=IdempotencyKey.COMPLETED,
        response_status=202,
        response_body=response_data,
        completed_at=timezone.now(),
    )

    # Audit log
    network_fields = build_audit_network_fields(request)
    action_name = f"generate_{task_type.replace('-', '_')}"

    AuditLog.objects.create(
        actor_id=str(request.user.id),
        action=action_name,
        entity_type="applications",
        entity_id=application.id,
        changes={"task_id": task.id, "status": "queued"},
        ip_address=network_fields["ip_address"],
        user_agent=network_fields["user_agent"],
        ip_address_encrypted=network_fields["ip_address_encrypted"],
        user_agent_encrypted=network_fields["user_agent_encrypted"],
        retention_category="standard",
    )

    return Response(
        {"success": True, "data": response_data},
        status=status.HTTP_202_ACCEPTED,
    )


# ---------------------------------------------------------------------------
# Shared serializers used across multiple view files
# ---------------------------------------------------------------------------


class ApplicationGradeReadSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    subject_id = serializers.UUIDField()
    grade = serializers.IntegerField()
    created_at = serializers.DateTimeField(required=False, allow_null=True)


class ApplicationGradeMutationSerializer(serializers.Serializer):
    id = serializers.UUIDField(required=False)
    subject_id = serializers.UUIDField(required=False)
    grade = serializers.IntegerField(required=False)
    grades = ApplicationGradeReadSerializer(many=True, required=False)


class ApplicationGradeRequestSerializer(serializers.Serializer):
    subject_id = serializers.UUIDField(required=False)
    grade = serializers.IntegerField(required=False)
    grades = ApplicationGradeSerializer(many=True, required=False)
    # R6-b: true saves a partial set (autosave); the minimum is enforced at submit.
    partial = serializers.BooleanField(required=False)


class ApplicationStatusHistorySerializer(serializers.Serializer):
    old_status = serializers.CharField()
    new_status = serializers.CharField()
    notes = serializers.CharField()
    created_at = serializers.DateTimeField()


class ApplicationSummarySerializer(serializers.Serializer):
    application = ApplicationSerializer()
    documents_count = serializers.IntegerField()
    grades_count = serializers.IntegerField()
    status_history = ApplicationStatusHistorySerializer(many=True)
    grades_summary = serializers.CharField(required=False, allow_blank=True)
    grades = serializers.JSONField(required=False)
    ai_summary = serializers.JSONField(allow_null=True, required=False)


class ApplicationDraftWriteSerializer(serializers.Serializer):
    application_id = serializers.UUIDField(required=False, allow_null=True)
    draft_data = serializers.JSONField(required=False, default=dict)


class ApplicationInterviewWriteSerializer(serializers.Serializer):
    scheduled_at = serializers.DateTimeField(required=False)
    mode = serializers.CharField(required=False, allow_blank=True)
    location = serializers.CharField(required=False, allow_blank=True)
    status = serializers.CharField(required=False, allow_blank=True)
    notes = serializers.CharField(required=False, allow_blank=True)


class ApplicationAsyncTaskSerializer(serializers.Serializer):
    task_id = serializers.CharField()
    application_id = serializers.UUIDField()
    status = serializers.CharField()


class WithdrawalReasonSerializer(serializers.Serializer):
    withdrawal_reason = serializers.CharField(required=True)


class ApplicationConditionSerializer(serializers.Serializer):
    """Read serializer for ApplicationCondition."""
    id = serializers.UUIDField()
    application_id = serializers.UUIDField()
    description = serializers.CharField()
    condition_type = serializers.CharField()
    deadline = serializers.DateField()
    status = serializers.CharField()
    met_at = serializers.DateTimeField(allow_null=True)
    verified_by = serializers.UUIDField(allow_null=True, source="verified_by_id")
    notes = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()
    updated_at = serializers.DateTimeField()


class ConditionVerifyRequestSerializer(serializers.Serializer):
    """Request body for verifying a condition."""
    status = serializers.ChoiceField(choices=["met", "waived"])


class DocumentVerifySerializer(serializers.Serializer):
    """Validates document verification requests."""
    documentId = serializers.UUIDField()
    documentType = serializers.CharField(required=False, allow_blank=True)
    status = serializers.ChoiceField(choices=["verified", "rejected"])
    notes = serializers.CharField(required=False, allow_blank=True, default="")


# ``EmailSlipSerializer`` / ``EmailSlipQueuedSerializer`` removed by admissions-v2
# task 10.6 (R13.5, finding API-04) together with the deprecated ``/email-slip/``
# route they documented. The canonical official-document email publishes its own
# request and response contract in ``official_document_views``.


class RequiredDocumentStateSerializer(serializers.Serializer):
    """One rendered upload control (admissions-v2 task 7.2, R11.6).

    Documents the contract a client renders from, so a tenant-configured document
    type — including a custom one — becomes a real, validated upload field
    instead of an invisible submission blocker (STU-13).
    """

    document_type = serializers.CharField()
    label = serializers.CharField()
    required = serializers.BooleanField()
    description = serializers.CharField(allow_null=True)
    source = serializers.ChoiceField(choices=["tenant", "platform"])
    accepts_document_types = serializers.ListField(child=serializers.CharField())
    accepted_mime_types = serializers.ListField(child=serializers.CharField())
    accepted_extensions = serializers.ListField(child=serializers.CharField())
    max_size_bytes = serializers.IntegerField()
    constraints_source = serializers.CharField()
    constraints_narrowed = serializers.BooleanField()
    state = serializers.ChoiceField(choices=["missing", "uploaded", "verified"])
    document = serializers.DictField(allow_null=True)


class RequiredDocumentsContractSerializer(serializers.Serializer):
    """The versioned required-document contract for one application."""

    application_id = serializers.CharField()
    application_status = serializers.CharField(allow_null=True)
    configuration_version = serializers.CharField(allow_null=True)
    requirements = RequiredDocumentStateSerializer(many=True)
    missing_required = serializers.ListField(child=serializers.DictField())
    satisfied = serializers.BooleanField()
    policy = serializers.DictField()
    ocr_available = serializers.BooleanField(
        help_text="True when the application's institution has opted in to OCR grade suggestions (decision D4)."
    )


# ---------------------------------------------------------------------------
# Envelope response serializers (used by OpenAPI schema decorators)
# ---------------------------------------------------------------------------

ApplicationListResponseSerializer = envelope_serializer(
    "ApplicationListResponse",
    paginated_serializer("ApplicationListPage", ApplicationListSerializer),
)
ApplicationResponseSerializer = envelope_serializer(
    "ApplicationResponse",
    ApplicationSerializer(),
)
ApplicationDocumentsResponseSerializer = envelope_serializer(
    "ApplicationDocumentsResponse",
    DocumentSerializer(many=True),
)
ApplicationRequiredDocumentsResponseSerializer = envelope_serializer(
    "ApplicationRequiredDocumentsResponse",
    RequiredDocumentsContractSerializer(),
)
ApplicationGradesResponseSerializer = envelope_serializer(
    "ApplicationGradesResponse",
    ApplicationGradeReadSerializer(many=True),
)
ApplicationGradeMutationResponseSerializer = envelope_serializer(
    "ApplicationGradeMutationResponse",
    ApplicationGradeMutationSerializer(),
)
ApplicationDocumentMutationResponseSerializer = envelope_serializer(
    "ApplicationDocumentMutationResponse",
    DocumentSerializer(),
)
ApplicationAsyncTaskResponseSerializer = envelope_serializer(
    "ApplicationAsyncTaskResponse",
    ApplicationAsyncTaskSerializer(),
)
ApplicationSummaryResponseSerializer = envelope_serializer(
    "ApplicationSummaryResponse",
    ApplicationSummarySerializer(),
)
ApplicationReviewResponseSerializer = envelope_serializer(
    "ApplicationReviewResponse",
    StatusTransitionSerializer(),
)
ApplicationTrackingResponseSerializer = envelope_serializer(
    "ApplicationTrackingResponse",
    ApplicationTrackingSerializer(),
)
ApplicationBulkStatusResponseSerializer = envelope_serializer(
    "ApplicationBulkStatusResponse",
    UpdatedCountSerializer(),
)
ApplicationDraftResponseSerializer = envelope_serializer(
    "ApplicationDraftResponse",
    ApplicationDraftSerializer(),
)
ApplicationInterviewListResponseSerializer = envelope_serializer(
    "ApplicationInterviewListResponse",
    ApplicationInterviewSerializer(many=True),
)
ApplicationInterviewResponseSerializer = envelope_serializer(
    "ApplicationInterviewResponse",
    ApplicationInterviewSerializer(),
)
ApplicationMessageResponseSerializer = envelope_serializer(
    "ApplicationMessageResponse",
    MessageSerializer(),
)
WithdrawalResponseSerializer = envelope_serializer(
    "WithdrawalResponse",
    ApplicationSerializer(),
)
# ``EmailSlipEnvelopeResponseSerializer`` removed with the route it documented
# (admissions-v2 task 10.6, R13.5, API-04).

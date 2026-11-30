"""Payment service module-level helper functions - extracted from payment_service.py.

Stream 9 Phase 2 of the canonical-truth program. Pure helpers used by the
``PaymentService`` class and by other modules (validators, tasks, tests).
Keeping them here lets callers import without instantiating the full service.

The ``payment_service.py`` module continues to re-export every symbol here
for backward compatibility with existing imports.
"""

from __future__ import annotations

import base64
import secrets
import time
from decimal import Decimal

from apps.common.validators import normalize_zambian_msisdn


# ---------------------------------------------------------------------------
# Reference & receipt generators
# ---------------------------------------------------------------------------


def _generate_reference(application_number: str) -> str:
    """Build a unique payment reference.

    Format: ``BNL-{application_number}-{unix_timestamp_ms}``
    Example: ``BNL-APP-2025-0001-1719849600000``

    The ``BNL-`` (Beanola) prefix is a platform-owned, brand-neutral marker
    (R9.2). It carries no routing meaning: Lenco reconciliation, webhook
    dedup, and verification all join on the exact stored
    ``Payment.transaction_reference`` value, never on a prefix substring — so
    legacy ``MIHAS-...`` references already issued remain valid and matchable
    by their stored value.
    """
    ts_ms = int(time.time() * 1000)
    return f"BNL-{application_number}-{ts_ms}"


def _generate_receipt_number() -> str:
    """Allocate a 12-character base32 receipt identifier.

    Uses ``secrets.token_bytes(8)`` (64 bits) as entropy source, then
    base32-encodes and trims to 12 characters (~60 bits). The output
    character set is ``[A-Z2-7]`` (standard base32 alphabet, padding
    stripped) so receipts are safe to print, read aloud, and embed in
    URLs without additional encoding.

    Uniqueness is enforced downstream by ``uq_payments_receipt_number``.
    """
    raw = secrets.token_bytes(8)
    return base64.b32encode(raw).decode("ascii").rstrip("=")[:12]


def _parse_amount(value) -> Decimal | None:
    """Safely coerce a Lenco amount value to ``Decimal``."""
    if value is None:
        return None
    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except Exception:
        return None


def _build_tenant_payment_metadata(application) -> dict[str, str | None]:
    """Snapshot Beanola tenant routing metadata onto a payment row."""
    institution = getattr(application, "institution_ref", None)
    offering = getattr(application, "program_offering", None)
    canonical = getattr(application, "canonical_program", None)
    intake = getattr(application, "intake_ref", None)
    return {
        "collector": "beanola",
        "institution_id": str(getattr(application, "institution_ref_id", "") or "") or None,
        "institution_code": getattr(institution, "code", None),
        "institution_name": getattr(institution, "name", None) or getattr(application, "institution", None),
        "program_id": str(getattr(application, "canonical_program_id", "") or "") or None,
        "program_name": getattr(canonical, "name", None) or getattr(application, "program", None),
        "program_offering_id": str(getattr(application, "program_offering_id", "") or "") or None,
        "program_offering_code": getattr(offering, "code", None),
        "intake_id": str(getattr(application, "intake_ref_id", "") or "") or None,
        "intake_name": getattr(intake, "name", None) or getattr(application, "intake", None),
    }


# ---------------------------------------------------------------------------
# MSISDN helpers - shared between mobile-money initiation and validators
# ---------------------------------------------------------------------------

# Two-digit MSISDN prefixes (after +260) for each operator, per the ZICTA
# national numbering plan: 96/76 = MTN, 97/77 = Airtel, 95/75 = Zamtel.
# These are the corrected defaults; ops can override them via the
# LENCO_*_PREFIXES env vars (read in _operator_for_msisdn) without a redeploy
# if Lenco's operator routing ever diverges from the public plan.
_AIRTEL_PREFIXES: frozenset[str] = frozenset({"97", "77"})
_MTN_PREFIXES: frozenset[str] = frozenset({"96", "76"})
_ZAMTEL_PREFIXES: frozenset[str] = frozenset({"95", "75"})


# One implementation: the normaliser lives in ``apps.common.validators`` so
# registration and mobile money cannot drift (student-journey-repair R8-b).
_normalize_phone_e164 = normalize_zambian_msisdn


def _operator_prefix_overrides() -> tuple[frozenset[str], frozenset[str]]:
    """Read optional env overrides for operator prefix sets.

    ``LENCO_MTN_PREFIXES`` / ``LENCO_AIRTEL_PREFIXES`` are comma-separated
    two-digit prefixes (e.g. ``"96,76"``). When unset, the ZICTA defaults
    apply. Lets ops correct routing without a redeploy.
    """
    from django.conf import settings

    def _parse(raw: str | None, fallback: frozenset[str]) -> frozenset[str]:
        if not raw:
            return fallback
        parts = {p.strip() for p in raw.split(",") if p.strip()}
        return frozenset(parts) or fallback

    mtn = _parse(getattr(settings, "LENCO_MTN_PREFIXES", ""), _MTN_PREFIXES)
    airtel = _parse(getattr(settings, "LENCO_AIRTEL_PREFIXES", ""), _AIRTEL_PREFIXES)
    return mtn, airtel


def _operator_for_msisdn(phone_e164: str) -> str:
    """Derive the operator (``airtel`` / ``mtn``) from an E.164 MSISDN.

    Expects the output shape of ``_normalize_phone_e164`` - i.e. ``+260``
    followed by 9 digits. The two digits immediately after ``+260`` identify
    the operator per the ZICTA numbering plan (96/76 MTN, 97/77 Airtel).

    Raises ``ValueError("PROVIDER_UNAVAILABLE")`` when the prefix is not a
    recognised Airtel or MTN Zambia range (Zamtel mobile money is not
    supported by Lenco, so 95/75 also raise).
    """
    if not phone_e164 or not phone_e164.startswith("+260") or len(phone_e164) != 13:
        raise ValueError("PROVIDER_UNAVAILABLE")
    prefix = phone_e164[4:6]
    mtn_prefixes, airtel_prefixes = _operator_prefix_overrides()
    if prefix in airtel_prefixes:
        return "airtel"
    if prefix in mtn_prefixes:
        return "mtn"
    raise ValueError("PROVIDER_UNAVAILABLE")


# ---------------------------------------------------------------------------
# PII sanitizer for Lenco API responses persisted in payment metadata
# ---------------------------------------------------------------------------

_PII_KEYS_IN_LENCO_RESPONSE = frozenset(k.lower() for k in {
    "phone", "phoneNumber", "phone_number", "msisdn",
    "email", "emailAddress",
    "firstName", "lastName", "fullName", "name",
    "address", "city", "country",
    "nrc", "passport", "identityNumber", "idNumber",
    "dateOfBirth", "dob",
})


def _sanitize_lenco_response(data):
    """Recursively strip PII fields from Lenco API response before persisting."""
    if isinstance(data, dict):
        return {
            k: "[REDACTED]" if k.lower() in _PII_KEYS_IN_LENCO_RESPONSE else _sanitize_lenco_response(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [_sanitize_lenco_response(item) for item in data]
    return data


# ---------------------------------------------------------------------------
# Feature flag helper
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Lenco API call helpers
# ---------------------------------------------------------------------------

#: The error ``_call_lenco_collection_status`` returns when Lenco itself answers that
#: it has no collection under the reference, so no money can have moved through it.
#: The only provider answer that lets the expiry sweep expire a payment (fixall
#: F1.3); every other error means the provider could not answer.
LENCO_COLLECTION_NOT_FOUND = "Payment provider has no collection with this reference."
#: Lenco's error code for "Resource not found" (its v2.0 Getting Started page lists
#: the codes an error answer may carry in ``errorCode``).
_LENCO_RESOURCE_NOT_FOUND_CODE = "11"


def _is_lencos_no_collection_answer(resp) -> bool:
    """True only for Lenco's own documented answer to an unknown collection reference.

    Lenco's v2.0 OpenAPI definition of ``GET /collections/status/{reference}``
    (https://lenco-api.readme.io/v2.0/reference/get-collection-by-reference) gives
    this 404 example::

        {"status": false, "message": "Payment details was not found", "data": null}

    and its Getting Started page says every response is JSON in that envelope
    (``status``, ``message``, ``data``), that 404 means the requested resource does
    not exist, and that an error answer may add ``errorCode`` ("11": resource not
    found). So a 404 counts as "no collection" only with a JSON content type and that
    envelope: ``status`` exactly false, ``data`` null, a string ``message`` (which
    Lenco says is informational, so its wording is not read), and no ``errorCode``
    other than "11".

    Any other 404 is not the provider's answer about the reference: a proxy's error
    page, a server that is not Lenco's, or a path that does not exist because
    ``LENCO_API_BASE_URL`` lacks its version segment or the provider moved a route
    (fixall F1-R1-6). Such a 404 is treated as before F1: a transport failure, so the
    payment stays pending.
    """
    if getattr(resp, "status_code", None) != 404:
        return False
    headers = getattr(resp, "headers", None) or {}
    content_type = headers.get("Content-Type") or headers.get("content-type") or ""
    if not isinstance(content_type, str) or content_type.split(";")[0].strip().lower() != "application/json":
        return False
    try:
        body = resp.json()
    except (ValueError, AttributeError):
        return False
    if not isinstance(body, dict):
        return False
    if body.get("status") is not False or body.get("data") is not None:
        return False
    if not isinstance(body.get("message"), str):
        return False
    error_code = body.get("errorCode")
    return error_code is None or str(error_code) == _LENCO_RESOURCE_NOT_FOUND_CODE


def _call_lenco_collection_status(
    reference: str,
    api_secret: str,
    base_url: str,
    timeout: int,
    max_retries: int = 0,
) -> tuple[dict | None, str | None]:
    """Call Lenco ``/collections/status/{reference}`` and return parsed data.

    Returns ``(data_dict, None)`` on success, or ``(None, error_string)``
    on failure. Pure HTTP call - no DB interaction.

    ``max_retries`` (default 0) bounds how many *additional* attempts are made
    on a transient transport failure (timeout, connection error, or 5xx via
    ``raise_for_status``); the total number of HTTP attempts is
    ``max_retries + 1``. The default of 0 preserves the historical
    single-attempt behaviour for interactive (student/admin) verification. The
    payment poll task passes a small bound (<=2) so a flaky provider does not
    silently drop a reconcilable payment, while still completing the run within
    its wall-clock budget (R6.2). A non-JSON body from a successful HTTP call is
    not retried — it is a provider contract error, not a transport failure.

    Lenco's own 404 answer (``_is_lencos_no_collection_answer``) is an answer, not a
    transport failure: the provider has no collection under this reference. It
    returns ``(None, LENCO_COLLECTION_NOT_FOUND)`` at once, without retrying (fixall
    F1.3). Any other 404 goes through ``raise_for_status`` like every other HTTP
    error, so it is retried and ends as the transport error (F1-R1-6).
    """
    import logging as _logging
    import requests as _http_requests

    _logger = _logging.getLogger(__name__)

    url = f"{base_url.rstrip('/')}/collections/status/{reference}"
    attempts = max(1, int(max_retries) + 1)
    transport_error = "Unable to reach payment provider. Please try again later."

    for attempt in range(1, attempts + 1):
        try:
            resp = _http_requests.get(
                url,
                headers={
                    "Authorization": f"Bearer {api_secret}",
                    "User-Agent": "Beanola/2.0",
                    "Accept": "application/json",
                },
                timeout=timeout,
            )
            if _is_lencos_no_collection_answer(resp):
                _logger.info("Lenco API has no collection for reference %s", reference)
                return None, LENCO_COLLECTION_NOT_FOUND
            if getattr(resp, "status_code", None) == 404:
                _logger.warning(
                    "Lenco API answered 404 for reference %s without Lenco's own error body; "
                    "treating the provider as unreachable",
                    reference,
                )
            resp.raise_for_status()
        except _http_requests.RequestException:
            _logger.info(
                "Lenco API request failed for reference %s (attempt %d/%d)",
                reference, attempt, attempts, exc_info=True,
            )
            if attempt < attempts:
                continue
            return None, transport_error

        try:
            data = resp.json().get("data", {}) or {}
        except (ValueError, AttributeError):
            _logger.error("Lenco API returned non-JSON response for reference %s", reference)
            return None, "Unexpected response from payment provider."

        return data, None

    # Defensive: the loop always returns, but keep type-checkers satisfied.
    return None, transport_error


def _classify_mobile_money_response(resp, lenco_data: dict) -> tuple[str, dict, str | None]:
    """Classify a Lenco mobile-money POST response.

    Returns ``(provider_status, provider_data_subset, error_or_none)``.
    Pure function - no DB interaction.
    """
    provider_subset = dict(lenco_data.get("data") or {})
    provider_subset.setdefault("type", "mobile-money")

    if resp.ok:
        return "accepted", provider_subset, None

    if 400 <= resp.status_code < 500:
        error = (
            lenco_data.get("message")
            or lenco_data.get("error")
            or resp.reason
            or "Provider rejected the request."
        )
        return "rejected", provider_subset, str(error)

    # 5xx or other
    error = (
        lenco_data.get("message")
        or lenco_data.get("error")
        or resp.reason
        or "Provider service error."
    )
    return "unknown", provider_subset, f"Provider responded {resp.status_code}: {error}"


def _resolve_fee_for_application(fee_resolver, application, application_id) -> tuple:
    """Resolve the canonical program fee and apply any waiver for an application.

    Returns ``(offering, resolved_fee, effective_amount)``. The offering is the
    application's canonical ``program_offering`` binding (task 5.2 assignment
    snapshot); the fee comes only from the canonical ``FeeSchedule``. Fails
    closed with ``FeeConfigurationError`` (``FEE_NOT_CONFIGURED``) when no unique
    active fee exists — it never invents a default (DATA-05, STU-08, R12.2).

    ``fee_resolver`` is a ``FeeResolver`` instance.
    ``application`` is an Application model instance.
    ``application_id`` is the UUID of the application.
    """
    import logging as _logging
    _logger = _logging.getLogger(__name__)

    # Canonical: resolve the offering + fee from the application's canonical
    # binding. Raises FeeConfigurationError (fail closed) rather than defaulting.
    offering, resolved = fee_resolver.resolve_for_application(application)

    effective_amount = resolved.amount
    try:
        from apps.documents.fee_waiver_service import FeeWaiverService
        effective_amount = FeeWaiverService.get_effective_fee(
            str(application_id), resolved.amount,
        )
    except Exception:
        _logger.warning(
            "Fee waiver check failed for application %s, using full fee",
            application_id,
            exc_info=True,
        )

    return offering, resolved, effective_amount


def _build_snapshot_dict(
    fee_resolver,
    application,
    application_id,
    resolved_program=None,
) -> tuple:
    """Resolve the canonical fee and build the immutable payment snapshot dict.

    Returns ``(resolved_fee, effective_amount, snapshot_dict)``.

    Delegates entirely to ``FeeResolver.resolve_for_payment_snapshot``, which
    resolves the offering + fee from the application's canonical binding and the
    canonical ``FeeSchedule``. A ``FeeConfigurationError`` (``FEE_NOT_CONFIGURED``
    / ``FEE_AMBIGUOUS``) is **propagated**, never swallowed into an invented
    default (DATA-05, STU-08, R12.2). ``resolved_program`` is accepted for
    backward compatibility and is unused — the offering is derived canonically.
    """
    resolved, snapshot_obj = fee_resolver.resolve_for_payment_snapshot(application)
    effective_amount = snapshot_obj.expected_amount
    snapshot_dict = {
        "expected_amount": str(snapshot_obj.expected_amount),
        "currency": snapshot_obj.currency,
        "residency_category": snapshot_obj.residency_category,
        "program_code": snapshot_obj.program_code,
        "intake_id": snapshot_obj.intake_id,
        "waiver_applied": snapshot_obj.waiver_applied,
        "original_amount": str(snapshot_obj.original_amount),
        "fee_source": snapshot_obj.fee_source,
        "configuration_version": snapshot_obj.configuration_version,
    }
    return resolved, effective_amount, snapshot_dict


def _check_retry_limit(application_id, max_attempts: int, exclusion_days: int) -> int:
    """Check if the payment retry limit has been reached.

    Returns the current attempt count. Raises ``ValueError`` with code
    ``MAX_PAYMENT_ATTEMPTS_EXCEEDED|0`` if the limit is reached.
    """
    import logging as _logging
    from datetime import timedelta as _td
    from django.utils import timezone as _tz
    from apps.documents.models import Payment as _Payment

    _logger = _logging.getLogger(__name__)

    expired_cutoff = _tz.now() - _td(days=exclusion_days)
    attempt_count = _Payment.objects.filter(
        application_id=application_id,
    ).exclude(
        status='expired', created_at__lt=expired_cutoff,
    ).count()

    if attempt_count >= max_attempts:
        _logger.warning(
            "Payment attempt limit reached for application %s (%d attempts)",
            application_id, attempt_count,
        )
        raise ValueError("MAX_PAYMENT_ATTEMPTS_EXCEEDED|0")

    return attempt_count


def _call_lenco_mobile_money(
    *,
    base_url: str,
    api_secret: str,
    amount: str,
    reference: str,
    phone: str,
    operator: str,
    timeout: int,
) -> tuple[object | None, dict, str | None]:
    """Call Lenco mobile-money collection endpoint.

    Returns ``(response_obj, lenco_data_dict, error_string_or_none)``.
    When ``error_string`` is not None, the HTTP call failed before a response.
    """
    import logging as _logging
    import requests as _http_requests

    _logger = _logging.getLogger(__name__)

    url = f"{base_url.rstrip('/')}/collections/mobile-money"
    try:
        resp = _http_requests.post(
            url,
            json={
                "amount": amount,
                "reference": reference,
                "phone": phone,
                "operator": operator,
                "country": "zm",
                "bearer": "customer",
            },
            headers={
                "Authorization": f"Bearer {api_secret}",
                "User-Agent": "Beanola/2.0",
                "Accept": "application/json",
            },
            timeout=timeout,
        )
    except _http_requests.RequestException as exc:
        _logger.warning("Lenco mobile-money HTTP error: %s", exc)
        return None, {}, "Provider request failed before a response was received."

    try:
        lenco_data = resp.json() if resp.content else {}
    except ValueError:
        lenco_data = {}

    return resp, lenco_data, None


# ---------------------------------------------------------------------------
# Extracted method implementations - called by PaymentService thin wrappers
# ---------------------------------------------------------------------------

# Admin review status map: frontend status → canonical payment status.
_ADMIN_REVIEW_STATUS_MAP: dict[str, str] = {
    'pending_review': 'pending',
    'verified': 'successful',
    'rejected': 'failed',
    'deferred': 'deferred',
}

def _review_application_payment_impl(
    service,
    *,
    application_id,
    payment_status: str,
    reviewed_by_id: str,
    notes: str = "",
):
    """Implementation body for ``PaymentService.review_application_payment``.

    Extracted to reduce payment_service.py line count while keeping the
    method entry point on the class (ADR-007).
    """
    import logging as _logging
    from django.db import transaction
    from django.utils import timezone as _tz
    from apps.accounts.models import Profile
    from apps.applications.models import Application
    from apps.documents.models import Payment

    _logger = _logging.getLogger(__name__)

    target_payment_status = _ADMIN_REVIEW_STATUS_MAP.get(payment_status)

    with transaction.atomic():
        application = Application.objects.select_for_update().get(id=application_id)
        latest_payment = (
            Payment.objects.select_for_update()
            .filter(application_id=application_id)
            .order_by('-created_at')
            .first()
        )
        synthetic_payment_created = False

        if target_payment_status and latest_payment is None:
            if payment_status in ('verified', 'deferred'):
                latest_payment = Payment.objects.create(
                    application_id=application_id,
                    user_id=application.user_id,
                    status=target_payment_status,
                    amount=0,
                    currency='ZMW',
                    payment_method='admin_override',
                    notes=notes or f'Admin set payment to {payment_status} (no prior record)',
                    verified_by_id=reviewed_by_id if payment_status == 'verified' else None,
                    verified_at=_tz.now() if payment_status == 'verified' else None,
                    metadata={
                        **_build_tenant_payment_metadata(application),
                        'admin_review': {
                            'status': payment_status,
                            'reviewed_by': reviewed_by_id,
                            'reviewed_at': _tz.now().isoformat(),
                            'notes': notes,
                            'synthetic': True,
                        }
                    },
                )
                _logger.warning(
                    "Admin force-approved payment without record: app=%s admin=%s",
                    application_id, reviewed_by_id,
                )
                synthetic_payment_created = True
            else:
                raise ValueError("PAYMENT_RECORD_REQUIRED")

        now = _tz.now()

        if latest_payment is not None and target_payment_status:
            # Money-received guard (both flag modes): a payment that has
            # actually collected funds (``successful``/``force_approved``)
            # can never be demoted via the admin review path. Returns a
            # handled 409 CANNOT_REVERSE_SUCCESSFUL_PAYMENT at the view.
            if (
                latest_payment.status in ('successful', 'force_approved')
                and target_payment_status != latest_payment.status
            ):
                raise ValueError("CANNOT_REVERSE_SUCCESSFUL_PAYMENT")
            # No-op when the target equals current and no synthetic row was
            # just created — nothing to mutate.
            if (
                latest_payment.status in ('successful', 'force_approved')
                and target_payment_status == latest_payment.status
                and not synthetic_payment_created
            ):
                return application
            # ``failed``/``expired`` are NOT fully immutable on this legacy
            # admin path: admins may *reopen* a rejected/failed/deferred row
            # back to ``pending`` ("Reopen Review"). No money was collected, so
            # that one reversal is safe. Any other target (e.g. marking a
            # failed payment ``successful``/``verified`` with no funds collected)
            # must be refused — terminal rows only move to ``pending``.
            if latest_payment.status in ('failed', 'expired'):
                if target_payment_status == latest_payment.status:
                    # No-op: same terminal status — do not touch payment or
                    # the application summary.
                    return application
                if target_payment_status != 'pending':
                    raise ValueError("INVALID_STATUS_TRANSITION")
            # The strict forward-only matrix still applies to webhook/verify
            # mutations via PaymentService._transition().

            metadata = latest_payment.metadata or {}
            metadata['admin_review'] = {
                **(
                    metadata.get('admin_review', {})
                    if isinstance(metadata.get('admin_review'), dict)
                    else {}
                ),
                'status': payment_status,
                'reviewed_by': reviewed_by_id,
                'reviewed_at': now.isoformat(),
                'notes': notes,
            }
            from_status = latest_payment.status or ""
            latest_payment.status = target_payment_status
            latest_payment.metadata = metadata
            latest_payment.notes = notes or latest_payment.notes
            latest_payment.verified_by_id = (
                reviewed_by_id
                if payment_status == 'verified'
                and Profile.objects.filter(id=reviewed_by_id).exists()
                else latest_payment.verified_by_id
            )
            latest_payment.verified_at = now if payment_status == 'verified' else latest_payment.verified_at
            latest_payment.updated_at = now
            latest_payment.save(update_fields=[
                'status',
                'metadata',
                'notes',
                'verified_by',
                'verified_at',
                'updated_at',
            ])

            # ADR-007: emit audit for the status transition
            try:
                from uuid import UUID as _UUID
                _actor = _UUID(reviewed_by_id) if reviewed_by_id else None
            except (ValueError, TypeError):
                _actor = None
            service._emit_audit(
                "payment.transitioned",
                latest_payment,
                _actor,
                {
                    "source": "admin_override",
                    "from_status": from_status,
                    "target_status": target_payment_status,
                    "reason": notes or "admin review",
                },
            )

        application.payment_status = payment_status
        if notes:
            application.admin_feedback = notes
            application.admin_feedback_date = now
            application.admin_feedback_by_id = (
                reviewed_by_id
                if Profile.objects.filter(id=reviewed_by_id).exists()
                else application.admin_feedback_by_id
            )
        application.updated_at = now
        application.save(update_fields=[
            'payment_status',
            'admin_feedback',
            'admin_feedback_date',
            'admin_feedback_by',
            'updated_at',
        ])

        try:
            from apps.common.communication_service import CommunicationService
            template = 'payment_verified' if target_payment_status == 'successful' else 'payment_rejected'
            CommunicationService.send(template, application)
        except Exception:
            _logger.exception(
                "Failed to send payment review notification for application %s",
                application_id,
            )

        return application


__all__ = [
    "LENCO_COLLECTION_NOT_FOUND",
    "_ADMIN_REVIEW_STATUS_MAP",
    "_AIRTEL_PREFIXES",
    "_MTN_PREFIXES",
    "_PII_KEYS_IN_LENCO_RESPONSE",
    "_build_snapshot_dict",
    "_call_lenco_collection_status",
    "_call_lenco_mobile_money",
    "_check_retry_limit",
    "_classify_mobile_money_response",
    "_generate_receipt_number",
    "_generate_reference",
    "_normalize_phone_e164",
    "_operator_for_msisdn",
    "_parse_amount",
    "_resolve_fee_for_application",
    "_review_application_payment_impl",
    "_sanitize_lenco_response",
]


# ---------------------------------------------------------------------------
# Fee-authority error translation (task 8.1)
# ---------------------------------------------------------------------------


def fee_authority_error_response(exc):
    """Translate a fee/quote authority failure into the canonical error envelope.

    ``FeeConfigurationError`` (``FEE_NOT_CONFIGURED`` / ``FEE_AMBIGUOUS``) and
    ``FeeQuoteError`` (``QUOTE_EXPIRED``, ``QUOTE_ALREADY_REDEEMED``,
    ``QUOTE_INVALID``, ``QUOTE_CONFIGURATION_CHANGED``, ``QUOTE_NOT_FOUND``) all
    carry a stable ``code`` / ``message`` / ``status_code``, so every payment view
    surfaces the same recoverable answer instead of a generic 500 (R12.2, R12.6).

    Returns ``None`` when *exc* is not a fee-authority error, so callers can fall
    through to their existing handling.

    DRF is imported lazily to keep this helper module importable from
    framework-neutral service code.
    """
    from apps.documents.fee_quote_service import FeeQuoteError
    from apps.documents.fee_resolver import FeeConfigurationError

    if not isinstance(exc, (FeeConfigurationError, FeeQuoteError)):
        return None

    from rest_framework.response import Response

    code = getattr(exc, "code", "FEE_UNAVAILABLE")
    message = getattr(exc, "message", None) or str(exc)
    http_status = int(getattr(exc, "status_code", 422) or 422)
    body = {
        "success": False,
        "error": {"code": code, "message": message},
        "code": code,
    }
    if getattr(exc, "retryable", False):
        # R12.6: the UI needs a named recovery action, not a dead end. A retryable
        # fee/quote failure is resolved by requesting a fresh quote.
        body["data"] = {"next_action": "refresh_quote"}
    return Response(body, status=http_status)

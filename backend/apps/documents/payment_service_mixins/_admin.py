"""Payment admin mixin: review_application_payment, force_approve, super_admin_correct, expire_stale."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional
from uuid import UUID

from django.conf import settings
from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from apps.documents.models import Payment
from apps.documents.payment_constants import (
    CanonicalStatus,
)
from apps.documents.payment_helpers import (
    _build_tenant_payment_metadata,
    _review_application_payment_impl,
)
from apps.documents.payment_types import (
    TransitionResult,
)

logger = logging.getLogger(__name__)

#: Provider calls the expiry sweep makes in one run. ``poll_pending_payments_task``
#: verifies payments from the same per-run batch of at most 10 (R6.1), so the sweep
#: takes at most half of it and the poll keeps the rest (fixall F1.3).
EXPIRY_PROVIDER_CHECKS_PER_RUN = 5
#: A payment the provider has not decided either way is asked about again after
#: this long, so a few undecided payments cannot take every run's checks.
EXPIRY_RECHECK_SECONDS = 3600
_EXPIRY_CHECK_CACHE_KEY = "payment:expiry_check:{}"
#: Where the sweep's rotation stands: ``"<created_at ISO>|<payment id>"`` of the last
#: payment it asked the provider about. The next run starts after it and wraps round
#: to the oldest, so undecided payments cannot keep the ones after them from ever
#: being asked (F1-R1-11). Losing it (a cache flush) only restarts the rotation.
_EXPIRY_CURSOR_CACHE_KEY = "payment:expiry_cursor"
_EXPIRY_CURSOR_SECONDS = 7 * 24 * 3600
# The poll's ceilings (R6.1, R6.2, ``apps/documents/tasks.py``). Settings overrides
# are clamped to them, so they can only make the sweep more conservative.
_POLL_BATCH_CEILING = 10
_POLL_TIMEOUT_CEILING_SECONDS = 10
_POLL_RETRIES_CEILING = 2


def _clamp(value, low, high, default):
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _expiry_check_budget() -> int:
    batch = _clamp(
        getattr(settings, "PAYMENT_POLL_BATCH_SIZE", _POLL_BATCH_CEILING),
        1, _POLL_BATCH_CEILING, _POLL_BATCH_CEILING,
    )
    return min(EXPIRY_PROVIDER_CHECKS_PER_RUN, batch)


def _expiry_call_bounds() -> tuple[int, int]:
    timeout = _clamp(
        getattr(settings, "PAYMENT_POLL_LENCO_TIMEOUT", _POLL_TIMEOUT_CEILING_SECONDS),
        1, _POLL_TIMEOUT_CEILING_SECONDS, _POLL_TIMEOUT_CEILING_SECONDS,
    )
    retries = _clamp(
        getattr(settings, "PAYMENT_POLL_LENCO_MAX_RETRIES", _POLL_RETRIES_CEILING),
        0, _POLL_RETRIES_CEILING, _POLL_RETRIES_CEILING,
    )
    return timeout, retries


def _checked_recently(payment_id) -> bool:
    """True when the provider was asked about this payment less than an hour ago."""
    try:
        value = cache.get(_EXPIRY_CHECK_CACHE_KEY.format(payment_id))
    except Exception:  # a cache outage must not stop the sweep; ask the provider again
        return False
    if not value:
        return False
    try:
        checked_at = datetime.fromisoformat(str(value))
    except ValueError:
        return False
    return timezone.now() - checked_at < timedelta(seconds=EXPIRY_RECHECK_SECONDS)


def _remember_check(payment_id) -> None:
    try:
        cache.set(
            _EXPIRY_CHECK_CACHE_KEY.format(payment_id),
            timezone.now().isoformat(),
            timeout=EXPIRY_RECHECK_SECONDS,
        )
    except Exception:
        logger.warning("expire_stale: could not record the check of payment %s", payment_id)


def _read_cursor() -> Optional[tuple[datetime, str]]:
    try:
        value = cache.get(_EXPIRY_CURSOR_CACHE_KEY)
    except Exception:
        return None
    if not value or "|" not in str(value):
        return None
    created_at, payment_id = str(value).split("|", 1)
    try:
        return datetime.fromisoformat(created_at), str(UUID(payment_id))
    except ValueError:
        return None


def _move_cursor(payment) -> None:
    try:
        cache.set(
            _EXPIRY_CURSOR_CACHE_KEY,
            f"{payment.created_at.isoformat()}|{payment.id}",
            timeout=_EXPIRY_CURSOR_SECONDS,
        )
    except Exception:
        logger.warning("expire_stale: could not record where the rotation stands")


def _rotation_candidates(stale, batch_cap: int) -> list:
    """Up to ``batch_cap`` stale payments, starting after the cursor and wrapping round.

    Ordered by ``(created_at, id)``. Without a cursor this is the oldest-first slice.
    """
    order = ("created_at", "id")
    cursor = _read_cursor()
    if cursor is None:
        return list(stale.order_by(*order)[:batch_cap])
    created_at, payment_id = cursor
    after = Q(created_at__gt=created_at) | Q(created_at=created_at, id__gt=payment_id)
    candidates = list(stale.filter(after).order_by(*order)[:batch_cap])
    if len(candidates) < batch_cap:
        candidates += list(stale.exclude(after).order_by(*order)[: batch_cap - len(candidates)])
    return candidates


class PaymentAdminMixin:
    """Mixin for admin payment operations."""

    def review_application_payment(
        self,
        *,
        application_id: UUID,
        payment_status: str,
        reviewed_by_id: str,
        notes: str = "",
    ) -> "Application":
        """Apply an admin payment review against the canonical payment record.

        Creates a synthetic payment record if none exists and admin is
        force-approving. Keeps application summary state aligned with the
        payment ledger.
        """
        return _review_application_payment_impl(
            self,
            application_id=application_id,
            payment_status=payment_status,
            reviewed_by_id=reviewed_by_id,
            notes=notes,
        )

    def force_approve(
        self,
        application_id: UUID,
        actor_id: UUID,
        actor_role: str,
        reason: str,
    ) -> TransitionResult:
        """Admin-driven ``force_approved`` transition (reason >= 10 chars required)."""
        from django.db import transaction

        from apps.applications.models import Application

        if not reason or len(reason.strip()) < 10:
            raise ValueError("OVERRIDE_REASON_REQUIRED")

        with transaction.atomic():
            try:
                application = (
                    Application.objects.select_for_update()
                    .get(id=application_id)
                )
            except Application.DoesNotExist:
                raise

            # R2.1 / R2.2: never reverse a successful payment via admin override.
            already_successful = (
                Payment.objects.filter(
                    application_id=application_id, status="successful",
                ).exists()
            )
            if already_successful:
                raise ValueError("CANNOT_REVERSE_SUCCESSFUL_PAYMENT")

            payment = (
                Payment.objects.select_for_update()
                .filter(application_id=application_id)
                .order_by("-created_at")
                .first()
            )

            now = timezone.now()
            if payment is None:
                # Create a placeholder pending row for _transition.
                payment = Payment.objects.create(
                    application_id=application_id,
                    user_id=application.user_id,
                    amount=Decimal("0"),
                    currency="ZMW",
                    status="pending",
                    transaction_reference="",
                    payment_method="admin_override",
                    metadata={
                        **_build_tenant_payment_metadata(application),
                        "admin_override_placeholder": True,
                    },
                    created_at=now,
                    updated_at=now,
                )
            elif payment.status in ("failed", "expired", "force_approved"):
                if payment.status == "force_approved":
                    raise ValueError("CANNOT_REVERSE_SUCCESSFUL_PAYMENT")
                raise ValueError("PAYMENT_ALREADY_TERMINAL")

            # Write override metadata BEFORE the transition.
            meta = payment.metadata or {}
            meta["override"] = True
            meta["reviewed_by"] = str(actor_id)
            meta["reviewed_at"] = now.isoformat()
            meta["reason"] = reason
            meta["actor_role"] = actor_role
            payment.metadata = meta
            payment.updated_at = now
            payment.save(update_fields=["metadata", "updated_at"])

            result = self._transition(
                payment,
                "force_approved",
                source="admin_override",
                actor=actor_id,
                reason=reason,
                provider_data={
                    "override": True,
                    "actor_role": actor_role,
                    "reviewed_at": now.isoformat(),
                },
            )

            # ``_transition`` emits the canonical audit for this target state.

            return result

    def super_admin_correct(
        self,
        *,
        payment_id: UUID,
        target_status: CanonicalStatus,
        actor_id: UUID,
        reason: str,
    ) -> TransitionResult:
        """Super-admin correction: move a Payment to any canonical status."""
        valid_statuses: tuple[str, ...] = (
            "pending",
            "deferred",
            "successful",
            "failed",
            "expired",
            "force_approved",
        )

        if not reason or len(reason.strip()) < 10:
            raise ValueError("OVERRIDE_REASON_REQUIRED")

        if target_status not in valid_statuses:
            raise ValueError("INVALID_TARGET_STATUS")

        try:
            payment = Payment.objects.get(id=payment_id)
        except Payment.DoesNotExist:
            raise ValueError("PAYMENT_NOT_FOUND")

        # Emit security-grade audit row BEFORE the mutation.
        self._emit_audit(
            "payment.super_admin_corrected",
            payment,
            actor_id,
            {
                "actor_role": "super_admin",
                "target_status": target_status,
                "from_status": payment.status or "",
                "reason": reason,
                "application_id": (
                    str(payment.application_id)
                    if payment.application_id is not None
                    else None
                ),
            },
        )

        return self._transition(
            payment,
            target_status,
            source="super_admin_correction",
            actor=actor_id,
            reason=reason,
        )

    def expire_stale(
        self, older_than_hours: int = 24, batch_cap: int = 50
    ) -> int:
        """Expire stale ``pending`` payments the provider confirms did not complete.

        Decided 2026-11-30 under the owner's full approval (fixall F1.3): nothing
        may expire a payment that may have succeeded. Each candidate (``pending``,
        older than the cutoff) is first checked with the provider through
        ``verify``, the single verification path:

        * the provider says successful: ``verify`` settles it (``successful``, or
          left ``pending`` with a risk flag when the integrity gate refuses);
        * the provider says failed: ``verify`` moves it to ``failed``;
        * the provider is unreachable or the collection is still pending: it stays
          ``pending`` and is asked about again after ``EXPIRY_RECHECK_SECONDS``;
        * Lenco answers with its own "not found" body (HTTP 404, see
          ``payment_helpers._is_lencos_no_collection_answer``): it is ``expired``,
          because no money can have moved through the reference. Any other 404
          counts as unreachable (F1-R1-6);
        * the payment carries no provider reference: it is ``expired`` without a
          call, because the provider was never asked to collect anything.

        At most ``EXPIRY_PROVIDER_CHECKS_PER_RUN`` provider calls are made, each
        with the poll's ceilings (10 s, 2 retries, R6.2). The candidates rotate:
        each run starts after the last payment the previous run asked about, in
        ``(created_at, id)`` order, and wraps round to the oldest, so every stale
        payment is asked once per ``ceil(N / EXPIRY_PROVIDER_CHECKS_PER_RUN)``
        runs however many stay undecided (F1-R1-11). The number of calls made is
        left on ``self.expiry_provider_checks`` so the poll task can take it out
        of its own batch (R6.1). Returns the number of payments expired.
        """
        from celery.exceptions import SoftTimeLimitExceeded

        self.expiry_provider_checks = 0
        cutoff = timezone.now() - timedelta(hours=older_than_hours)
        candidates = _rotation_candidates(
            Payment.objects.filter(status="pending", created_at__lt=cutoff),
            batch_cap,
        )
        check_budget = _expiry_check_budget()
        timeout, max_retries = _expiry_call_bounds()

        expired = 0
        settled_by_provider = 0
        kept_pending = 0
        for payment in candidates:
            try:
                if not payment.transaction_reference:
                    answer = "no_provider_reference"
                else:
                    if self.expiry_provider_checks >= check_budget or _checked_recently(payment.id):
                        continue
                    self.expiry_provider_checks += 1
                    _move_cursor(payment)
                    result = self.verify(
                        payment.id,
                        actor_id=None,
                        lenco_timeout=timeout,
                        lenco_max_retries=max_retries,
                    )
                    if result.status != "pending":
                        settled_by_provider += 1
                        continue
                    if not result.provider_has_no_collection:
                        kept_pending += 1
                        _remember_check(payment.id)
                        continue
                    answer = "provider_has_no_collection"

                transition = self._transition(
                    payment,
                    "expired",
                    source="reconciliation",
                    actor=None,
                    reason=answer,
                )
                if transition.status == "expired":
                    expired += 1
                    # Emit the dedicated expired-by-reconciliation audit
                    # on top of the generic ``payment.transitioned`` one.
                    self._emit_audit(
                        "payment.expired_by_reconciliation",
                        payment,
                        None,
                        {
                            "older_than_hours": older_than_hours,
                            "created_at": payment.created_at.isoformat(),
                            "provider_answer": answer,
                        },
                    )
                    self._notify_payment_expired(payment)
            except SoftTimeLimitExceeded:
                raise
            except Exception:
                logger.exception(
                    "expire_stale: failed to reconcile payment %s — continuing",
                    payment.id,
                )

        logger.info(
            "expire_stale: %d candidate(s) older than %dh (cap %d); provider checks %d/%d: "
            "settled by the provider %d, still undecided %d; expired %d",
            len(candidates), older_than_hours, batch_cap, self.expiry_provider_checks,
            check_budget, settled_by_provider, kept_pending, expired,
        )
        return expired

    @staticmethod
    def _notify_payment_expired(payment) -> None:
        """Tell the student their pending payment expired and they must retry.

        The pre-8.2 reconciliation sweep in ``documents/tasks.py`` sent this
        notification from inside the task. Expiry now happens only here, so the
        notification lives with the transition that causes it — otherwise
        promoting the single path would silently stop telling students their
        payment window closed. Never allowed to break the sweep.
        """
        if not payment.application_id:
            return
        try:
            from apps.applications.models import Application
            from apps.common.communication_service import CommunicationService

            application = Application.objects.filter(
                id=payment.application_id
            ).first()
            if application is not None:
                CommunicationService.send("payment_expired", application)
        except Exception:
            logger.exception(
                "expire_stale: failed to notify student about expired payment %s",
                payment.id,
            )

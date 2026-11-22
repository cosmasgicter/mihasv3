"""
Legacy column deprecation registry.

90-day deprecation cycle starting 2026-05-17, sunset date 2026-08-15.
See docs/runbooks/legacy-column-deprecation.md for the full process.
See backend/scripts/legacy_columns_drop_2026_08_15.sql for the drop migration.

Per AUDIT-REPORT-2026-04-24.md findings SSP-001, SSP-002, SSP-003.
"""

SUNSET_DATE = "2026-08-15"

LEGACY_DEPRECATED_COLUMNS = {
    "applications": {
        "payment_method": {
            "sunset_date": SUNSET_DATE,
            "reason": "Replaced by payments table; payment method lives on the Payment record",
            "replacement": "payments.method",
        },
        "payer_name": {
            "sunset_date": SUNSET_DATE,
            "reason": "PII that should not be stored on applications; available via payments table",
            "replacement": "payments.metadata (redacted)",
        },
        "payer_phone": {
            "sunset_date": SUNSET_DATE,
            "reason": "Raw phone number violates PII policy; payments stores phone_hash + phone_last4",
            "replacement": "payments.phone_hash / payments.phone_last4",
        },
        "amount": {
            "sunset_date": SUNSET_DATE,
            "reason": "Canonical amount lives on the Payment record",
            "replacement": "payments.amount",
        },
        "paid_at": {
            "sunset_date": SUNSET_DATE,
            "reason": "Canonical timestamp lives on the Payment record",
            "replacement": "payments.paid_at",
        },
        "momo_ref": {
            "sunset_date": SUNSET_DATE,
            "reason": "Transaction reference lives on the Payment record",
            "replacement": "payments.transaction_reference",
        },
        "pop_url": {
            "sunset_date": SUNSET_DATE,
            "reason": "Proof-of-payment upload removed; Lenco gateway is source of truth",
            "replacement": None,
        },
        "payment_verified_at": {
            "sunset_date": SUNSET_DATE,
            "reason": "Verification timestamp lives on the Payment record",
            "replacement": "payments.verified_at",
        },
        "payment_verified_by": {
            "sunset_date": SUNSET_DATE,
            "reason": "Verification actor lives on the Payment record or audit_logs",
            "replacement": "payments.verified_by_id / audit_logs",
        },
        # Found in the real schema by Spec B task 6.5 (2026-11-22): the Neon
        # capture (backend/scripts/00_full_schema.sql) has this column and no
        # repository script creates it. It belongs to the same pre-Lenco inline
        # payment set as the seven above but is not part of their 2026-05-17
        # cycle, so it has no sunset date and the 12.3 contraction does not drop
        # it; a drop would need its own invariant first.
        "receipt_number": {
            "sunset_date": None,
            "reason": "Inline receipt number from the pre-Lenco payment flow; not mapped on Application",
            "replacement": "payments.receipt_number",
        },
    },
    "profiles": {
        # refresh_token_hash, failed_login_attempts, locked_until — DROPPED
        # in schema_cleanup_drop_stale_columns.sql (Phase 5, July 2026).
    },
    "error_logs": {
        "__entire_table__": {
            "sunset_date": SUNSET_DATE,
            "reason": "Replaced by GlitchTip (Sentry-compatible) error monitoring; table preserved but no longer written to",
            "replacement": "GlitchTip project 22431",
        },
    },
}


# Legacy PRESENCE snapshots (student-journey-repair design R4-b, D-A3).
#
# These columns are NOT deprecated for writing: they are still written, in the
# version transaction, and hold the id of the current document so that every
# frontend reader keeps treating "non-null" as "uploaded". They are kept apart
# from ``LEGACY_DEPRECATED_COLUMNS`` on purpose, so the no-writes guards and the
# sunset drop script never see them.
LEGACY_PRESENCE_SNAPSHOT_COLUMNS = {
    "applications": {
        "result_slip_url": {
            "holds": "id of the current result_slip document (older rows: a URL or key)",
            "removal_condition": "every reader uses the required-documents contract (Spec B)",
        },
        "extra_kyc_url": {
            "holds": "id of the current extra_kyc/nrc/passport document (older rows: a URL or key)",
            "removal_condition": "every reader uses the required-documents contract (Spec B)",
        },
    },
}


def get_deprecated_column_names(table: str) -> set[str]:
    """Return the set of deprecated column names for a given table."""
    entries = LEGACY_DEPRECATED_COLUMNS.get(table, {})
    return {k for k in entries if k != "__entire_table__"}


def is_entire_table_deprecated(table: str) -> bool:
    """Return True if the entire table is deprecated."""
    return "__entire_table__" in LEGACY_DEPRECATED_COLUMNS.get(table, {})

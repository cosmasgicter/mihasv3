"""Drift guard: two CHECK value sets against the code that writes them (Spec B 6.5).

``2026_11_22_03_widen_checks_to_product_values.sql`` widened two CHECK
constraints of the Neon capture, each by the value the product uses. The truth
map registers both sets (decided 2026-11-21 and 2026-11-29 under the owner's
full approval):

* **Interview modes.** The product writes and the frontend offers 'virtual',
  'phone' and 'in_person' (``interview_service.VALID_MODES``). The CHECK also
  allows 'online' (``LEGACY_MODES``) for rows written before 'virtual'.
* **Program fee types.** The fee write API and the admin UI accept
  'application' and 'tuition' (``PROGRAM_FEE_TYPES``). The CHECK also allows
  'late_application' (``RESERVED_FEE_TYPES``), which only the late-fee gate
  reads: it has no write path and no payment path, so it must not become
  writable until the late-fee feature is finished.

The constraint definitions are read from the SQL-built test database, so a
script that changes a CHECK without the constants, or the reverse, fails here.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from django.db import connection
from rest_framework import serializers

from apps.applications.interview_service import LEGACY_MODES, VALID_MODES
from apps.documents.fee_admin_views import FEE_TYPES
from apps.documents.models import PROGRAM_FEE_TYPES, RESERVED_FEE_TYPES
from apps.documents.serializers import ProgramFeeSerializer

pytestmark = pytest.mark.django_db

REPO = Path(__file__).resolve().parents[3]
ADMISSIONS_SRC = REPO / "apps" / "admissions" / "src"
BACKEND = REPO / "backend"


def _check_values(table: str, constraint: str) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = %s::regclass AND conname = %s",
            [table, constraint],
        )
        row = cursor.fetchone()
    assert row, f"{table}.{constraint} is missing from the SQL-built schema"
    values = set(re.findall(r"'([a-z_]+)'::", row[0]))
    assert values, f"could not read the values of {constraint}: {row[0]}"
    return values


def _quoted(text: str) -> set[str]:
    return set(re.findall(r"'([a-z_]+)'", text))


def _source(rel: str) -> str:
    return (ADMISSIONS_SRC / rel).read_text(encoding="utf-8")


class TestInterviewModes:
    def test_the_check_allows_the_product_modes_and_the_legacy_one(self):
        assert not (set(VALID_MODES) & set(LEGACY_MODES))
        assert _check_values("application_interviews", "application_interviews_mode_check") == (
            set(VALID_MODES) | set(LEGACY_MODES)
        )

    def test_the_frontend_offers_exactly_the_product_modes(self):
        service = re.search(r"export type InterviewMode = ([^\n]+)", _source("services/interviews.ts"))
        assert service, "InterviewMode is missing from services/interviews.ts"
        assert _quoted(service.group(1)) == set(VALID_MODES)
        record = re.search(r"mode: ('[a-z_]+'(?: \| '[a-z_]+')+);", _source("types/database.ts"))
        assert record, "the interview mode union is missing from types/database.ts"
        assert _quoted(record.group(1)) == set(VALID_MODES)


class TestProgramFeeTypes:
    def test_the_check_is_the_write_set_plus_the_reserved_value(self):
        assert tuple(FEE_TYPES) == tuple(PROGRAM_FEE_TYPES)
        assert not (set(PROGRAM_FEE_TYPES) & set(RESERVED_FEE_TYPES))
        assert _check_values("program_fees", "program_fees_fee_type_check") == (
            set(PROGRAM_FEE_TYPES) | set(RESERVED_FEE_TYPES)
        )

    def test_the_write_api_accepts_the_write_set_and_refuses_the_reserved_value(self):
        serializer = ProgramFeeSerializer()
        for fee_type in PROGRAM_FEE_TYPES:
            assert serializer.validate_fee_type(fee_type) == fee_type
        for fee_type in RESERVED_FEE_TYPES:
            with pytest.raises(serializers.ValidationError):
                serializer.validate_fee_type(fee_type)

    def test_the_frontend_offers_exactly_the_write_set(self):
        page = _source("pages/admin/ProgramFees.tsx")
        schema = re.search(r"fee_type: z\.enum\(\[([^\]]+)\]", page)
        options = re.search(r"const FEE_TYPE_OPTIONS = \[(.*?)\n\]", page, re.DOTALL)
        onboarding = re.search(
            r"const FEE_TYPES = \[(.*?)\n\]", _source("pages/admin/tenants/onboardingCatalogSteps.tsx"), re.DOTALL
        )
        assert schema and options and onboarding
        assert _quoted(schema.group(1)) == set(PROGRAM_FEE_TYPES)
        assert set(re.findall(r"value: '([a-z_]+)'", options.group(1))) == set(PROGRAM_FEE_TYPES)
        assert set(re.findall(r"value: '([a-z_]+)'", onboarding.group(1))) == set(PROGRAM_FEE_TYPES)

    def test_the_reserved_value_is_the_one_the_late_fee_gate_reads(self):
        gate = (BACKEND / "apps" / "applications" / "services.py").read_text(encoding="utf-8")
        assert set(re.findall(r'fee_type="([a-z_]+)"', gate)) == set(RESERVED_FEE_TYPES)

"""Unit tests — change-selection classification + PATCH assignment-field lock.

Spec: ``.kiro/specs/admissions-v2-canonical-rebuild/`` — task 6.4.
Requirements: R7.2, R10.5 · Findings: STU-01, DATA-01
Design: design.md §7.2 (Application Assignment).

Covers the two pure/structural halves of task 6.4:

1. ``classify_selection_change`` — the gate that decides whether the payment
   lock applies (only a genuine reassignment moves the student's choice).
2. The generic-PATCH assignment-field removal — ``program`` / ``intake`` /
   ``institution`` and every canonical ID are read-only on
   ``ApplicationSerializer`` regardless of role, status, or request context.
"""

from __future__ import annotations

import itertools
import uuid
from types import SimpleNamespace

import pytest

from apps.applications.assignment_resolution import AssignmentSnapshot
from apps.applications.change_selection_service import (
    CANONICALIZATION,
    DEPENDENT_ANSWER_FIELDS,
    REASSIGNMENT,
    UNCHANGED,
    classify_selection_change,
)
from apps.applications.serializers import (
    ASSIGNMENT_FIELDS,
    DRAFT_SAFE_FIELDS,
    ApplicationSerializer,
)

INSTITUTION_A = str(uuid.uuid4())
INSTITUTION_B = str(uuid.uuid4())
CANONICAL_A = str(uuid.uuid4())
CANONICAL_B = str(uuid.uuid4())
OFFERING_A = str(uuid.uuid4())
OFFERING_B = str(uuid.uuid4())
INTAKE_A = str(uuid.uuid4())
INTAKE_B = str(uuid.uuid4())


def _snapshot(
    *,
    institution_id=INSTITUTION_A,
    canonical_program_id=CANONICAL_A,
    program_offering_id=OFFERING_A,
    intake_id=INTAKE_A,
    institution_name="School A",
    program_name="Diploma in Nursing",
    intake_name="January 2027",
    configuration_version="cfg-aaaa",
) -> AssignmentSnapshot:
    return AssignmentSnapshot(
        institution_id=institution_id,
        canonical_program_id=canonical_program_id,
        program_offering_id=program_offering_id,
        intake_id=intake_id,
        institution_name=institution_name,
        program_name=program_name,
        intake_name=intake_name,
        required_documents=[],
        eligibility_rules=[],
        configuration_version=configuration_version,
    )


def _application(**overrides):
    defaults = dict(
        institution_ref_id=INSTITUTION_A,
        canonical_program_id=CANONICAL_A,
        program_offering_id=OFFERING_A,
        intake_ref_id=INTAKE_A,
        institution="School A",
        program="Diploma in Nursing",
        intake="January 2027",
        configuration_version="cfg-aaaa",
        assignment_version=1,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class TestClassifySelectionChange:
    def test_identical_selection_is_unchanged(self):
        assert classify_selection_change(_application(), _snapshot()) == UNCHANGED

    def test_different_program_is_reassignment(self):
        app = _application()
        snap = _snapshot(
            canonical_program_id=CANONICAL_B,
            program_offering_id=OFFERING_B,
            program_name="Diploma in Pharmacy",
        )
        assert classify_selection_change(app, snap) == REASSIGNMENT

    def test_different_intake_is_reassignment(self):
        app = _application()
        snap = _snapshot(intake_id=INTAKE_B, intake_name="July 2027")
        assert classify_selection_change(app, snap) == REASSIGNMENT

    def test_same_name_other_tenant_offering_is_reassignment(self):
        """Two tenants offering the same-name canonical program are NOT the same
        selection — the offering + institution IDs discriminate them."""
        app = _application()
        snap = _snapshot(
            institution_id=INSTITUTION_B,
            program_offering_id=OFFERING_B,
            institution_name="School B",
        )
        assert classify_selection_change(app, snap) == REASSIGNMENT

    def test_stale_display_snapshot_on_same_target_is_canonicalization(self):
        """Catalog rename: same canonical IDs, drifted display snapshot."""
        app = _application(program="Old Programme Name")
        assert classify_selection_change(app, _snapshot()) == CANONICALIZATION

    def test_drifted_configuration_version_on_same_target_is_canonicalization(self):
        app = _application(configuration_version="cfg-old")
        assert classify_selection_change(app, _snapshot()) == CANONICALIZATION

    def test_legacy_row_without_canonical_ids_same_display_is_canonicalization(self):
        """A legacy display-string-only draft whose selection is unchanged is a
        repair (fill in the canonical IDs), not a student-initiated reroute."""
        app = _application(
            institution_ref_id=None,
            canonical_program_id=None,
            program_offering_id=None,
            intake_ref_id=None,
            configuration_version=None,
        )
        assert classify_selection_change(app, _snapshot()) == CANONICALIZATION

    def test_legacy_row_with_different_display_is_reassignment(self):
        app = _application(
            institution_ref_id=None,
            canonical_program_id=None,
            program_offering_id=None,
            intake_ref_id=None,
            configuration_version=None,
            program="Diploma in Pharmacy",
        )
        assert classify_selection_change(app, _snapshot()) == REASSIGNMENT

    def test_partially_canonical_row_is_reassignment_not_repair(self):
        """A row carrying *some* canonical IDs that disagree with the target is a
        real assignment move and must go through the payment gate."""
        app = _application(program_offering_id=None, intake_ref_id=INTAKE_B)
        assert classify_selection_change(app, _snapshot()) == REASSIGNMENT

    def test_display_comparison_ignores_case_and_padding(self):
        app = _application(program="  diploma in NURSING ", institution="school a")
        assert classify_selection_change(app, _snapshot()) == UNCHANGED


# --- Partially assigned drafts (fixall F2.1, finding W4-R1-3) --------------------------
#
# A draft holding one to three of its four canonical ids. Before F2.1 every such
# draft was a REASSIGNMENT, so one with any payment row was refused at Continue
# (ASSIGNMENT_LOCKED_BY_PAYMENT) although its programme and intake had not moved.
# Decided 2026-11-30 under the owner's full approval: such a draft is classified
# CANONICALIZATION, as a legacy draft already is, when every id it holds equals the
# target's and each of programme, intake and school is the same (by its id where the
# draft holds one, an offering id naming both the programme and the school, and by its
# display snapshot where it holds none).

ID_COLUMNS = ("institution_ref_id", "canonical_program_id", "program_offering_id", "intake_ref_id")
#: Every partial shape: the ids the draft holds, 1 to 3 of the 4 (14 shapes).
PARTIAL_SHAPES = [held for size in (1, 2, 3) for held in itertools.combinations(ID_COLUMNS, size)]
#: The display snapshot and the ids that name the same dimension.
DIMENSIONS = {
    "program": ("canonical_program_id", "program_offering_id"),
    "intake": ("intake_ref_id",),
    "institution": ("institution_ref_id", "program_offering_id"),
}
OTHER_DISPLAY = {"program": "Diploma in Pharmacy", "intake": "July 2027", "institution": "School B"}


def _shape_id(held) -> str:
    return "+".join(column.replace("_ref_id", "").replace("_id", "") for column in held)


def _partial(held, **overrides):
    cleared = {column: None for column in ID_COLUMNS if column not in held}
    cleared.update(overrides)
    return _application(**cleared)


class TestPartiallyAssignedDraft:
    @pytest.mark.parametrize("held", PARTIAL_SHAPES, ids=_shape_id)
    def test_same_selection_with_ids_missing_is_canonicalization(self, held):
        assert classify_selection_change(_partial(held), _snapshot()) == CANONICALIZATION

    def test_programme_and_intake_without_offering_or_school_is_canonicalization(self):
        """The W4-R1-3 cohort: programme and intake ids, no offering, no school."""
        app = _partial(("canonical_program_id", "intake_ref_id"))
        assert classify_selection_change(app, _snapshot()) == CANONICALIZATION

    @pytest.mark.parametrize(
        ("held", "moved"),
        [(held, column) for held in PARTIAL_SHAPES for column in held],
        ids=lambda value: _shape_id(value) if isinstance(value, tuple) else value,
    )
    def test_a_held_id_that_disagrees_with_the_target_is_reassignment(self, held, moved):
        app = _partial(held, **{moved: str(uuid.uuid4())})
        assert classify_selection_change(app, _snapshot()) == REASSIGNMENT

    @pytest.mark.parametrize(
        ("held", "dimension"),
        [
            (held, dimension)
            for held in PARTIAL_SHAPES
            for dimension, naming_ids in DIMENSIONS.items()
            if not set(naming_ids) & set(held)
        ],
        ids=lambda value: _shape_id(value) if isinstance(value, tuple) else value,
    )
    def test_another_choice_named_by_a_display_without_an_id_is_reassignment(self, held, dimension):
        """No id names this dimension, so its display snapshot is the student's
        choice; naming another programme, intake or school is a real move (another
        school under the same programme name keeps the cross-tenant protection)."""
        app = _partial(held, **{dimension: OTHER_DISPLAY[dimension]})
        assert classify_selection_change(app, _snapshot()) == REASSIGNMENT

    @pytest.mark.parametrize(
        ("held", "dimension"),
        [
            (held, dimension)
            for held in PARTIAL_SHAPES
            for dimension, naming_ids in DIMENSIONS.items()
            if set(naming_ids) & set(held)
        ],
        ids=lambda value: _shape_id(value) if isinstance(value, tuple) else value,
    )
    def test_a_held_id_decides_its_dimension_over_a_drifted_display(self, held, dimension):
        """As for a fully assigned row (a catalogue rename), an id that equals the
        target decides its dimension; only the snapshot is refreshed."""
        app = _partial(held, **{dimension: OTHER_DISPLAY[dimension]})
        assert classify_selection_change(app, _snapshot()) == CANONICALIZATION


class TestDependentAnswerFields:
    def test_dependent_answers_are_the_assignment_derived_ones(self):
        """Pin the cleared set: every entry is derived from the old offering's
        configuration, and none of them is student-entered identity data."""
        assert set(DEPENDENT_ANSWER_FIELDS) == {
            "eligibility_status",
            "eligibility_score",
            "eligibility_notes",
            "waitlist_position",
            "is_late_submission",
        }


class TestGenericPatchAssignmentLock:
    """Design §7.2: generic PATCH never accepts assignment ids or snapshots."""

    def test_assignment_fields_are_not_draft_safe(self):
        assert not (ASSIGNMENT_FIELDS & DRAFT_SAFE_FIELDS)

    @pytest.mark.parametrize(
        "field_name",
        ["program", "intake", "institution", "program_id", "intake_id",
         "institution_id", "program_offering_id"],
    )
    def test_assignment_fields_are_read_only_without_request_context(self, field_name):
        fields = ApplicationSerializer().get_fields()
        assert fields[field_name].read_only is True

    @pytest.mark.parametrize("role", ["student", "admin", "super_admin"])
    def test_assignment_fields_are_read_only_on_patch_for_every_role(self, role):
        request = SimpleNamespace(method="PATCH", user=SimpleNamespace(role=role))
        serializer = ApplicationSerializer(
            instance=SimpleNamespace(status="draft"), context={"request": request}
        )
        fields = serializer.get_fields()
        for field_name in ASSIGNMENT_FIELDS:
            assert fields[field_name].read_only is True, field_name

    def test_personal_draft_fields_remain_writable_on_patch(self):
        """The lock is narrow: ordinary draft-safe editing is untouched."""
        request = SimpleNamespace(method="PATCH", user=SimpleNamespace(role="student"))
        serializer = ApplicationSerializer(
            instance=SimpleNamespace(status="draft"), context={"request": request}
        )
        fields = serializer.get_fields()
        for field_name in ("full_name", "phone", "email", "residence_town",
                           "nationality", "country", "next_of_kin_name"):
            assert fields[field_name].read_only is False, field_name

    def test_assignment_display_fields_are_declared_read_only_in_meta(self):
        meta_read_only = set(ApplicationSerializer.Meta.read_only_fields)
        assert {"program", "intake", "institution"} <= meta_read_only

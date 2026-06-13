"""
test_validator.py — Layer 5 Deterministic Validation Tests

Verifies:
  1. DATE_CHRONOLOGY_ERROR fires when discharge_date < admission_date
  2. STOP_ORDER_CONFLICT fires when a medication appears near a stop phrase
  3. MISSING_CRITICAL_FIELD fires for each missing/NOT_FOUND critical field
  4. Confidence score arithmetic (deductions, floor clamp)
  5. requires_review = True whenever any HIGH conflict exists
  6. Floor clamp: many conflicts cannot push score below 0.40
  7. Valid dates with no stop words produce no conflicts
  8. POSSIBLE_MISSED_DIAGNOSIS fires for NER entities absent from output
"""
from __future__ import annotations

from app.layers.l5_validation import validate
from app.models import (
    ClassifiedBlock,
    ConflictSeverity,
    DocumentCategory,
    EntityBundle,
)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _make_block(text: str, file_name: str = "test.txt") -> ClassifiedBlock:
    return ClassifiedBlock(
        file_name=file_name,
        source_type="digital_pdf",
        raw_text=text,
        category=DocumentCategory.NURSING_NOTES,
    )


def _base_structured_data(**overrides) -> dict:
    """Return a minimal valid structured_data dict."""
    data = {
        "patient_name": "Alan Turing",
        "admission_date": "2026-05-10",
        "discharge_date": "2026-05-15",
        "diagnosis": ["Acute Bronchitis"],
        "primary_diagnosis": "Acute Bronchitis",
        "discharge_condition": "Stable",
        "medications": [],
        "procedures": [],
        "lab_summary": "Normal",
        "treatment_summary": "IV antibiotics",
        "hospital_course": "Stable over 5 days",
        "follow_up_instructions": "Review in 7 days",
        "dietary_recommendations": "High fluid intake",
        "generated_discharge_summary": "Patient recovered well.",
    }
    data.update(overrides)
    return data


def _empty_entities(**overrides) -> EntityBundle:
    return EntityBundle(**overrides)


# ─────────────────────────────────────────────────────────────────────────────
# Test 1 — Date chronology error
# ─────────────────────────────────────────────────────────────────────────────

def test_date_chronology_error_fires():
    """discharge_date before admission_date must generate a HIGH conflict."""
    data = _base_structured_data(
        admission_date="2026-05-15",
        discharge_date="2026-05-10",  # ← BEFORE admission
    )
    blocks = [_make_block("Normal ward note.")]
    result = validate(data, blocks, _empty_entities())

    conflict_rules = [c.rule for c in result.conflicts]
    assert "DATE_CHRONOLOGY_ERROR" in conflict_rules, (
        "DATE_CHRONOLOGY_ERROR must fire when discharge < admission"
    )

    chron_conflict = next(c for c in result.conflicts if c.rule == "DATE_CHRONOLOGY_ERROR")
    assert chron_conflict.severity == ConflictSeverity.HIGH
    assert chron_conflict.confidence_impact == -0.15
    assert result.requires_review is True


def test_valid_dates_produce_no_chronology_conflict():
    """Normal dates must not trigger any date conflict."""
    data = _base_structured_data(
        admission_date="2026-05-10",
        discharge_date="2026-05-15",
    )
    result = validate(data, [_make_block("Normal note.")], _empty_entities())
    chron_conflicts = [c for c in result.conflicts if c.rule == "DATE_CHRONOLOGY_ERROR"]
    assert len(chron_conflicts) == 0


# ─────────────────────────────────────────────────────────────────────────────
# Test 2 — Stop-order conflict detection
# ─────────────────────────────────────────────────────────────────────────────

def test_stop_order_conflict_fires():
    """
    A medication listed as active in structured_data that appears near
    'discontinue' within 40 words in a source document must raise HIGH conflict.
    """
    # Craft a note where 'Amoxicillin' is within 40 words of 'discontinue'
    nursing_note = (
        "Patient is on Amoxicillin 500mg BD. Physician advised to discontinue "
        "Amoxicillin due to allergic reaction observed this morning. "
        "Patient is currently stable."
    )
    data = _base_structured_data(
        medications=[
            {"medicine_name": "Amoxicillin", "dosage": "500mg", "frequency": "BD", "duration": "7 Days"}
        ]
    )
    blocks = [_make_block(nursing_note, "nursing_notes.pdf")]
    result = validate(data, blocks, _empty_entities())

    stop_conflicts = [c for c in result.conflicts if c.rule == "STOP_ORDER_CONFLICT"]
    assert len(stop_conflicts) >= 1, "STOP_ORDER_CONFLICT must fire for Amoxicillin"

    conflict = stop_conflicts[0]
    assert conflict.severity == ConflictSeverity.HIGH
    assert "Amoxicillin" in conflict.message
    assert result.requires_review is True


def test_no_stop_order_conflict_when_medication_safe():
    """A medication with no stop-order proximity must produce no STOP_ORDER_CONFLICT."""
    data = _base_structured_data(
        medications=[
            {"medicine_name": "Paracetamol", "dosage": "500mg", "frequency": "TID", "duration": "5 Days"}
        ]
    )
    note = "Patient tolerated Paracetamol well. No adverse effects recorded."
    blocks = [_make_block(note, "nursing_notes.pdf")]
    result = validate(data, blocks, _empty_entities())

    stop_conflicts = [c for c in result.conflicts if c.rule == "STOP_ORDER_CONFLICT"]
    assert len(stop_conflicts) == 0


# ─────────────────────────────────────────────────────────────────────────────
# Test 3 — Missing critical fields
# ─────────────────────────────────────────────────────────────────────────────

def test_missing_patient_name_fires_medium_warning():
    """patient_name = 'NOT_FOUND' must produce a MEDIUM MISSING_CRITICAL_FIELD warning."""
    data = _base_structured_data(patient_name="NOT_FOUND")
    result = validate(data, [_make_block("Some text.")], _empty_entities())

    missing_warnings = [
        w for w in result.warnings if w.rule == "MISSING_CRITICAL_FIELD" and w.field == "patient_name"
    ]
    assert len(missing_warnings) == 1
    assert missing_warnings[0].severity == ConflictSeverity.MEDIUM


def test_missing_discharge_condition_fires_medium_warning():
    """discharge_condition = 'NOT_FOUND' must produce a MEDIUM warning."""
    data = _base_structured_data(discharge_condition="NOT_FOUND")
    result = validate(data, [_make_block("Some text.")], _empty_entities())

    missing_warnings = [
        w for w in result.warnings
        if w.rule == "MISSING_CRITICAL_FIELD" and w.field == "discharge_condition"
    ]
    assert len(missing_warnings) == 1


def test_all_critical_fields_missing():
    """All 4 critical fields missing should produce 4 MEDIUM warnings."""
    data = _base_structured_data(
        patient_name="NOT_FOUND",
        admission_date="NOT_FOUND",
        discharge_date="NOT_FOUND",
        diagnosis=[],
        primary_diagnosis="NOT_FOUND",
        discharge_condition="NOT_FOUND",
    )
    result = validate(data, [_make_block("text")], _empty_entities())

    missing_warnings = [w for w in result.warnings if w.rule == "MISSING_CRITICAL_FIELD"]
    assert len(missing_warnings) == 4, (
        f"Expected 4 MISSING_CRITICAL_FIELD warnings, got {len(missing_warnings)}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test 4 — Confidence score arithmetic
# ─────────────────────────────────────────────────────────────────────────────

def test_confidence_score_1_high_1_medium():
    """
    1 HIGH conflict (−0.15) + 1 MEDIUM warning (−0.05) = 0.80 confidence.
    """
    # DATE_CHRONOLOGY_ERROR → HIGH conflict
    # missing patient_name → MEDIUM warning
    data = _base_structured_data(
        admission_date="2026-05-15",
        discharge_date="2026-05-10",
        patient_name="NOT_FOUND",
    )
    result = validate(data, [_make_block("text")], _empty_entities())

    assert result.confidence_score == pytest.approx(0.80, abs=0.01), (
        f"Expected 0.80, got {result.confidence_score}"
    )


def test_confidence_score_no_issues():
    """All clean → confidence score should be 1.0."""
    data = _base_structured_data()
    result = validate(data, [_make_block("text")], _empty_entities())
    assert result.confidence_score == pytest.approx(1.0, abs=0.01)


def test_confidence_floor_clamp():
    """Many HIGH conflicts must not push score below the 0.40 floor."""
    # 5 HIGH conflicts from 5 different stop-order meds = 5 × 0.15 = 0.75 deduction
    # But floor prevents going below 0.40
    meds = [
        {"medicine_name": f"Drug{i}", "dosage": "100mg", "frequency": "OD", "duration": "5d"}
        for i in range(5)
    ]
    # Craft a note with all 5 drugs near a stop phrase
    note_lines = []
    for m in meds:
        note_lines.append(
            f"{m['medicine_name']} was prescribed but the physician ordered to discontinue "
            f"{m['medicine_name']} immediately due to adverse reaction."
        )
    note = " ".join(note_lines)

    data = _base_structured_data(medications=meds)
    blocks = [_make_block(note, "notes.pdf")]
    result = validate(data, blocks, _empty_entities())

    assert result.confidence_score >= 0.40, (
        f"Confidence score {result.confidence_score} must not go below floor 0.40"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test 5 — requires_review flag
# ─────────────────────────────────────────────────────────────────────────────

def test_requires_review_true_on_any_conflict():
    """requires_review must be True whenever there is at least one conflict."""
    data = _base_structured_data(
        admission_date="2026-05-15",
        discharge_date="2026-05-10",
    )
    result = validate(data, [_make_block("text")], _empty_entities())
    assert result.requires_review is True


def test_requires_review_false_when_clean():
    """requires_review must be False when there are zero conflicts."""
    data = _base_structured_data()
    result = validate(data, [_make_block("text")], _empty_entities())
    assert result.requires_review is False


# ─────────────────────────────────────────────────────────────────────────────
# Test 6 — Possible missed diagnosis
# ─────────────────────────────────────────────────────────────────────────────

def test_missed_diagnosis_notice_fires():
    """An NER-extracted disease absent from diagnosis[] must produce a POSSIBLE_MISSED_DIAGNOSIS."""
    entities = _empty_entities(diseases=["Tuberculosis", "Acute Bronchitis"])
    # Only "Acute Bronchitis" is in the summary
    data = _base_structured_data(diagnosis=["Acute Bronchitis"])
    result = validate(data, [_make_block("text")], entities)

    missed = [w for w in result.warnings if w.rule == "POSSIBLE_MISSED_DIAGNOSIS"]
    missed_diseases = [w.message for w in missed]
    assert any("Tuberculosis" in m for m in missed_diseases), (
        "Tuberculosis should be flagged as possibly missed"
    )


import pytest

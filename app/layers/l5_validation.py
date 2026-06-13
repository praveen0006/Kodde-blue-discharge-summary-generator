"""
L5 — Deterministic Cross-Layer Validation Engine

Applies 4 rule sets directly on the structured_data dict from L4:
  Rule 1 — Medication Stop-Order Conflict Scan     (HIGH severity)
  Rule 2 — Missing Critical Fields Check           (MEDIUM severity)
  Rule 3 — Chronological Date Validation           (HIGH severity)
  Rule 4 — Missing Diagnosis Cross-Reference       (notice / MEDIUM)

Confidence scoring:
  base 1.0 − 0.15×HIGH − 0.05×MEDIUM, floor 0.40
  requires_review = True if any conflict exists
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, List

from app.config import (
    BASE_CONFIDENCE_SCORE,
    CONFIDENCE_FLOOR,
    CRITICAL_FIELDS,
    HIGH_CONFLICT_DEDUCTION,
    MEDIUM_WARNING_DEDUCTION,
    STOP_ORDER_PHRASES,
    STOP_ORDER_WINDOW_WORDS,
)
from app.models import (
    ClassifiedBlock,
    ConflictEntry,
    ConflictSeverity,
    EntityBundle,
    ValidationResult,
    WarningEntry,
)
from app.utils.logging_config import get_logger

logger = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def validate(
    structured_data: Dict[str, Any],
    blocks: List[ClassifiedBlock],
    entities: EntityBundle,
) -> ValidationResult:
    """
    Run all 4 rule sets and return a ValidationResult.
    """
    conflicts: List[ConflictEntry] = []
    warnings: List[WarningEntry] = []

    # Combine all raw source text for proximity scanning
    raw_corpus = " ".join(b.raw_text for b in blocks)

    # ── Rule 1: Stop-Order Conflict Scan ───────────────────────────────────
    _rule_stop_order(structured_data, blocks, conflicts)

    # ── Rule 2: Missing Critical Fields ────────────────────────────────────
    _rule_missing_fields(structured_data, blocks, warnings)

    # ── Rule 3: Chronological Date Validation ──────────────────────────────
    _rule_date_chronology(structured_data, conflicts)

    # ── Rule 4: Missing Diagnosis Cross-Reference ──────────────────────────
    _rule_missed_diagnosis(structured_data, entities, blocks, warnings)

    # ── Confidence Score Calculation ───────────────────────────────────────
    score = BASE_CONFIDENCE_SCORE
    for c in conflicts:
        if c.severity == ConflictSeverity.HIGH:
            score -= HIGH_CONFLICT_DEDUCTION
        elif c.severity == ConflictSeverity.MEDIUM:
            score -= MEDIUM_WARNING_DEDUCTION
    for w in warnings:
        if w.severity == ConflictSeverity.HIGH:
            score -= HIGH_CONFLICT_DEDUCTION
        elif w.severity == ConflictSeverity.MEDIUM:
            score -= MEDIUM_WARNING_DEDUCTION

    score = max(score, CONFIDENCE_FLOOR)
    requires_review = len(conflicts) > 0

    logger.info(
        "L5 ✓ Validation — conflicts=%d warnings=%d score=%.2f requires_review=%s",
        len(conflicts), len(warnings), score, requires_review,
    )

    return ValidationResult(
        confidence_score=round(score, 2),
        requires_review=requires_review,
        conflicts=conflicts,
        warnings=warnings,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Rule 1 — Medication Stop-Order Conflict Scan
# ─────────────────────────────────────────────────────────────────────────────

def _rule_stop_order(
    structured_data: Dict[str, Any],
    blocks: List[ClassifiedBlock],
    conflicts: List[ConflictEntry],
):
    """
    For each active medication in the summary, scan all source documents
    for stop-order phrases within a STOP_ORDER_WINDOW_WORDS word window.
    """
    medications = structured_data.get("medications", [])
    if not medications:
        return

    for med in medications:
        if isinstance(med, dict):
            med_name = med.get("medicine_name", "")
        else:
            med_name = str(med)

        if not med_name or med_name == "NOT_FOUND":
            continue

        for block in blocks:
            conflict_doc = _find_stop_order_in_text(med_name, block.raw_text)
            if conflict_doc is not None:
                phrase, window = conflict_doc
                conflicts.append(
                    ConflictEntry(
                        field="medications",
                        severity=ConflictSeverity.HIGH,
                        rule="STOP_ORDER_CONFLICT",
                        message=(
                            f"'{med_name}' found in discharge summary but stop phrase "
                            f"'{phrase}' detected in {block.file_name} within "
                            f"{STOP_ORDER_WINDOW_WORDS}-word window: '...{window[:120]}...'"
                        ),
                        source_document=block.file_name,
                        confidence_impact=-HIGH_CONFLICT_DEDUCTION,
                    )
                )
                logger.warning(
                    "L5 Rule1 STOP_ORDER_CONFLICT — %s in %s", med_name, block.file_name
                )


def _find_stop_order_in_text(
    med_name: str, text: str
) -> tuple[str, str] | None:
    """
    Search for med_name near any stop-order phrase within WINDOW words.
    Returns (stop_phrase, window_text) on first match, else None.
    """
    words = text.split()
    med_lower = med_name.lower()

    for i, word in enumerate(words):
        if med_lower in word.lower():
            # Define window around this occurrence
            start = max(0, i - STOP_ORDER_WINDOW_WORDS)
            end = min(len(words), i + STOP_ORDER_WINDOW_WORDS + 1)
            window = " ".join(words[start:end])
            window_lower = window.lower()

            for phrase in STOP_ORDER_PHRASES:
                if re.search(r"\b" + re.escape(phrase.lower()) + r"\b", window_lower):
                    return phrase, window

    return None


# ─────────────────────────────────────────────────────────────────────────────
# Rule 2 — Missing Critical Fields
# ─────────────────────────────────────────────────────────────────────────────

_CRITICAL_FIELD_ALIASES = {
    "primary_diagnosis": ["diagnosis"],  # alias: 'diagnosis' list maps to primary_diagnosis
}


def _rule_missing_fields(
    structured_data: Dict[str, Any],
    blocks: List[ClassifiedBlock],
    warnings: List[WarningEntry],
):
    """Check that all critical fields are present and not 'NOT_FOUND'.
    Discharge-specific fields (discharge_condition, admission_date) are
    skipped for lab report documents since they don't contain that info.
    """
    from app.models import DocumentCategory
    # Detect if all blocks are non-discharge documents — skip discharge-only fields
    doc_categories = {b.category for b in blocks if hasattr(b, 'category')}
    # These document types don't have discharge/admission fields
    non_discharge_types = {
        DocumentCategory.LAB_REPORTS,
        DocumentCategory.RADIOLOGY_REPORTS,
        DocumentCategory.PRESCRIPTION,
        DocumentCategory.PROGRESS_NOTES,
        DocumentCategory.OTHER_MEDICAL,
    }
    is_non_discharge_only = bool(doc_categories) and doc_categories.issubset(non_discharge_types)

    # Fields that don't apply to non-discharge documents
    LAB_EXEMPT_FIELDS = {"discharge_condition", "admission_date", "primary_diagnosis"}

    for field in CRITICAL_FIELDS:
        if is_non_discharge_only and field in LAB_EXEMPT_FIELDS:
            logger.debug("L5 Rule2 — skipping '%s' check (lab report document)", field)
            continue

        # Resolve aliases
        aliases = _CRITICAL_FIELD_ALIASES.get(field, [field])
        keys_to_check = [field] + aliases

        missing = True
        for key in keys_to_check:
            val = structured_data.get(key)
            if val is None:
                continue
            # Accept non-empty list for diagnosis fields
            if isinstance(val, list):
                if len(val) > 0:
                    missing = False
                    break
            elif str(val).strip() not in ("", "NOT_FOUND") and not _is_hallucinated_filler(str(val)):
                missing = False
                break

        if missing:
            warnings.append(
                WarningEntry(
                    field=field,
                    severity=ConflictSeverity.MEDIUM,
                    rule="MISSING_CRITICAL_FIELD",
                    message=f"'{field}' is missing or set to NOT_FOUND in the generated summary.",
                )
            )
            logger.warning("L5 Rule2 MISSING_CRITICAL_FIELD — %s", field)


# Hallucinated filler phrases the LLM produces instead of NOT_FOUND
_HALLUCINATION_FILLERS = (
    "no specific",
    "not mentioned",
    "not applicable",
    "not documented",
    "not specified",
    "not provided",
    "not recorded",
    "not available",
    "none provided",
    "none specified",
    "none documented",
    "no information",
    "no data",
    "no details",
    "not found in",
    "not stated",
    "not noted",
    "no discharge",
    "no follow",
    "no dietary",
)


def _is_hallucinated_filler(value: str) -> bool:
    """Return True if the value is a hallucinated filler phrase rather than real data."""
    lower = value.strip().lower()
    return any(lower.startswith(phrase) or phrase in lower for phrase in _HALLUCINATION_FILLERS)


# ─────────────────────────────────────────────────────────────────────────────
# Rule 3 — Chronological Date Validation
# ─────────────────────────────────────────────────────────────────────────────

def _rule_date_chronology(
    structured_data: Dict[str, Any],
    conflicts: List[ConflictEntry],
):
    """Ensure discharge_date >= admission_date."""
    adm_raw = structured_data.get("admission_date", "NOT_FOUND")
    dis_raw = structured_data.get("discharge_date", "NOT_FOUND")

    if adm_raw == "NOT_FOUND" or dis_raw == "NOT_FOUND":
        # Cannot validate — skip
        return

    try:
        adm_date = _parse_date(adm_raw)
        dis_date = _parse_date(dis_raw)
    except ValueError as exc:
        logger.warning("L5 Rule3 — Cannot parse dates: %s", exc)
        return

    if dis_date < adm_date:
        conflicts.append(
            ConflictEntry(
                field="discharge_date",
                severity=ConflictSeverity.HIGH,
                rule="DATE_CHRONOLOGY_ERROR",
                message=(
                    f"discharge_date '{dis_raw}' is before admission_date '{adm_raw}'. "
                    "Chronological integrity violation."
                ),
                confidence_impact=-HIGH_CONFLICT_DEDUCTION,
            )
        )
        logger.warning(
            "L5 Rule3 DATE_CHRONOLOGY_ERROR — discharge %s < admission %s", dis_raw, adm_raw
        )


def _parse_date(date_str: str) -> date:
    """Parse ISO date string (YYYY-MM-DD). Raises ValueError on failure."""
    try:
        return date.fromisoformat(str(date_str).strip())
    except Exception:
        raise ValueError(f"Invalid date format: '{date_str}' (expected YYYY-MM-DD)")


# ─────────────────────────────────────────────────────────────────────────────
# Rule 4 — Missing Diagnosis Cross-Reference
# ─────────────────────────────────────────────────────────────────────────────

def _rule_missed_diagnosis(
    structured_data: Dict[str, Any],
    entities: EntityBundle,
    blocks: List[ClassifiedBlock],
    warnings: List[WarningEntry],
):
    """
    Cross-reference L3 extracted diseases with the diagnosis[] field.
    Flag any NER disease that does not appear in the summary.

    Skipped for lab/radiology/prescription documents because those mention
    disease names as test indications or risk factors, not actual diagnoses.
    """
    from app.models import DocumentCategory
    # Skip for non-discharge document types
    non_discharge_types = {
        DocumentCategory.LAB_REPORTS,
        DocumentCategory.RADIOLOGY_REPORTS,
        DocumentCategory.PRESCRIPTION,
        DocumentCategory.PROGRESS_NOTES,
        DocumentCategory.OTHER_MEDICAL,
    }
    doc_categories = {b.category for b in blocks if hasattr(b, 'category')}
    if doc_categories and doc_categories.issubset(non_discharge_types):
        logger.debug("L5 Rule4 — skipping missed-diagnosis check for non-discharge document types")
        return

    if not entities.diseases:
        return

    summary_diagnoses_raw = structured_data.get("diagnosis", [])
    if not isinstance(summary_diagnoses_raw, list):
        summary_diagnoses_raw = []

    summary_text = " ".join(str(d).lower() for d in summary_diagnoses_raw)

    for disease in entities.diseases:
        # Skip very short names — too likely to be false matches
        if len(disease) < 4:
            continue
        if disease.lower() not in summary_text:
            warnings.append(
                WarningEntry(
                    field="diagnosis",
                    severity=ConflictSeverity.MEDIUM,
                    rule="POSSIBLE_MISSED_DIAGNOSIS",
                    message=(
                        f"NER-extracted entity '{disease}' was not found in the "
                        "generated diagnosis list. Possible missed diagnosis."
                    ),
                )
            )
            logger.warning("L5 Rule4 POSSIBLE_MISSED_DIAGNOSIS — '%s'", disease)

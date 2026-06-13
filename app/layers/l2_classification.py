"""
L2 — Document Classification Layer

Responsibility:
  - Label each DocumentBlock into one of 7 clinical categories using
    case-insensitive keyword scoring.
  - Highest-scoring category wins; ties go to the first matched.
  - Fallback: 'other_medical' if no keyword matches.
"""
from __future__ import annotations

import re
from typing import Dict, List

from app.models import ClassifiedBlock, DocumentBlock, DocumentCategory
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Keyword trigger maps  (PRD §2 L2 specification)
# ─────────────────────────────────────────────────────────────────────────────
_KEYWORD_MAP: Dict[DocumentCategory, List[str]] = {
    DocumentCategory.ADMISSION_NOTES: [
        "admitted", "presenting complaint", "chief complaint",
        "reason for admission", "presenting with", "admission note",
        "date of admission", "brought in", "admitted on",
    ],
    DocumentCategory.NURSING_NOTES: [
        "nurse", "nursing", "BP", "temp", "SpO2",
        "vitals recorded", "shift notes", "shift report",
        "blood pressure", "temperature", "oxygen saturation",
        "nursing assessment", "nursing care", "RN", "registered nurse",
    ],
    DocumentCategory.LAB_REPORTS: [
        "CBC", "WBC", "Hb", "creatinine", "blood culture",
        "urine culture", "hemoglobin", "platelet", "RBC",
        "serum", "electrolytes", "sodium", "potassium",
        "glucose", "HbA1c", "lipid profile", "LFT", "liver function",
        "renal function", "culture sensitivity", "pathology",
    ],
    DocumentCategory.RADIOLOGY_REPORTS: [
        "X-ray", "CT scan", "MRI", "ultrasound", "impression",
        "findings", "radiograph", "imaging", "sonography",
        "echocardiogram", "PET scan", "nuclear medicine",
        "no acute", "no significant", "radiologist", "report",
    ],
    DocumentCategory.DISCHARGE_CARD: [
        "discharge", "discharged", "condition at discharge",
        "follow-up", "discharge summary", "discharge note",
        "discharge instructions", "date of discharge", "follow up",
        "outpatient", "discharge plan", "condition on discharge",
    ],
    DocumentCategory.PRESCRIPTION: [
        "Rx", "prescribed", "dosage", "once daily", "BD", "TID",
        "QID", "tablet", "capsule", "prescription", "medications",
        "mg", "mcg", "dose", "frequency", "duration", "refill",
        "dispense", "sig:", "pharmacy",
    ],
    DocumentCategory.PROGRESS_NOTES: [
        "day 2", "day 3", "progress", "improving", "deteriorating",
        "plan:", "assessment:", "subjective:", "objective:",
        "SOAP", "day 4", "day 5", "day 1", "overnight",
        "rounds", "attending note", "ward round", "review",
    ],
}


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def classify_documents(blocks: List[DocumentBlock]) -> List[ClassifiedBlock]:
    """
    Classify each DocumentBlock by keyword scoring.
    Returns List[ClassifiedBlock] — same order as input.
    """
    classified: List[ClassifiedBlock] = []
    for block in blocks:
        category = _classify_block(block)
        classified.append(
            ClassifiedBlock(
                file_name=block.file_name,
                source_type=block.source_type,
                raw_text=block.raw_text,
                category=category,
            )
        )
        logger.info("L2 ✓ %s → category=%s", block.file_name, category.value)
    return classified


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _classify_block(block: DocumentBlock) -> DocumentCategory:
    """
    Score block text against all keyword maps.
    Returns the DocumentCategory with the highest hit count.
    Falls back to OTHER_MEDICAL on tie or zero hits.
    """
    text_lower = block.raw_text.lower()
    scores: Dict[DocumentCategory, int] = {}

    for category, keywords in _KEYWORD_MAP.items():
        score = 0
        for kw in keywords:
            # Whole-word match (handles "BD" not matching "abdomen", etc.)
            pattern = re.compile(r"\b" + re.escape(kw.lower()) + r"\b")
            matches = len(pattern.findall(text_lower))
            score += matches
        if score > 0:
            scores[category] = score

    if not scores:
        return DocumentCategory.OTHER_MEDICAL

    # Return category with highest score
    return max(scores, key=lambda c: scores[c])

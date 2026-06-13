"""
L3 — Clinical Named Entity Recognition (NER)

Primary path  : en_core_sci_sm (scispaCy) — DISEASE, CHEMICAL, PROCEDURE,
                BODY_PART, LAB_VALUE entity labels.
Fallback path : icd10_keywords.json + rxnorm_keywords.json regex scan.
                Logs WARNING: SCISPACY_UNAVAILABLE but never crashes.
"""
from __future__ import annotations

import json
import re
from typing import List, Optional

from app.config import ICD10_KEYWORDS_PATH, RXNORM_KEYWORDS_PATH, SCISPACY_MODEL
from app.models import ClassifiedBlock, EntityBundle
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# scispaCy — lazy singleton
# ─────────────────────────────────────────────────────────────────────────────
_nlp = None          # spacy Language model
_scispacy_ok = False  # flag set at first load attempt


def _load_scispacy():
    global _nlp, _scispacy_ok
    if _scispacy_ok and _nlp is not None:
        return True
    try:
        import spacy  # noqa: F401
        import scispacy  # noqa: F401
        _nlp = spacy.load(SCISPACY_MODEL)
        _scispacy_ok = True
        logger.info("scispaCy model '%s' loaded successfully.", SCISPACY_MODEL)
        return True
    except Exception as exc:
        logger.warning(
            "WARNING: SCISPACY_UNAVAILABLE — %s. Falling back to keyword files.", exc
        )
        _scispacy_ok = False
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Keyword fallback data  (loaded once, lazily)
# ─────────────────────────────────────────────────────────────────────────────
_icd10_data: Optional[dict] = None
_rxnorm_data: Optional[dict] = None


def _load_keyword_files():
    global _icd10_data, _rxnorm_data
    if _icd10_data is None:
        try:
            with open(ICD10_KEYWORDS_PATH, encoding="utf-8") as f:
                _icd10_data = json.load(f)
        except Exception as exc:
            logger.error("Cannot load icd10_keywords.json: %s", exc)
            _icd10_data = {}
    if _rxnorm_data is None:
        try:
            with open(RXNORM_KEYWORDS_PATH, encoding="utf-8") as f:
                _rxnorm_data = json.load(f)
        except Exception as exc:
            logger.error("Cannot load rxnorm_keywords.json: %s", exc)
            _rxnorm_data = {}


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def extract_entities(blocks: List[ClassifiedBlock]) -> EntityBundle:
    """
    Run NER over all classified blocks.
    Returns a merged EntityBundle across all documents.
    """
    combined_text = "\n".join(b.raw_text for b in blocks if b.raw_text.strip())

    if _load_scispacy():
        return _extract_with_scispacy(combined_text)
    else:
        return _extract_with_keywords(combined_text)


# ─────────────────────────────────────────────────────────────────────────────
# scispaCy path
# ─────────────────────────────────────────────────────────────────────────────

# Map scispaCy entity label → EntityBundle field
_LABEL_MAP = {
    "DISEASE":    "diseases",
    "CHEMICAL":   "chemicals",
    "PROCEDURE":  "procedures",
    "BODY_PART":  "body_parts",
    "LAB_VALUE":  "lab_values",
}


def _extract_with_scispacy(text: str) -> EntityBundle:
    """Run scispaCy pipeline and collect entities by label."""
    bundle = EntityBundle(scispacy_used=True)

    # Process in chunks to avoid token limit on very long texts
    chunk_size = 100_000
    for start in range(0, len(text), chunk_size):
        chunk = text[start: start + chunk_size]
        try:
            doc = _nlp(chunk)
            for ent in doc.ents:
                label = ent.label_.upper()
                field = _LABEL_MAP.get(label)
                if field:
                    entity_list: List[str] = getattr(bundle, field)
                    entity_text = ent.text.strip()
                    if entity_text and entity_text not in entity_list:
                        entity_list.append(entity_text)
        except Exception as exc:
            logger.warning("scispaCy chunk processing failed: %s", exc)

    logger.info(
        "L3 ✓ scispaCy — diseases=%d chemicals=%d procedures=%d body_parts=%d lab_values=%d",
        len(bundle.diseases), len(bundle.chemicals),
        len(bundle.procedures), len(bundle.body_parts), len(bundle.lab_values),
    )
    return bundle


# ─────────────────────────────────────────────────────────────────────────────
# Keyword fallback path
# ─────────────────────────────────────────────────────────────────────────────

def _extract_with_keywords(text: str) -> EntityBundle:
    """Regex-scan text against icd10_keywords and rxnorm_keywords."""
    _load_keyword_files()
    text_lower = text.lower()

    diseases: List[str] = []
    procedures: List[str] = []
    chemicals: List[str] = []

    # ICD-10 — diseases
    for term in (_icd10_data or {}).get("diseases", []):
        pattern = re.compile(r"\b" + re.escape(term.lower()) + r"\b")
        if pattern.search(text_lower) and term not in diseases:
            diseases.append(term)

    # ICD-10 — procedures
    for term in (_icd10_data or {}).get("procedures", []):
        pattern = re.compile(r"\b" + re.escape(term.lower()) + r"\b")
        if pattern.search(text_lower) and term not in procedures:
            procedures.append(term)

    # RxNorm — medications/chemicals
    for term in (_rxnorm_data or {}).get("medications", []):
        pattern = re.compile(r"\b" + re.escape(term.lower()) + r"\b")
        if pattern.search(text_lower) and term not in chemicals:
            chemicals.append(term)

    bundle = EntityBundle(
        diseases=diseases,
        chemicals=chemicals,
        procedures=procedures,
        scispacy_used=False,
    )
    logger.info(
        "L3 ✓ keyword fallback — diseases=%d chemicals=%d procedures=%d",
        len(diseases), len(chemicals), len(procedures),
    )
    return bundle

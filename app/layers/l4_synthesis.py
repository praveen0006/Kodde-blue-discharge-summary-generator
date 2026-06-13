"""
L4 — Local LLM Synthesis via Ollama

Responsibilities:
  - Assemble a structured synthesis prompt from classified blocks + entity seeds
  - POST to http://localhost:11434/api/generate (streaming mode)
  - Accumulate streamed JSON tokens and parse final response
  - Fallback from primary model to secondary model on failure
  - Return raw structured_data dict (validated by L5)
"""
from __future__ import annotations

import json
from typing import Dict, Any, List

import httpx

from app.config import (
    FALLBACK_MODEL, LLM_FORMAT, LLM_OPTIONS, LLM_TEMPERATURE,
    MAX_DOCUMENT_CONTEXT_CHARS, OLLAMA_GENERATE_URL, OLLAMA_READ_TIMEOUT,
    PRIMARY_MODEL,
)
from app.models import ClassifiedBlock, EntityBundle
from app.utils.logging_config import get_logger

logger = get_logger(__name__)


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def synthesise(
    blocks: List[ClassifiedBlock],
    entities: EntityBundle,
    patient_id_hint: str | None = None,
) -> tuple[Dict[str, Any], str]:
    """
    Build prompt, call Ollama, parse structured JSON.

    Returns:
        (structured_data_dict, model_used_name)

    Raises:
        RuntimeError if both models fail.
    """
    prompt, is_lab_only = _build_prompt(blocks, entities, patient_id_hint)

    last_exc: Exception | None = None
    for model in (PRIMARY_MODEL, FALLBACK_MODEL):
        logger.info("L4 ▶ Attempting synthesis with model: %s", model)
        try:
            raw = _call_ollama(prompt, model)
            parsed = _parse_response(raw, is_lab_only)
            logger.info("L4 ✓ Synthesis complete with model: %s", model)
            return parsed, model
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "L4 ✗ Model %s failed: %s: %s — trying fallback.",
                model, type(exc).__name__, exc,
            )

    raise RuntimeError(
        f"L4: Both primary and fallback models failed during synthesis. "
        f"Last error: {type(last_exc).__name__}: {last_exc}"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Prompt construction
# ─────────────────────────────────────────────────────────────────────────────

def _build_prompt(
    blocks: List[ClassifiedBlock],
    entities: EntityBundle,
    patient_id_hint: str | None,
) -> tuple[str, bool]:
    """Assemble the complete LLM synthesis prompt.
    Returns (prompt_text, is_lab_only).
    """

    # ── Priority ordering: most diagnostically critical first ────────────────
    CATEGORY_PRIORITY = {
        "nursing_notes":    0,
        "discharge_card":   1,
        "admission_notes":  2,
        "lab_reports":      3,
        "prescription":     4,
        "radiology_reports":5,
        "progress_notes":   6,
        "other_medical":    7,
    }
    sorted_blocks = sorted(
        [b for b in blocks if b.raw_text.strip()],
        key=lambda b: CATEGORY_PRIORITY.get(b.category.value, 99),
    )

    # Detect document types for context-aware prompt rules
    from app.models import DocumentCategory
    doc_categories = {b.category for b in sorted_blocks}
    lab_like = {DocumentCategory.LAB_REPORTS, DocumentCategory.RADIOLOGY_REPORTS}
    is_lab_only = bool(doc_categories) and doc_categories.issubset(lab_like)
    doc_type_line = "Document types present: " + ", ".join(
        c.value for c in doc_categories
    )

    # ── Distribute character budget proportionally across blocks ─────────────
    total_budget = MAX_DOCUMENT_CONTEXT_CHARS
    n_blocks = len(sorted_blocks)
    doc_sections: List[str] = []

    if n_blocks > 0:
        per_block_budget = max(500, total_budget // n_blocks)  # floor: 500 chars
        remaining_budget = total_budget

        for block in sorted_blocks:
            if remaining_budget <= 0:
                break
            alloc = min(per_block_budget, remaining_budget)
            text_snippet = block.raw_text[:alloc]
            remaining_budget -= len(text_snippet)
            doc_sections.append(
                f"[{block.category.value.upper()}] ({block.file_name}):\n{text_snippet}"
            )

    document_context = (
        "\n\n---\n\n".join(doc_sections)
        if doc_sections else "No document text available."
    )

    total_chars = sum(len(s) for s in doc_sections)
    logger.info(
        "L4 prompt document context: %d blocks, %d chars (budget: %d)",
        len(doc_sections), total_chars, total_budget,
    )

    # NER entity seeds
    entity_hints = []
    if entities.diseases:
        entity_hints.append(f"Identified Diagnoses/Diseases: {', '.join(entities.diseases[:15])}")
    if entities.chemicals:
        entity_hints.append(f"Identified Medications/Chemicals: {', '.join(entities.chemicals[:15])}")
    if entities.procedures:
        entity_hints.append(f"Identified Procedures: {', '.join(entities.procedures[:10])}")
    if entities.lab_values:
        entity_hints.append(f"Identified Lab Values: {', '.join(entities.lab_values[:10])}")

    entity_context = "\n".join(entity_hints) if entity_hints else "No NER entities extracted."

    patient_hint_line = f"Patient ID Hint: {patient_id_hint}" if patient_id_hint else ""

    prompt = f"""You are a precise clinical data EXTRACTION assistant. Your only job is to extract data that is EXPLICITLY WRITTEN in the provided document text.

{doc_type_line}

CRITICAL ANTI-HALLUCINATION RULES (follow strictly):
1. Output ONLY valid JSON — no markdown, no explanations, no preamble.
2. ONLY extract data that is LITERALLY PRESENT in the document text. Never infer, deduce, or imagine data.
3. If a field is not explicitly written in the document, output the exact string "NOT_FOUND" — nothing else.
4. NEVER write phrases like "No specific X was provided", "Not mentioned", "Not applicable", "Not specified", "Not documented". Use ONLY "NOT_FOUND".
5. All dates MUST be in ISO format YYYY-MM-DD. Convert ALL Indian/short formats:
   - DD-MM-YYYY → YYYY-MM-DD (e.g. "23-7-2024" → "2024-07-23")
   - DD/MM/YYYY → YYYY-MM-DD (e.g. "23/07/2024" → "2024-07-23")
   - DD.MM.YYYY → YYYY-MM-DD (e.g. "23.07.2024" → "2024-07-23")
   - DD Mon YYYY → YYYY-MM-DD (e.g. "23 Jul 2024" → "2024-07-23")
6. Medications must be a JSON array. Each entry needs: medicine_name, dosage, frequency, duration.

CRITICAL — LAB REPORT SPECIFIC RULES (apply when document is a lab report):
- diagnosis: Only use diagnoses explicitly labeled "Diagnosis:", "Impression:", or "Assessment:". HIGH/LOW lab flags are test results NOT diagnoses — do NOT invent a diagnosis. If no diagnosis is explicitly stated, output an EMPTY ARRAY [] — do NOT put 'NOT_FOUND' inside the array.
- discharge_condition: Only extract if explicitly stated. Do NOT infer "Stable" from normal lab values.
- follow_up_instructions: Only extract if explicitly written in the document. Do NOT invent follow-up based on the doctor's name.
- treatment_summary: Only extract if treatment is explicitly documented. A test result is NOT a treatment.
- medications: ONLY list items that are EXPLICITLY PRESCRIBED DRUGS with Rx, Tab., Cap., Inj., Syrup, or Drops prefix. The following are NEVER medications — they are lab test names: TROPONIN-I, SERUM HIGH SENSITIVE, CBC, CMP, HbA1c, VITAMIN B12, FOLATE, ALKALINE PHOSPHATASE, CREATININE, UREA, GLUCOSE, CHOLESTEROL, and any name ending in 'SERUM', 'PLASMA', 'URINE', 'ASSAY', 'PANEL', or 'SCREEN'. If no prescription drugs are found, output an EMPTY ARRAY [].
- lab_summary: Summarize key lab test results — both abnormal (HIGH/LOW) and key normal values. Include the test panel name and notable values. Example: "Heart Health Screen: Troponin-I: 0.01 ng/mL (Normal). ECG: Normal sinus rhythm." or NOT_FOUND if no lab data.
- generated_discharge_summary: Describe what this document IS (e.g., "Lab report for [name] from [lab] showing [key findings]"). Do NOT write a fictional discharge story.
- hospital_course, treatment_summary, primary_diagnosis: Output NOT_FOUND for lab-only documents unless explicitly written.

FIELD EXTRACTION HINTS:
- patient_name: The patient's FULL PERSONAL NAME — typically the first large name at the top, immediately followed by Age, Sex, DOB, or PID. NEVER use address or hospital name as patient name.
- patient_id: Look for "MRD No.", "IP No.", "OP No.", "UHID", "PID:", "Reg. No.", "Admission No.", "Specimen ID", "Barcode:"
- hospital_name: Extract ONLY the institution name (e.g. "LPL-National Reference Lab", "Sir Ganga Ram Hospital", "DRLOGY PATHOLOGY LAB"). Do NOT include the full postal address, street, city, or PIN code in the hospital_name field. If the name and address are merged, extract only the name portion before the comma/address part.
- doctor_name: Look for "Dr.", "Ref. By:", "Referred By:", "Consultant:", "Treating Physician:"
- admission_date: Look for "Date of Admission:", "DOA:", "Registered on:", "Collected on:" — earliest date.
- discharge_date: Look for "Date of Discharge:", "DOD:", "Reported on:" — latest date.
- diagnosis: Only extract EXPLICITLY labeled diagnoses. For lab reports: only extract if the report itself states a diagnosis.
- medications: Only explicitly prescribed drugs with Rx/Tab/Cap/Inj prefix. Lab result values are NOT medications.
- lab_summary: Key abnormal findings (HIGH/LOW flagged values) from the test results section.
- follow_up_instructions: Only if explicitly written as a follow-up instruction in the document.

{patient_hint_line}

=== NER ENTITY HINTS ===
{entity_context}

=== HOSPITAL DOCUMENTS (OCR TEXT) ===
{document_context}

=== JSON OUTPUT FORMAT ===
{{
  "patient_name": "Full personal name exactly as written, or NOT_FOUND",
  "patient_id": "ID number or NOT_FOUND",
  "hospital_name": "Clinic/lab/hospital name or NOT_FOUND",
  "doctor_name": "Full name with Dr. title or NOT_FOUND",
  "admission_date": "YYYY-MM-DD or NOT_FOUND",
  "discharge_date": "YYYY-MM-DD or NOT_FOUND",
  "diagnosis": [],
  "procedures": [],
  "medications": [
    {{
      "medicine_name": "prescribed drug name only — NOT a lab result value",
      "dosage": "dose with unit",
      "frequency": "how often",
      "duration": "how long"
    }}
  ],
  "lab_summary": "Key lab findings — list test panel, abnormal (HIGH/LOW) and key normal results. e.g. 'CBC normal. B12 928 pg/mL (Normal). Folate 14.7 ng/mL (Normal).' or NOT_FOUND if no lab data",
  "treatment_summary": "Explicitly documented treatment only, or NOT_FOUND",
  "hospital_course": "Explicitly documented ward/ICU course only, or NOT_FOUND",
  "discharge_condition": "Explicitly stated condition at discharge only, or NOT_FOUND",
  "follow_up_instructions": "Explicitly written follow-up advice only, or NOT_FOUND",
  "dietary_recommendations": "Explicitly written diet advice only, or NOT_FOUND",
  "generated_discharge_summary": "For lab reports: describe what this report shows. For discharge summaries: 2-3 sentence narrative using ONLY explicitly documented facts."
}}

Output the JSON now:"""

    return prompt, is_lab_only


# ─────────────────────────────────────────────────────────────────────────────
# Ollama HTTP call
# ─────────────────────────────────────────────────────────────────────────────

def _call_ollama(prompt: str, model: str) -> str:
    """
    POST to Ollama generate endpoint with streaming.
    Accumulate all response chunks and return the full generated text.
    """
    payload = {
        "model": model,
        "prompt": prompt,
        "format": LLM_FORMAT,
        "stream": True,
        "options": {
            **LLM_OPTIONS,
            "temperature": LLM_TEMPERATURE,
        },
    }

    accumulated = []

    with httpx.Client(timeout=httpx.Timeout(OLLAMA_READ_TIMEOUT)) as client:
        with client.stream("POST", OLLAMA_GENERATE_URL, json=payload) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.strip():
                    continue
                try:
                    chunk = json.loads(line)
                    token = chunk.get("response", "")
                    accumulated.append(token)
                    if chunk.get("done", False):
                        break
                except json.JSONDecodeError:
                    logger.debug("Non-JSON stream line skipped: %s", line[:80])

    return "".join(accumulated)


# ─────────────────────────────────────────────────────────────────────────────
# Response parser
# ─────────────────────────────────────────────────────────────────────────────

def _parse_response(raw: str, is_lab_only: bool = False) -> Dict[str, Any]:
    """
    Parse the LLM text output into a Python dict.
    Handles cases where the model wraps JSON in markdown fences.
    """
    text = raw.strip()

    # Strip markdown code fences if present
    if text.startswith("```"):
        lines = text.split("\n")
        # Remove opening fence (```json or ```)
        lines = lines[1:]
        # Remove closing fence
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)

    # Find the outermost JSON object
    start = text.find("{")
    end = text.rfind("}") + 1
    if start == -1 or end == 0:
        raise ValueError(f"No JSON object found in LLM response. Raw: {raw[:200]}")

    json_str = text[start:end]
    parsed = json.loads(json_str)
    return _post_process(parsed, is_lab_only)


def _post_process(data: Dict[str, Any], is_lab_only: bool = False) -> Dict[str, Any]:
    """
    Deterministic post-processing fixes applied after LLM JSON is parsed:
      1. Normalize date fields to ISO YYYY-MM-DD format.
      2. Remove 'NOT_FOUND' entries from array fields (diagnosis, procedures).
      3. Trim hospital_name to just the institution name (strip address).
      4. Remove lab-test-name entries from medications array.
      5. For lab-only docs: force discharge_condition/admission/hospital_course to NOT_FOUND
         and clear diagnosis list (lab reports don't produce clinical diagnoses).
    """
    import re
    from calendar import month_abbr

    MONTH_MAP = {m.lower(): f"{i:02d}" for i, m in enumerate(month_abbr) if m}

    DATE_FIELDS = ("admission_date", "discharge_date")
    # Patterns: DD-MM-YYYY, DD/MM/YYYY, DD.MM.YYYY
    _DD_MM_YYYY = re.compile(
        r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$"
    )
    # Pattern: DD Mon YYYY or DD Month YYYY
    _DD_MON_YYYY = re.compile(
        r"^(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})$"
    )

    def to_iso(val: str) -> str:
        val = val.strip()
        m = _DD_MM_YYYY.match(val)
        if m:
            dd, mm, yyyy = m.groups()
            return f"{yyyy}-{int(mm):02d}-{int(dd):02d}"
        m = _DD_MON_YYYY.match(val)
        if m:
            dd, mon, yyyy = m.groups()
            mm = MONTH_MAP.get(mon.lower()[:3])
            if mm:
                return f"{yyyy}-{mm}-{int(dd):02d}"
        return val  # already ISO or unknown format

    # 1. Normalize date fields
    for field in DATE_FIELDS:
        val = data.get(field, "NOT_FOUND")
        if val and val != "NOT_FOUND":
            data[field] = to_iso(val)

    # 2. Remove NOT_FOUND strings from array fields
    for field in ("diagnosis", "procedures"):
        arr = data.get(field)
        if isinstance(arr, list):
            data[field] = [x for x in arr
                           if isinstance(x, str) and x.strip().upper() != "NOT_FOUND" and x.strip()]

    # 3. Trim hospital_name — keep only the part before the first comma+city/PIN
    hosp = data.get("hospital_name", "")
    if hosp and hosp != "NOT_FOUND":
        # If there's a street address (long string with commas + digits), trim at first comma
        parts = hosp.split(",")
        if len(parts) > 1 and len(hosp) > 60:
            data["hospital_name"] = parts[0].strip()

    # 4. Remove lab-test-name entries from medications
    LAB_TEST_SUFFIXES = ("serum", "plasma", "urine", "assay", "panel",
                         "screen", "test", "level", "count", "ratio",
                         "high sensitive", "sensitive")
    LAB_TEST_NAMES = {"troponin", "cbc", "cmp", "hba1c", "creatinine",
                      "glucose", "cholesterol", "triglycerides", "albumin result",
                      "bilirubin", "sodium", "potassium", "calcium"}
    meds = data.get("medications", [])
    if isinstance(meds, list):
        cleaned_meds = []
        for med in meds:
            if isinstance(med, dict):
                name = med.get("medicine_name", "").lower()
                is_lab = (
                    any(name.endswith(s) for s in LAB_TEST_SUFFIXES) or
                    any(lab in name for lab in LAB_TEST_NAMES)
                )
                if not is_lab:
                    cleaned_meds.append(med)
            else:
                cleaned_meds.append(med)
        data["medications"] = cleaned_meds

    # 5. For lab-only documents: enforce NOT_FOUND on discharge-specific fields
    #    and clear diagnosis (lab reports don't produce clinical diagnoses)
    if is_lab_only:
        FORCE_NOT_FOUND = (
            "discharge_condition",
            "hospital_course",
            "treatment_summary",
            "admission_date",
        )
        for field in FORCE_NOT_FOUND:
            data[field] = "NOT_FOUND"
        # Clear diagnosis — test panel names are not patient diagnoses
        data["diagnosis"] = []
        logger.debug("L4 post-process: lab-only mode — cleared discharge fields and diagnosis.")

    logger.debug("L4 post-processing complete: dates normalized, arrays cleaned.")
    return data

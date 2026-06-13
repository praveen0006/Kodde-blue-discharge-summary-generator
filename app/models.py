"""
Pydantic v2 data schemas for the BLU+ pipeline.
Covers request contracts, internal data-flow types, and response payloads.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, List, Optional

from pydantic import BaseModel, Field


# ──────────────────────────────────────────────
# Enumerations
# ──────────────────────────────────────────────

class JobStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    COMPLETE = "complete"
    FAILED = "failed"


class ConflictSeverity(str, Enum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


class DocumentCategory(str, Enum):
    ADMISSION_NOTES = "admission_notes"
    NURSING_NOTES = "nursing_notes"
    LAB_REPORTS = "lab_reports"
    RADIOLOGY_REPORTS = "radiology_reports"
    DISCHARGE_CARD = "discharge_card"
    PRESCRIPTION = "prescription"
    PROGRESS_NOTES = "progress_notes"
    OTHER_MEDICAL = "other_medical"


# ──────────────────────────────────────────────
# API Request Contracts
# ──────────────────────────────────────────────

class DocumentInput(BaseModel):
    """Single document supplied by the caller as base64-encoded bytes."""
    file_name: str = Field(..., description="Original filename (e.g. admission_notes.pdf)")
    content_b64: str = Field(..., description="Base64-encoded raw file bytes")
    doc_type_hint: Optional[str] = Field(
        None,
        description="Optional caller hint for document category (may be overridden by L2 classifier)",
    )


class GenerateRequest(BaseModel):
    """POST /api/v1/discharge-summary/generate request body."""
    documents: List[DocumentInput] = Field(..., min_length=1)
    sync: bool = Field(
        True,
        description=(
            "If true, block until the job completes and return the full result inline. "
            "If false, return 202 Accepted with a job_id for polling."
        ),
    )
    patient_id_hint: Optional[str] = Field(None, description="Optional patient identifier hint")


# ──────────────────────────────────────────────
# Internal Pipeline Data-Flow Types
# ──────────────────────────────────────────────

class DocumentBlock(BaseModel):
    """Output of L1 — raw text from a single document."""
    file_name: str
    source_type: str   # e.g. "digital_pdf", "scanned_pdf", "image"
    raw_text: str


class ClassifiedBlock(DocumentBlock):
    """Output of L2 — DocumentBlock annotated with a clinical category."""
    category: DocumentCategory


class EntityBundle(BaseModel):
    """Output of L3 — extracted clinical entities across all documents."""
    diseases: List[str] = Field(default_factory=list)
    chemicals: List[str] = Field(default_factory=list)
    procedures: List[str] = Field(default_factory=list)
    body_parts: List[str] = Field(default_factory=list)
    lab_values: List[str] = Field(default_factory=list)
    scispacy_used: bool = False


# ──────────────────────────────────────────────
# Validation Output Types
# ──────────────────────────────────────────────

class ConflictEntry(BaseModel):
    field: str
    severity: ConflictSeverity
    rule: str
    message: str
    source_document: Optional[str] = None
    confidence_impact: float


class WarningEntry(BaseModel):
    field: str
    severity: ConflictSeverity
    rule: str
    message: str


class ValidationResult(BaseModel):
    confidence_score: float
    requires_review: bool
    conflicts: List[ConflictEntry] = Field(default_factory=list)
    warnings: List[WarningEntry] = Field(default_factory=list)


# ──────────────────────────────────────────────
# Response Payload
# ──────────────────────────────────────────────

class MedicationEntry(BaseModel):
    medicine_name: str
    dosage: str
    frequency: str
    duration: str


class StructuredDischargeData(BaseModel):
    """Clinical fields synthesised by L4 and validated by L5."""
    patient_name: str = "NOT_FOUND"
    patient_id: str = "NOT_FOUND"
    hospital_name: str = "NOT_FOUND"
    doctor_name: str = "NOT_FOUND"
    admission_date: str = "NOT_FOUND"
    discharge_date: str = "NOT_FOUND"
    diagnosis: List[str] = Field(default_factory=list)
    procedures: List[str] = Field(default_factory=list)
    medications: List[MedicationEntry] = Field(default_factory=list)
    lab_summary: str = "NOT_FOUND"
    treatment_summary: str = "NOT_FOUND"
    hospital_course: str = "NOT_FOUND"
    discharge_condition: str = "NOT_FOUND"
    follow_up_instructions: str = "NOT_FOUND"
    dietary_recommendations: str = "NOT_FOUND"
    generated_discharge_summary: str = "NOT_FOUND"


class JobMeta(BaseModel):
    job_id: str
    processing_time_ms: int
    model_used: str
    ollama_available: bool
    scispacy_used: bool
    documents_processed: int


class DischargeResult(BaseModel):
    """Full verified output payload — matches PRD §3."""
    structured_data: StructuredDischargeData
    validation: ValidationResult
    meta: JobMeta


# ──────────────────────────────────────────────
# Job State (persisted to disk)
# ──────────────────────────────────────────────

class JobRecord(BaseModel):
    job_id: str
    status: JobStatus
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    patient_id_hint: Optional[str] = None
    result: Optional[DischargeResult] = None
    error: Optional[str] = None


# ──────────────────────────────────────────────
# API Response Wrappers
# ──────────────────────────────────────────────

class AcceptedResponse(BaseModel):
    """202 response for async mode."""
    job_id: str
    status: JobStatus = JobStatus.QUEUED
    message: str = "Job enqueued. Poll GET /jobs/{job_id}/result for completion."


class JobStatusResponse(BaseModel):
    job_id: str
    status: JobStatus
    created_at: datetime
    updated_at: datetime
    error: Optional[str] = None


class HealthResponse(BaseModel):
    ollama_available: bool
    ram_usage_gb: float
    ram_ceiling_gb: float
    queue_depth: int
    active_workers: int

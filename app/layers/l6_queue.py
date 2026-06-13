"""
L6 — Async Job Queue Engine

Responsibilities:
  - Maintain a global asyncio.Queue (maxsize=MAX_CONCURRENT_JOBS=5)
  - Background asyncio worker: dequeue → run L1→L2→L3→L4→L5 → persist result
  - Job state stored as JSON files in JOBS_DIR/{job_id}.json
  - enqueue_job(): creates job record, enqueues, returns job_id
  - get_job_result(): reads persisted JSON from disk
  - get_job_status(): lightweight status-only read
  - Sync mode: await job completion with timeout and return result inline
"""
from __future__ import annotations

import asyncio
import json
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from app.config import (
    JOBS_DIR,
    MAX_CONCURRENT_JOBS,
    SYNC_POLL_INTERVAL,
    SYNC_TIMEOUT,
)
from app.models import (
    ClassifiedBlock,
    DischargeResult,
    DocumentInput,
    EntityBundle,
    GenerateRequest,
    JobMeta,
    JobRecord,
    JobStatus,
    MedicationEntry,
    StructuredDischargeData,
    ValidationResult,
)
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Global queue and worker state
# ─────────────────────────────────────────────────────────────────────────────
_job_queue: asyncio.Queue = asyncio.Queue(maxsize=MAX_CONCURRENT_JOBS)
_active_workers: int = 0
_ollama_available: bool = False  # set by lifespan health check


def set_ollama_status(available: bool):
    global _ollama_available
    _ollama_available = available


def get_ollama_status() -> bool:
    return _ollama_available


def get_queue_depth() -> int:
    return _job_queue.qsize()


def get_active_workers() -> int:
    return _active_workers


# ─────────────────────────────────────────────────────────────────────────────
# Job persistence helpers
# ─────────────────────────────────────────────────────────────────────────────

def _job_path(job_id: str) -> Path:
    return JOBS_DIR / f"{job_id}.json"


def _save_job(record: JobRecord):
    """Persist job record to disk as JSON."""
    record.updated_at = datetime.utcnow()
    path = _job_path(record.job_id)
    with open(path, "w", encoding="utf-8") as f:
        f.write(record.model_dump_json(indent=2))


def _load_job(job_id: str) -> Optional[JobRecord]:
    """Load a job record from disk. Returns None if not found."""
    path = _job_path(job_id)
    if not path.exists():
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return JobRecord.model_validate(data)
    except Exception as exc:
        logger.error("Failed to load job %s: %s", job_id, exc)
        return None


# ─────────────────────────────────────────────────────────────────────────────
# Public API
# ─────────────────────────────────────────────────────────────────────────────

async def enqueue_job(request: GenerateRequest) -> str:
    """
    Create a new job record, persist it, enqueue for processing.
    Returns the job_id string.
    Raises asyncio.QueueFull if queue is at MAX_CONCURRENT_JOBS capacity.
    """
    job_id = str(uuid.uuid4())
    record = JobRecord(
        job_id=job_id,
        status=JobStatus.QUEUED,
        patient_id_hint=request.patient_id_hint,
    )
    _save_job(record)
    logger.info("Job %s created and persisted.", job_id)

    await _job_queue.put((job_id, request))
    logger.info("Job %s enqueued. Queue depth: %d", job_id, _job_queue.qsize())

    return job_id


async def enqueue_job_sync(request: GenerateRequest) -> DischargeResult:
    """
    Enqueue a job and block until completion (sync=true mode).
    Polls disk state every SYNC_POLL_INTERVAL seconds.
    Raises TimeoutError if job does not complete within SYNC_TIMEOUT seconds.
    """
    job_id = await enqueue_job(request)
    elapsed = 0.0

    while elapsed < SYNC_TIMEOUT:
        await asyncio.sleep(SYNC_POLL_INTERVAL)
        elapsed += SYNC_POLL_INTERVAL

        record = _load_job(job_id)
        if record is None:
            raise RuntimeError(f"Job {job_id} record disappeared from disk.")

        if record.status == JobStatus.COMPLETE:
            logger.info("Sync job %s completed in %.1fs", job_id, elapsed)
            return record.result

        if record.status == JobStatus.FAILED:
            raise RuntimeError(f"Job {job_id} failed: {record.error}")

    raise TimeoutError(
        f"Sync job {job_id} did not complete within {SYNC_TIMEOUT}s."
    )


def get_job_status(job_id: str) -> Optional[JobRecord]:
    """Lightweight status-only read from disk."""
    return _load_job(job_id)


def get_job_result(job_id: str) -> Optional[DischargeResult]:
    """Read full result from disk if job is complete."""
    record = _load_job(job_id)
    if record and record.status == JobStatus.COMPLETE:
        return record.result
    return None


# ─────────────────────────────────────────────────────────────────────────────
# Background worker
# ─────────────────────────────────────────────────────────────────────────────

async def run_worker():
    """
    Async worker coroutine — runs forever, dequeues and processes jobs.
    Started by the FastAPI lifespan. Multiple workers can run concurrently.
    """
    global _active_workers
    logger.info("Job queue worker started.")

    while True:
        try:
            job_id, request = await _job_queue.get()
            _active_workers += 1
            logger.info("Worker picked up job %s. Active workers: %d", job_id, _active_workers)
            try:
                await _process_job(job_id, request)
            except Exception as exc:
                logger.error("Job %s failed with unhandled exception: %s", job_id, exc, exc_info=True)
                record = _load_job(job_id) or JobRecord(
                    job_id=job_id, status=JobStatus.FAILED
                )
                record.status = JobStatus.FAILED
                record.error = str(exc)
                _save_job(record)
            finally:
                _active_workers -= 1
                _job_queue.task_done()
                logger.info("Job %s done. Active workers: %d", job_id, _active_workers)
        except asyncio.CancelledError:
            logger.info("Worker coroutine cancelled — shutting down.")
            break
        except Exception as exc:
            logger.error("Worker loop error: %s", exc, exc_info=True)
            await asyncio.sleep(1)


async def _process_job(job_id: str, request: GenerateRequest):
    """
    Execute the full L1→L2→L3→L4→L5 pipeline for a single job.
    Persists status updates at each stage.
    """
    # Mark as processing
    record = _load_job(job_id)
    record.status = JobStatus.PROCESSING
    _save_job(record)

    start_ms = int(time.time() * 1000)

    # Import layers here to avoid circular import issues and delay heavy imports
    from app.layers.l1_ingestion import ingest_documents
    from app.layers.l2_classification import classify_documents
    from app.layers.l3_ner import extract_entities
    from app.layers.l4_synthesis import synthesise
    from app.layers.l5_validation import validate

    # ── L1: Ingestion ────────────────────────────────────────────────────────
    logger.info("Job %s — L1 Ingestion", job_id)
    blocks = await asyncio.to_thread(ingest_documents, request.documents)

    # ── L2: Classification ───────────────────────────────────────────────────
    logger.info("Job %s — L2 Classification", job_id)
    classified_blocks = await asyncio.to_thread(classify_documents, blocks)

    # ── L3: NER ─────────────────────────────────────────────────────────────
    logger.info("Job %s — L3 NER", job_id)
    entities: EntityBundle = await asyncio.to_thread(
        extract_entities, classified_blocks
    )

    # ── L4: LLM Synthesis ────────────────────────────────────────────────────
    if not _ollama_available:
        raise RuntimeError("Ollama service is unavailable. Cannot synthesise.")

    logger.info("Job %s — L4 Synthesis", job_id)
    structured_data_dict, model_used = await asyncio.to_thread(
        synthesise, classified_blocks, entities, request.patient_id_hint
    )

    # ── L5: Validation ───────────────────────────────────────────────────────
    logger.info("Job %s — L5 Validation", job_id)
    validation: ValidationResult = await asyncio.to_thread(
        validate, structured_data_dict, classified_blocks, entities
    )

    # ── Assemble final result ────────────────────────────────────────────────
    elapsed_ms = int(time.time() * 1000) - start_ms
    structured_data = _coerce_structured_data(structured_data_dict)

    result = DischargeResult(
        structured_data=structured_data,
        validation=validation,
        meta=JobMeta(
            job_id=job_id,
            processing_time_ms=elapsed_ms,
            model_used=model_used,
            ollama_available=_ollama_available,
            scispacy_used=entities.scispacy_used,
            documents_processed=len(blocks),
        ),
    )

    record.status = JobStatus.COMPLETE
    record.result = result
    _save_job(record)
    logger.info("Job %s complete in %dms.", job_id, elapsed_ms)


def _coerce_structured_data(raw: dict) -> StructuredDischargeData:
    """
    Safely coerce the raw LLM dict into a StructuredDischargeData model.
    Any extra keys are dropped; missing keys get NOT_FOUND defaults.
    """
    # Coerce medications list
    meds_raw = raw.get("medications", [])
    medications = []
    if isinstance(meds_raw, list):
        for m in meds_raw:
            if isinstance(m, dict):
                medications.append(
                    MedicationEntry(
                        medicine_name=str(m.get("medicine_name", "NOT_FOUND")),
                        dosage=str(m.get("dosage", "NOT_FOUND")),
                        frequency=str(m.get("frequency", "NOT_FOUND")),
                        duration=str(m.get("duration", "NOT_FOUND")),
                    )
                )

    # Coerce list fields
    def _to_str_list(val) -> list[str]:
        if isinstance(val, list):
            return [str(v) for v in val if v]
        if val and str(val) not in ("NOT_FOUND", ""):
            return [str(val)]
        return []

    return StructuredDischargeData(
        patient_name=str(raw.get("patient_name", "NOT_FOUND")),
        patient_id=str(raw.get("patient_id", "NOT_FOUND")),
        hospital_name=str(raw.get("hospital_name", "NOT_FOUND")),
        doctor_name=str(raw.get("doctor_name", "NOT_FOUND")),
        admission_date=str(raw.get("admission_date", "NOT_FOUND")),
        discharge_date=str(raw.get("discharge_date", "NOT_FOUND")),
        diagnosis=_to_str_list(raw.get("diagnosis", [])),
        procedures=_to_str_list(raw.get("procedures", [])),
        medications=medications,
        lab_summary=str(raw.get("lab_summary", "NOT_FOUND")),
        treatment_summary=str(raw.get("treatment_summary", "NOT_FOUND")),
        hospital_course=str(raw.get("hospital_course", "NOT_FOUND")),
        discharge_condition=str(raw.get("discharge_condition", "NOT_FOUND")),
        follow_up_instructions=str(raw.get("follow_up_instructions", "NOT_FOUND")),
        dietary_recommendations=str(raw.get("dietary_recommendations", "NOT_FOUND")),
        generated_discharge_summary=str(raw.get("generated_discharge_summary", "NOT_FOUND")),
    )

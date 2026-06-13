"""
FastAPI Gateway — BLU+ Local AI Discharge Summary Generator

Endpoints:
  POST /api/v1/discharge-summary/generate         → sync or async processing
  GET  /api/v1/discharge-summary/jobs/{job_id}/result  → full result payload
  GET  /api/v1/discharge-summary/jobs/{job_id}/status  → lightweight status
  GET  /health                                     → system health snapshot

Lifespan:
  - Ping Ollama on startup; set global availability flag
  - Start asyncio queue worker(s)
  - Start psutil memory guard daemon thread
  - Graceful shutdown on teardown
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, status
from fastapi.responses import JSONResponse

from app.config import (
    OLLAMA_CONNECT_TIMEOUT,
    OLLAMA_TAGS_URL,
    RAM_CEILING_BYTES,
)
from app.layers.l6_queue import (
    enqueue_job,
    enqueue_job_sync,
    get_active_workers,
    get_job_result,
    get_job_status,
    get_ollama_status,
    get_queue_depth,
    run_worker,
    set_ollama_status,
)
from app.models import (
    AcceptedResponse,
    DischargeResult,
    GenerateRequest,
    HealthResponse,
    JobStatus,
    JobStatusResponse,
)
from app.utils.logging_config import get_logger
from app.utils.memory_guard import (
    get_current_ram_gb,
    start_memory_guard,
    stop_memory_guard,
)

logger = get_logger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
# Lifespan — startup / shutdown
# ─────────────────────────────────────────────────────────────────────────────

_worker_tasks: list[asyncio.Task] = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    """FastAPI lifespan: boot → yield → teardown."""
    # ── Startup ──────────────────────────────────────────────────────────────
    logger.info("BLU+ Gateway starting up...")

    # 1. Ping Ollama
    ollama_ok = await _ping_ollama()
    set_ollama_status(ollama_ok)
    if ollama_ok:
        logger.info("Ollama health check PASSED.")
    else:
        logger.warning(
            "Ollama health check FAILED — all /generate calls will return 503 "
            "until Ollama becomes available."
        )

    # 2. Start background job worker(s)
    #    One worker is sufficient; add more here for higher throughput
    task = asyncio.create_task(run_worker(), name="job_worker_0")
    _worker_tasks.append(task)
    logger.info("Job queue worker started.")

    # 3. Start RAM guard
    start_memory_guard()
    logger.info("MemoryGuard daemon started.")

    yield  # ← application runs here

    # ── Shutdown ─────────────────────────────────────────────────────────────
    logger.info("BLU+ Gateway shutting down...")
    for task in _worker_tasks:
        task.cancel()
    await asyncio.gather(*_worker_tasks, return_exceptions=True)
    stop_memory_guard()
    logger.info("Shutdown complete.")


# ─────────────────────────────────────────────────────────────────────────────
# App initialisation
# ─────────────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="BLU+ Local AI Discharge Summary Generator",
    description=(
        "Fully offline, CPU-bound clinical discharge summary pipeline. "
        "Air-gapped. Peak RAM ≤ 4 GB. Powered by Ollama + scispaCy."
    ),
    version="2.0.0",
    lifespan=lifespan,
)


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@app.post(
    "/api/v1/discharge-summary/generate",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Generate a discharge summary (sync or async)",
    tags=["Discharge Summary"],
)
async def generate(request: GenerateRequest):
    """
    Submit documents for discharge summary generation.

    - **sync=true** (default): blocks until complete, returns full DischargeResult inline.
    - **sync=false**: returns 202 Accepted immediately with a `job_id` for polling.
    """
    # Safety gate — block if Ollama is down
    if not get_ollama_status():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "OLLAMA_UNAVAILABLE",
                "message": (
                    "Ollama service is not reachable. Ensure Ollama is running "
                    "and models are pulled before submitting jobs."
                ),
            },
        )

    # Safety gate — memory ceiling
    from app.utils.memory_guard import ram_ceiling_breached
    if ram_ceiling_breached.is_set():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "error": "RAM_CEILING_BREACH",
                "message": "System RAM usage has exceeded the 4 GB ceiling. No new jobs accepted.",
            },
        )

    if request.sync:
        # ── Synchronous mode: block and return full result ──────────────────
        logger.info("Sync job requested for patient_id_hint=%s", request.patient_id_hint)
        try:
            result: DischargeResult = await enqueue_job_sync(request)
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content=result.model_dump(),
            )
        except TimeoutError as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail={"error": "SYNC_TIMEOUT", "message": str(exc)},
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail={"error": "JOB_FAILED", "message": str(exc)},
            )
    else:
        # ── Async mode: return 202 with job_id immediately ──────────────────
        try:
            job_id = await enqueue_job(request)
        except asyncio.QueueFull:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail={
                    "error": "QUEUE_FULL",
                    "message": f"Job queue is at capacity ({get_queue_depth()} jobs). Retry later.",
                },
            )
        return JSONResponse(
            status_code=status.HTTP_202_ACCEPTED,
            content=AcceptedResponse(job_id=job_id).model_dump(),
        )


@app.get(
    "/api/v1/discharge-summary/jobs/{job_id}/result",
    response_model=DischargeResult,
    summary="Retrieve the full result for a completed job",
    tags=["Discharge Summary"],
)
async def get_result(job_id: str):
    """
    Returns the full `DischargeResult` payload for a completed job.
    Returns 404 if job not found, 202 if still processing.
    """
    record = get_job_status(job_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "JOB_NOT_FOUND", "message": f"No job found with id '{job_id}'."},
        )

    if record.status == JobStatus.COMPLETE:
        return record.result

    if record.status == JobStatus.FAILED:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={"error": "JOB_FAILED", "message": record.error or "Unknown failure"},
        )

    # Still queued or processing
    return JSONResponse(
        status_code=status.HTTP_202_ACCEPTED,
        content={
            "job_id": job_id,
            "status": record.status.value,
            "message": "Job is still processing. Poll again shortly.",
        },
    )


@app.get(
    "/api/v1/discharge-summary/jobs/{job_id}/status",
    response_model=JobStatusResponse,
    summary="Lightweight status-only check for a job",
    tags=["Discharge Summary"],
)
async def get_status(job_id: str):
    """Returns job status without loading the full result payload."""
    record = get_job_status(job_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": "JOB_NOT_FOUND", "message": f"No job found with id '{job_id}'."},
        )
    return JobStatusResponse(
        job_id=record.job_id,
        status=record.status,
        created_at=record.created_at,
        updated_at=record.updated_at,
        error=record.error,
    )


@app.get(
    "/health",
    response_model=HealthResponse,
    summary="System health and resource snapshot",
    tags=["System"],
)
async def health():
    """
    Returns:
    - Ollama availability
    - Current RAM usage vs ceiling
    - Job queue depth and active worker count
    """
    return HealthResponse(
        ollama_available=get_ollama_status(),
        ram_usage_gb=round(get_current_ram_gb(), 3),
        ram_ceiling_gb=round(RAM_CEILING_BYTES / (1024 ** 3), 2),
        queue_depth=get_queue_depth(),
        active_workers=get_active_workers(),
    )


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _ping_ollama() -> bool:
    """
    Health-check Ollama by calling GET /api/tags.
    Returns True if reachable, False otherwise.
    """
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(OLLAMA_CONNECT_TIMEOUT)
        ) as client:
            resp = await client.get(OLLAMA_TAGS_URL)
            return resp.status_code == 200
    except Exception as exc:
        logger.warning("Ollama ping failed: %s", exc)
        return False

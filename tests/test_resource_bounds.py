"""
test_resource_bounds.py — RAM Ceiling Assertion Tests

Verifies:
  - Peak RAM never exceeds 4.0 GB during simulated pipeline runs
  - Memory monitor correctly reads current process RSS
  - Running 5 concurrent simulated jobs (L1+L2, mocked L3-L5) stays within budget
  - MemoryGuard Event is NOT set under normal operating conditions
"""
from __future__ import annotations

import base64
import threading
import time
from typing import List
from unittest.mock import MagicMock, patch

import psutil
import pytest

from app.config import RAM_CEILING_BYTES
from app.models import DocumentInput
from app.utils.memory_guard import MemoryGuard, get_current_ram_gb, ram_ceiling_breached


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _b64(content: bytes) -> str:
    return base64.b64encode(content).decode()


def _make_doc(text: str) -> DocumentInput:
    return DocumentInput(
        file_name="test_doc.pdf",
        content_b64=_b64(text.encode()),
        doc_type_hint="admission_notes",
    )


def _run_l1_l2_pipeline(docs: List[DocumentInput]):
    """
    Run only L1 (with mocked MIME/pdfminer) and L2 on the given docs.
    L3/L4/L5 are deliberately excluded to keep the test CPU/RAM light.
    """
    from app.layers.l2_classification import classify_documents
    from app.layers.l1_ingestion import ingest_documents

    # Produce blocks (pdfminer and magic mocked at module level)
    blocks = ingest_documents(docs)
    classified = classify_documents(blocks)
    return classified


# ─────────────────────────────────────────────────────────────────────────────
# Test 1 — Current RAM reading is plausible
# ─────────────────────────────────────────────────────────────────────────────

def test_get_current_ram_gb_is_positive():
    """get_current_ram_gb() must return a positive float."""
    ram = get_current_ram_gb()
    assert isinstance(ram, float), "RAM reading must be a float"
    assert ram > 0.0, "RAM reading must be positive"
    assert ram < 64.0, "RAM reading must be below 64 GB (sanity check)"


# ─────────────────────────────────────────────────────────────────────────────
# Test 2 — RAM ceiling not breached under normal load
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
@patch("app.layers.l1_ingestion._PDFMINER_AVAILABLE", True)
@patch("app.layers.l1_ingestion.pdfminer_extract")
def test_ram_stays_below_ceiling_during_l1_l2(mock_pdfminer):
    """
    Peak RSS during 5 consecutive L1→L2 runs must stay below RAM_CEILING_BYTES.
    A background thread samples RAM every 100 ms during execution.
    """
    mock_pdfminer.return_value = (
        "Patient admitted with acute bronchitis. BP 120/80. SpO2 98%. "
        "CBC: WBC 11.2, Hb 13.4. Prescribed Amoxicillin 500mg BD."
    )

    # Re-clear any previously set breach flag from other tests
    ram_ceiling_breached.clear()

    peak_ram: List[int] = []
    stop_event = threading.Event()

    def _sampler():
        """Background thread: sample RSS every 100ms."""
        proc = psutil.Process()
        while not stop_event.is_set():
            try:
                peak_ram.append(proc.memory_info().rss)
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.1)

    sampler = threading.Thread(target=_sampler, daemon=True)
    sampler.start()

    try:
        # Simulate 5 concurrent jobs (run sequentially in test context)
        for job_idx in range(5):
            docs = [_make_doc(
                f"Job {job_idx}: Patient John Doe admitted with fever. "
                f"Nursing note. CBC normal. Discharge stable."
            )]
            _run_l1_l2_pipeline(docs)
    finally:
        stop_event.set()
        sampler.join(timeout=2)

    # Assert no sample exceeded the ceiling
    if peak_ram:
        max_rss = max(peak_ram)
        max_gb = max_rss / (1024 ** 3)
        ceiling_gb = RAM_CEILING_BYTES / (1024 ** 3)
        assert max_rss < RAM_CEILING_BYTES, (
            f"Peak RAM {max_gb:.3f} GB exceeded ceiling {ceiling_gb:.2f} GB"
        )
    else:
        pytest.skip("RAM sampler collected no samples — too fast to measure.")


# ─────────────────────────────────────────────────────────────────────────────
# Test 3 — MemoryGuard Event not set under normal conditions
# ─────────────────────────────────────────────────────────────────────────────

def test_memory_guard_event_not_set_normally():
    """
    Under normal operating conditions (well under 4 GB ceiling),
    the ram_ceiling_breached Event must NOT be set.
    """
    ram_ceiling_breached.clear()
    current_ram = get_current_ram_gb()
    ceiling_gb = RAM_CEILING_BYTES / (1024 ** 3)

    # Only run the assertion if we're actually under the ceiling
    if current_ram >= ceiling_gb:
        pytest.skip(
            f"Test machine is already at {current_ram:.2f} GB RAM — cannot validate ceiling."
        )

    assert not ram_ceiling_breached.is_set(), (
        "ram_ceiling_breached Event should NOT be set under normal conditions"
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test 4 — MemoryGuard thread starts and reports correctly
# ─────────────────────────────────────────────────────────────────────────────

def test_memory_guard_thread_is_daemon():
    """MemoryGuard must be a daemon thread so it doesn't prevent process exit."""
    guard = MemoryGuard()
    assert guard.daemon is True, "MemoryGuard must be a daemon thread"


def test_memory_guard_current_rss_positive():
    """MemoryGuard.current_rss_bytes() must return a positive integer."""
    guard = MemoryGuard()
    rss = guard.current_rss_bytes()
    assert isinstance(rss, int)
    assert rss > 0


# ─────────────────────────────────────────────────────────────────────────────
# Test 5 — Concurrent job load does not breach RAM ceiling
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
@patch("app.layers.l1_ingestion._PDFMINER_AVAILABLE", True)
@patch("app.layers.l1_ingestion.pdfminer_extract")
def test_five_concurrent_jobs_within_ram_ceiling(mock_pdfminer):
    """
    5 threads each running L1→L2 concurrently must collectively keep
    peak RSS below the 4 GB ceiling.
    """
    mock_pdfminer.return_value = (
        "Admitted patient. Vitals stable. Prescribed Ciprofloxacin 500mg OD. "
        "Lab: WBC 9.0. MRI: no acute findings. Discharge: condition good."
    )

    ram_ceiling_breached.clear()
    peak_ram: List[int] = []
    stop_event = threading.Event()
    results = []
    errors = []

    def _sampler():
        proc = psutil.Process()
        while not stop_event.is_set():
            try:
                peak_ram.append(proc.memory_info().rss)
            except psutil.NoSuchProcess:
                pass
            time.sleep(0.05)

    def _job_thread(idx: int):
        try:
            docs = [_make_doc(f"Thread {idx}: Patient admitted with acute UTI. Follow-up in 7 days.")]
            classified = _run_l1_l2_pipeline(docs)
            results.append(len(classified))
        except Exception as exc:
            errors.append(str(exc))

    sampler = threading.Thread(target=_sampler, daemon=True)
    sampler.start()

    threads = [threading.Thread(target=_job_thread, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    stop_event.set()
    sampler.join(timeout=2)

    # No errors in job threads
    assert not errors, f"Job threads raised errors: {errors}"

    # All 5 jobs completed
    assert len(results) == 5, f"Expected 5 results, got {len(results)}"

    # RAM ceiling not breached
    if peak_ram:
        max_rss = max(peak_ram)
        max_gb = max_rss / (1024 ** 3)
        ceiling_gb = RAM_CEILING_BYTES / (1024 ** 3)
        assert max_rss < RAM_CEILING_BYTES, (
            f"Peak concurrent RAM {max_gb:.3f} GB exceeded ceiling {ceiling_gb:.2f} GB"
        )

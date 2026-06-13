/**
 * api.js — BLU+ API client
 * Typed fetch wrappers for the FastAPI backend (routed via Vite proxy).
 * Includes AbortController timeout and structured error extraction.
 */

const BASE = '/api/v1/discharge-summary'

// Default timeout for sync generation calls (Ollama can be slow on CPU)
// Multi-page PDFs need ~5-7 min on CPU — set to 12 min to be safe
const SYNC_TIMEOUT_MS = 720_000   // 12 minutes
const DEFAULT_TIMEOUT_MS = 15_000 // 15s for health / status calls

/* ─── helpers ────────────────────────────────────────────────── */

/**
 * fetch() with an AbortController timeout.
 */
async function fetchWithTimeout(url, options = {}, timeoutMs = DEFAULT_TIMEOUT_MS) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  try {
    const res = await fetch(url, { ...options, signal: controller.signal })
    return res
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`Request timed out after ${Math.round(timeoutMs / 1000)}s. The model is still processing — for large PDFs this is normal. Refresh and try uploading again.`)
    }
    // "Failed to fetch" → clearer message
    if (err.message === 'Failed to fetch' || err.message.includes('NetworkError')) {
      throw new Error('Cannot reach the BLU+ backend. Make sure uvicorn is running on port 8000.')
    }
    throw err
  } finally {
    clearTimeout(timer)
  }
}

/**
 * Extract a human-readable error message from a non-OK response.
 */
async function extractErrorMessage(res) {
  try {
    const body = await res.json()
    return (
      body?.detail?.message ||
      body?.detail ||
      body?.message ||
      `HTTP ${res.status} ${res.statusText}`
    )
  } catch {
    return `HTTP ${res.status} ${res.statusText}`
  }
}

/**
 * Convert a File object to a base64 string (data URL → strip prefix).
 */
export function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload  = () => resolve(reader.result.split(',')[1])
    reader.onerror = () => reject(new Error(`Failed to read file: ${file.name}`))
    reader.readAsDataURL(file)
  })
}

/* ─── API calls ──────────────────────────────────────────────── */

/**
 * POST /generate
 * sync=true  → blocks until complete, returns DischargeResult directly
 * sync=false → returns { job_id } immediately (202)
 */
export async function generateSummary(files, patientIdHint, sync = true) {
  // Encode all files in parallel
  const documents = await Promise.all(
    files.map(async (file) => ({
      file_name: file.name,
      content_b64: await fileToBase64(file),
      doc_type_hint: null,
    }))
  )

  const body = {
    documents,
    sync,
    patient_id_hint: patientIdHint?.trim() || null,
  }

  const res = await fetchWithTimeout(
    `${BASE}/generate`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    SYNC_TIMEOUT_MS
  )

  if (!res.ok) {
    const msg = await extractErrorMessage(res)
    // Specific friendly messages for known codes
    if (res.status === 503) throw new Error(`Service unavailable: ${msg}. Ensure Ollama is running (ollama serve).`)
    if (res.status === 429) throw new Error(`Queue full: ${msg}. Try again in a few seconds.`)
    if (res.status === 504) throw new Error(`Processing timed out: ${msg}.`)
    throw new Error(msg)
  }

  return res.json()
}

/**
 * GET /jobs/{job_id}/result
 */
export async function getJobResult(jobId) {
  const res = await fetchWithTimeout(`${BASE}/jobs/${jobId}/result`, {}, DEFAULT_TIMEOUT_MS)
  if (!res.ok) {
    throw new Error(await extractErrorMessage(res))
  }
  return res.json()
}

/**
 * GET /jobs/{job_id}/status
 */
export async function getJobStatus(jobId) {
  const res = await fetchWithTimeout(`${BASE}/jobs/${jobId}/status`, {}, DEFAULT_TIMEOUT_MS)
  if (!res.ok) return null
  return res.json()
}

/**
 * GET /health
 * Returns null on any error so the UI degrades gracefully.
 */
export async function getHealth() {
  try {
    const res = await fetchWithTimeout('/health', {}, DEFAULT_TIMEOUT_MS)
    if (!res.ok) return null
    return res.json()
  } catch {
    // Backend not reachable — return offline shape
    return { ollama_available: false, ram_usage_gb: 0, ram_ceiling_gb: 4.0, queue_depth: 0, active_workers: 0 }
  }
}

# BLU+ Local AI Discharge Summary Generator (v2.0)

> **Fully offline · CPU-only · Peak RAM ≤ 4 GB · Zero network egress**

A production-grade, air-gapped clinical pipeline that ingests multi-source hospital documents (digital PDFs, scanned images, handwritten notes) and synthesises a structured, validated JSON discharge summary using local open-source models.

---

## Architecture Overview

```
POST /generate
      │
      ▼
L6: FastAPI + asyncio.Queue (maxsize=5)
      │
      ▼
L1: OCR & Multi-Format Ingestion
    ├─ Digital PDF   → pdfminer.six
    └─ Scanned/Image → pdf2image + Pillow + pytesseract
      │
      ▼
L2: Document Classification (keyword scoring)
    7 categories: admission_notes, nursing_notes, lab_reports,
                  radiology_reports, discharge_card, prescription, progress_notes
      │
      ▼
L3: Clinical NER
    ├─ Primary  : scispaCy en_core_sci_sm
    └─ Fallback : icd10_keywords.json + rxnorm_keywords.json
      │
      ▼
L4: Ollama LLM Synthesis
    Model: qwen2.5:3b-instruct-q4_K_M → llama3.2:1b-instruct-q4_K_M
    Temperature: 0.1 · Format: json · Threads: 4 · Max tokens: 1200
      │
      ▼
L5: Deterministic Validation Engine
    Rule 1: Stop-Order Conflict Scan (HIGH)
    Rule 2: Missing Critical Fields  (MEDIUM)
    Rule 3: Date Chronology Check    (HIGH)
    Rule 4: Missed Diagnosis XRef    (MEDIUM)
      │
      ▼
GET /jobs/{job_id}/result → Verified DischargeResult JSON
```

---

## Hardware Requirements

| Constraint | Limit |
|---|---|
| RAM | ≤ 4.0 GB peak (monitored via psutil) |
| Compute | CPU-only (no GPU required) |
| Network | None (fully air-gapped) |
| Concurrent Jobs | Up to 5 (asyncio.Queue maxsize=5) |

---

## Prerequisites

### 1. Python 3.11+
```bash
python --version
```

### 2. Tesseract OCR (system binary)
**Windows:**
```powershell
winget install UB-Mannheim.TesseractOCR
# Then add to PATH or set in pytesseract:
# pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
```

### 3. Ollama (local LLM runtime)
```powershell
# Download from https://ollama.ai
# Then pull required models:
ollama pull qwen2.5:3b-instruct-q4_K_M
ollama pull llama3.2:1b-instruct-q4_K_M
ollama serve
```

### 4. Poppler (required by pdf2image on Windows)
Download from https://github.com/oschwartz10612/poppler-windows/releases and add `bin/` to PATH.

---

## Installation

```powershell
# 1. Navigate to project directory
cd "c:\Users\Akula\Downloads\medication analysis"

# 2. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 3. Install Python dependencies
pip install -r requirements.txt

# 4. (Optional) Install scispaCy model for best NER quality
pip install https://s3-us-west-2.amazonaws.com/ai2-s2-scispacy/releases/v0.5.4/en_core_sci_sm-0.5.4.tar.gz
```

---

## Running the Application

### 1. Run the Backend API Server

```powershell
# Ensure Ollama is running first: ollama serve
# Activate virtual environment and run uvicorn
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

API documentation is available at: [http://localhost:8000/docs](http://localhost:8000/docs)

### 2. Run the Frontend Dashboard

The frontend is built with React and Vite. To launch it:

```powershell
cd frontend
npm install
npm run dev
```

The frontend dashboard will be available at: [http://localhost:5173](http://localhost:5173)

---

## API Reference

### Health Check
```http
GET /health
```
```json
{
  "ollama_available": true,
  "ram_usage_gb": 1.234,
  "ram_ceiling_gb": 4.0,
  "queue_depth": 0,
  "active_workers": 0
}
```

---

### Generate Discharge Summary

```http
POST /api/v1/discharge-summary/generate
Content-Type: application/json
```

**Request body:**
```json
{
  "documents": [
    {
      "file_name": "admission_notes.pdf",
      "content_b64": "<base64-encoded-file-bytes>",
      "doc_type_hint": "admission_notes"
    }
  ],
  "sync": true,
  "patient_id_hint": "P99322"
}
```

- `sync: true` — blocks until complete and returns the full result inline (HTTP 200)
- `sync: false` — returns immediately with `job_id` (HTTP 202) for async polling

**Response (sync=true):**
```json
{
  "structured_data": {
    "patient_name": "Alan Turing",
    "admission_date": "2026-05-10",
    "discharge_date": "2026-05-15",
    "diagnosis": ["Acute Bronchitis"],
    "medications": [
      { "medicine_name": "Amoxicillin", "dosage": "500mg", "frequency": "BD", "duration": "7 Days" }
    ],
    "discharge_condition": "Stable",
    "generated_discharge_summary": "Patient Alan Turing was treated for Acute Bronchitis..."
  },
  "validation": {
    "confidence_score": 0.85,
    "requires_review": false,
    "conflicts": [],
    "warnings": []
  },
  "meta": {
    "job_id": "job_abc123",
    "processing_time_ms": 14200,
    "model_used": "qwen2.5:3b-instruct-q4_K_M",
    "ollama_available": true,
    "scispacy_used": true,
    "documents_processed": 1
  }
}
```

---

### Check Job Status (async mode)
```http
GET /api/v1/discharge-summary/jobs/{job_id}/status
```

### Retrieve Full Result (async mode)
```http
GET /api/v1/discharge-summary/jobs/{job_id}/result
```

---

## Running Tests

```powershell
# Activate virtual environment first
.\.venv\Scripts\Activate.ps1

# Run all tests
pytest tests/ -v --tb=short

# Run individual test suites
pytest tests/test_ingestion.py -v       # L1 routing and whitespace
pytest tests/test_validator.py -v       # L5 conflict rules and scoring
pytest tests/test_resource_bounds.py -v # RAM ceiling assertion
```

> **Note:** Tests run fully offline with mocked dependencies. No Ollama, no real PDFs, no network calls required.

---

## Validation Rules (L5)

| Rule | Severity | Trigger | Score Impact |
|---|---|---|---|
| `STOP_ORDER_CONFLICT` | HIGH | Active med near stop phrase within 40 words | −0.15 |
| `DATE_CHRONOLOGY_ERROR` | HIGH | discharge_date < admission_date | −0.15 |
| `MISSING_CRITICAL_FIELD` | MEDIUM | patient_name/admission_date/diagnosis/discharge_condition = NOT_FOUND | −0.05 |
| `POSSIBLE_MISSED_DIAGNOSIS` | MEDIUM | NER disease absent from generated diagnosis list | −0.05 |

- Base score: **1.0** · Floor: **0.40** · `requires_review = true` if any HIGH conflict

---

## Project Structure

```
medication analysis/
├── app/
│   ├── config.py           # All constants and thresholds
│   ├── models.py           # Pydantic v2 schemas
│   ├── main.py             # FastAPI app + lifespan
│   ├── layers/
│   │   ├── l1_ingestion.py     # OCR + multi-format ingestion
│   │   ├── l2_classification.py # Keyword document labeling
│   │   ├── l3_ner.py           # scispaCy NER + fallback
│   │   ├── l4_synthesis.py     # Ollama LLM synthesis
│   │   ├── l5_validation.py    # Deterministic validation
│   │   └── l6_queue.py         # asyncio job queue + persistence
│   └── utils/
│       ├── logging_config.py   # Structured logger factory
│       └── memory_guard.py     # psutil RAM ceiling monitor
├── data/
│   ├── icd10_keywords.json     # Disease/procedure fallback keywords
│   └── rxnorm_keywords.json    # Medication/chemical fallback keywords
├── frontend/                   # React + Vite frontend dashboard
│   ├── src/                    # Dashboard UI components & views
│   ├── package.json            # Frontend dependencies
│   └── index.html              # Frontend entry point
├── jobs/                       # Runtime job state (auto-created)
├── tests/
│   ├── test_ingestion.py
│   ├── test_validator.py
│   └── test_resource_bounds.py
├── requirements.txt
└── README.md
```

---


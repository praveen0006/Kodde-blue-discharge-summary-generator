"""
BLU+ Pipeline Central Configuration
All constants, thresholds, paths, and model names live here.
"""
import os
from pathlib import Path

# ──────────────────────────────────────────────
# Paths
# ──────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
JOBS_DIR = BASE_DIR / "jobs"
JOBS_DIR.mkdir(exist_ok=True)

ICD10_KEYWORDS_PATH = DATA_DIR / "icd10_keywords.json"
RXNORM_KEYWORDS_PATH = DATA_DIR / "rxnorm_keywords.json"

# ──────────────────────────────────────────────
# Ollama
# ──────────────────────────────────────────────
OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_GENERATE_URL = f"{OLLAMA_BASE_URL}/api/generate"
OLLAMA_TAGS_URL = f"{OLLAMA_BASE_URL}/api/tags"

PRIMARY_MODEL = "llama3.2:1b-instruct-q4_K_M"
FALLBACK_MODEL = "qwen2.5:3b-instruct-q4_K_M"

LLM_TEMPERATURE = 0.1
LLM_FORMAT = "json"
# num_ctx=16384: half KV cache (576 MB vs 1152 MB for 32768), 2× faster prefill on CPU.
# Total RAM: model (1834 MB) + KV (576 MB) + compute (150 MB) ≈ 2.6 GB — safe on 4 GB.
# Covers all 6 pages of a typical PDF within ~5-6 minutes on CPU.
LLM_OPTIONS = {"num_thread": 4, "num_predict": 1400, "num_ctx": 16384}

OLLAMA_CONNECT_TIMEOUT = 5.0   # seconds for health-check
OLLAMA_READ_TIMEOUT = 180.0    # seconds for generation — 3 min ceiling

# Maximum total characters of document text sent to the LLM prompt.
# 10000 chars ≈ 4000 tokens. With 16384 ctx: budget breakdown:
#   prompt (~800 tok) + document (~4000 tok) + output (1400 tok) = 6200 tok — well within 16384.
# At 30 tok/sec prefill: 4800 tok total input → ~160s prefill + ~230s output = ~6 min total.
MAX_DOCUMENT_CONTEXT_CHARS = 10000

# ──────────────────────────────────────────────
# Memory Guard
# ──────────────────────────────────────────────
RAM_CEILING_BYTES = 4.0 * 1024 ** 3   # 4.0 GB in bytes
RAM_POLL_INTERVAL = 2.0                # seconds

# ──────────────────────────────────────────────
# Job Queue
# ──────────────────────────────────────────────
MAX_CONCURRENT_JOBS = 5

# ──────────────────────────────────────────────
# Scoring / Validation
# ──────────────────────────────────────────────
BASE_CONFIDENCE_SCORE = 1.0
HIGH_CONFLICT_DEDUCTION = 0.15
MEDIUM_WARNING_DEDUCTION = 0.05
CONFIDENCE_FLOOR = 0.40

CRITICAL_FIELDS = ["patient_name", "admission_date", "primary_diagnosis", "discharge_condition"]

STOP_ORDER_PHRASES = [
    "discontinue", "discontinued", "stop", "stopped",
    "halted", "allergy", "allergic", "adverse reaction",
    "suspended", "withheld", "hold", "do not administer",
]
STOP_ORDER_WINDOW_WORDS = 40

# ──────────────────────────────────────────────
# scispaCy
# ──────────────────────────────────────────────
SCISPACY_MODEL = "en_core_sci_sm"

# ──────────────────────────────────────────────
# Sync mode timeout (seconds) — if sync=true, wait this long
# ──────────────────────────────────────────────
SYNC_POLL_INTERVAL = 1.0
SYNC_TIMEOUT = 720.0  # 12 min — must be >= OLLAMA_READ_TIMEOUT

"""
Quick Ollama generation probe — tests both models with a minimal prompt
and then tests with a large prompt to identify if size is the issue.
"""
import httpx
import json
import sys

OLLAMA_GENERATE_URL = "http://localhost:11434/api/generate"
PRIMARY_MODEL = "qwen2.5:3b-instruct-q4_K_M"
FALLBACK_MODEL = "llama3.2:1b-instruct-q4_K_M"

def probe_model(model: str, prompt: str, label: str = ""):
    print(f"\n{'='*60}")
    print(f"  Model : {model}")
    print(f"  Test  : {label}")
    print(f"  Prompt length: {len(prompt)} chars")
    print(f"{'='*60}")
    payload = {
        "model": model,
        "prompt": prompt,
        "format": "json",
        "stream": True,
        "options": {"num_thread": 4, "num_predict": 200, "temperature": 0.1},
    }
    try:
        accumulated = []
        with httpx.Client(timeout=httpx.Timeout(60.0)) as client:
            with client.stream("POST", OLLAMA_GENERATE_URL, json=payload) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    accumulated.append(chunk.get("response", ""))
                    if chunk.get("done"):
                        break
        result = "".join(accumulated)
        print(f"  [OK] Response ({len(result)} chars): {result[:200]}")
        return True
    except Exception as exc:
        print(f"  [FAIL] {type(exc).__name__}: {exc}")
        return False


# Test 1: minimal prompt
MINI_PROMPT = 'Output this exact JSON: {"status": "ok"}'

# Test 2: simulate a large clinical prompt (like Z615.pdf would produce)
LARGE_PROMPT = (
    "You are a clinical documentation assistant. Output ONLY valid JSON.\n\n"
    "=== HOSPITAL DOCUMENTS ===\n"
) + ("Patient Alan Turing ID 99322 admitted 2026-05-10 with acute bronchitis. " * 200) + (
    '\n\n=== REQUIRED JSON OUTPUT FORMAT ===\n'
    '{"patient_name": "string", "admission_date": "YYYY-MM-DD", '
    '"diagnosis": ["list"], "generated_discharge_summary": "string"}\n\nOutput the JSON now:'
)

print("\nBLU+ OLLAMA PROBE DIAGNOSTIC")
print(f"Testing PRIMARY model: {PRIMARY_MODEL}")
ok1 = probe_model(PRIMARY_MODEL, MINI_PROMPT, "Minimal prompt")

print(f"\nTesting PRIMARY model with large prompt (~{len(LARGE_PROMPT)} chars)...")
ok2 = probe_model(PRIMARY_MODEL, LARGE_PROMPT, "Large prompt simulation")

print(f"\nTesting FALLBACK model: {FALLBACK_MODEL}")
ok3 = probe_model(FALLBACK_MODEL, MINI_PROMPT, "Minimal prompt")

print("\n" + "="*60)
print("SUMMARY")
print("="*60)
print(f"  Primary  - mini prompt : {'PASS' if ok1 else 'FAIL'}")
print(f"  Primary  - large prompt: {'PASS' if ok2 else 'FAIL'}")
print(f"  Fallback - mini prompt : {'PASS' if ok3 else 'FAIL'}")

if ok1 and not ok2:
    print("\n  DIAGNOSIS: Large prompt overflow — models work but Z615.pdf is too big.")
    print("  FIX: Reduce per-block text budget or add total prompt length cap in l4_synthesis.py")
elif not ok1 and not ok3:
    print("\n  DIAGNOSIS: Ollama models are not responding at all.")
    print("  FIX: Run `ollama serve` in a separate terminal and ensure models are loaded.")
elif ok1 and ok2:
    print("\n  DIAGNOSIS: Ollama is healthy. Issue may be PDF parsing or a transient error.")
    print("  FIX: Check l1_ingestion.py for Z615.pdf parse errors and retry the job.")

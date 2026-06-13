"""
L1 — OCR & Multi-Format Ingestion Layer

Responsibilities:
  - Decode base64 document bytes
  - Detect MIME type via python-magic
  - Route to pdfminer.six (digital PDF) or pdf2image + pytesseract (scanned/image)
  - Apply Pillow pre-processing (contrast normalisation, denoising) before OCR
  - Emit List[DocumentBlock] with normalised raw_text
"""
from __future__ import annotations

import base64
import io
import re
from typing import List

from app.models import DocumentBlock, DocumentInput
from app.utils.logging_config import get_logger

logger = get_logger(__name__)

# ── Optional heavy imports — graceful if missing ─────────────────────────────
try:
    import magic  # python-magic-bin on Windows
    _MAGIC_AVAILABLE = True
except ImportError:
    _MAGIC_AVAILABLE = False
    logger.warning("python-magic not available — falling back to extension-based MIME detection.")

# Always define module-level names so unittest.mock.patch can target them.
# The _AVAILABLE flags control runtime routing; None values are never called
# unless their flag is True.
try:
    from pdfminer.high_level import extract_text as pdfminer_extract
    _PDFMINER_AVAILABLE = True
except ImportError:
    pdfminer_extract = None  # type: ignore[assignment]
    _PDFMINER_AVAILABLE = False
    logger.warning("pdfminer.six not available — digital PDF extraction disabled.")

try:
    from pdf2image import convert_from_bytes
    _PDF2IMAGE_AVAILABLE = True
except ImportError:
    convert_from_bytes = None  # type: ignore[assignment]
    _PDF2IMAGE_AVAILABLE = False
    logger.warning("pdf2image not available — scanned PDF conversion disabled.")

try:
    import pytesseract
    from PIL import Image, ImageEnhance, ImageFilter
    pytesseract.pytesseract.tesseract_cmd = r'C:\Program Files\Tesseract-OCR\tesseract.exe'
    _TESSERACT_AVAILABLE = True
except ImportError:
    pytesseract = None  # type: ignore[assignment]
    _TESSERACT_AVAILABLE = False
    logger.warning("pytesseract/Pillow not available — OCR disabled.")

try:
    import cv2
    import numpy as np
    _OPENCV_AVAILABLE = True
    logger.info("OpenCV %s available — enhanced image preprocessing enabled.", cv2.__version__)
except ImportError:
    cv2 = None  # type: ignore[assignment]
    np = None   # type: ignore[assignment]
    _OPENCV_AVAILABLE = False
    logger.warning("OpenCV not available — falling back to Pillow-only preprocessing.")


# ─────────────────────────────────────────────────────────────────────────────
# Public entry point
# ─────────────────────────────────────────────────────────────────────────────

def ingest_documents(documents: List[DocumentInput]) -> List[DocumentBlock]:
    """
    Process a list of DocumentInput objects.
    Returns a List[DocumentBlock] with source_type and normalised raw_text.
    """
    blocks: List[DocumentBlock] = []
    for doc in documents:
        logger.info("L1 ▶ Ingesting: %s", doc.file_name)
        try:
            raw_bytes = _decode_base64(doc.content_b64)
            mime = _detect_mime(raw_bytes, doc.file_name)
            source_type, text = _route_and_extract(raw_bytes, mime, doc.file_name)
            text = _normalise_text(text)
            blocks.append(
                DocumentBlock(
                    file_name=doc.file_name,
                    source_type=source_type,
                    raw_text=text,
                )
            )
            logger.info(
                "L1 ✓ %s → source_type=%s  chars=%d",
                doc.file_name, source_type, len(text),
            )
        except Exception as exc:
            logger.error("L1 ✗ Failed to ingest %s: %s", doc.file_name, exc, exc_info=True)
            # Emit an empty block rather than crashing the pipeline
            blocks.append(
                DocumentBlock(
                    file_name=doc.file_name,
                    source_type="error",
                    raw_text="",
                )
            )
    return blocks


# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _decode_base64(content_b64: str) -> bytes:
    """Decode base64 string → raw bytes."""
    # Add padding if needed
    padded = content_b64 + "=" * (-len(content_b64) % 4)
    return base64.b64decode(padded)


def _detect_mime(raw_bytes: bytes, file_name: str) -> str:
    """
    Detect MIME type.  Prefer libmagic; fall back to file extension heuristics.
    """
    if _MAGIC_AVAILABLE:
        try:
            mime = magic.from_buffer(raw_bytes, mime=True)
            logger.debug("MIME via magic: %s", mime)
            return mime
        except Exception as exc:
            logger.warning("magic.from_buffer failed (%s) — using extension fallback.", exc)

    # Extension-based fallback
    ext = file_name.lower().rsplit(".", 1)[-1]
    ext_map = {
        "pdf": "application/pdf",
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "tiff": "image/tiff",
        "tif": "image/tiff",
        "bmp": "image/bmp",
    }
    return ext_map.get(ext, "application/octet-stream")


def _route_and_extract(raw_bytes: bytes, mime: str, file_name: str) -> tuple[str, str]:
    """
    Route bytes to the correct extraction engine.
    Returns (source_type, extracted_text).
    """
    if mime == "application/pdf":
        # Try digital extraction first
        text = _try_digital_pdf(raw_bytes)
        if text.strip():
            # Check if text is corrupted (common in PDFs with custom embedded fonts)
            pua_count = sum(1 for c in text if '\uf000' <= c <= '\uf8ff')
            if pua_count / len(text) > 0.1:
                logger.warning("Digital PDF has corrupted text layer (PUA characters) — falling back to OCR.")
            else:
                return "digital_pdf", text
        # Fallback: treat as scanned
        logger.info("Digital PDF yielded no text — falling back to OCR for %s", file_name)
        text = _try_scanned_pdf(raw_bytes)
        return "scanned_pdf", text

    elif mime.startswith("image/"):
        text = _try_image_ocr(raw_bytes)
        return "image", text

    else:
        logger.warning("Unknown MIME type '%s' for %s — attempting plain-text decode.", mime, file_name)
        try:
            return "plain_text", raw_bytes.decode("utf-8", errors="replace")
        except Exception:
            return "unknown", ""


def _try_digital_pdf(raw_bytes: bytes) -> str:
    """Extract text from a text-layer PDF using pdfminer.six."""
    if not _PDFMINER_AVAILABLE:
        return ""
    try:
        return pdfminer_extract(io.BytesIO(raw_bytes)) or ""
    except Exception as exc:
        logger.warning("pdfminer extraction failed: %s", exc)
        return ""


def _try_scanned_pdf(raw_bytes: bytes) -> str:
    """Convert scanned PDF pages to images and OCR each page."""
    if not _PDF2IMAGE_AVAILABLE or not _TESSERACT_AVAILABLE:
        return ""
    try:
        images = convert_from_bytes(raw_bytes, dpi=300, poppler_path=r'C:\poppler\poppler-24.08.0\Library\bin')
        pages: List[str] = []
        for i, img in enumerate(images):
            enhanced = _preprocess_image(img)
            page_text = _ocr_best_of_multi_psm(enhanced)
            pages.append(page_text)
            logger.debug("OCR page %d: %d chars", i + 1, len(page_text))
        return "\n".join(pages)
    except Exception as exc:
        logger.warning("Scanned PDF OCR failed: %s", exc)
        return ""


def _try_image_ocr(raw_bytes: bytes) -> str:
    """OCR a raw image file using multi-PSM strategy for best extraction."""
    if not _TESSERACT_AVAILABLE:
        return ""
    try:
        from PIL import Image as PILImage
        img = PILImage.open(io.BytesIO(raw_bytes))
        enhanced = _preprocess_image(img)
        text = _ocr_best_of_multi_psm(enhanced)
        logger.debug("Image OCR extracted %d chars", len(text))
        return text
    except Exception as exc:
        logger.warning("Image OCR failed: %s", exc)
        return ""


def _ocr_best_of_multi_psm(img) -> str:
    """
    Run Tesseract with multiple Page Segmentation Modes and COMBINE all results.
    Combining (rather than picking one) ensures the LLM sees every piece of text
    any PSM mode could find — critical for complex layouts like lab reports,
    tables, and forms where different PSMs excel at different regions.

    PSM modes used:
      6  — Single uniform text block (paragraphs, notes)
      4  — Single column (discharge summaries, reports)
      11 — Sparse text / find as much text as possible (forms, tables)
      3  — Fully automatic (engine decides)
    """
    PSM_MODES = [6, 4, 11, 3]
    seen_lines: set = set()
    combined_parts: list = []

    for psm in PSM_MODES:
        try:
            config = f"--oem 1 --psm {psm}"  # LSTM only — most accurate
            result = pytesseract.image_to_string(img, lang="eng", config=config).strip()
            if not result:
                continue
            # Deduplicate: only add lines not already seen by a previous PSM
            new_lines = []
            for line in result.splitlines():
                stripped = line.strip()
                if stripped and stripped not in seen_lines:
                    seen_lines.add(stripped)
                    new_lines.append(line)
            if new_lines:
                combined_parts.append(f"[OCR-PSM{psm}]\n" + "\n".join(new_lines))
            logger.debug("OCR PSM %d: %d chars, %d new lines", psm, len(result), len(new_lines))
        except Exception as exc:
            logger.debug("OCR PSM %d failed: %s", psm, exc)

    combined = "\n\n".join(combined_parts)
    logger.debug("OCR combined total: %d chars from %d PSM modes", len(combined), len(combined_parts))
    return combined



def _preprocess_image(img) -> "Image.Image":
    """
    Enhanced pre-processing pipeline:
    If OpenCV is available: full pipeline with denoising, adaptive thresholding,
    deskewing, morphological cleanup, and DPI upscaling.
    Falls back to Pillow-only pipeline if OpenCV is unavailable.
    """
    if _OPENCV_AVAILABLE:
        return _preprocess_image_opencv(img)
    return _preprocess_image_pillow(img)


def _preprocess_image_opencv(img) -> "Image.Image":
    """Full OpenCV preprocessing pipeline for maximum OCR accuracy.
    Uses CLAHE + dual-thresholding to handle both printed and handwritten docs.
    """
    try:
        from PIL import Image as PILImage
        import numpy as _np
        import cv2 as _cv2

        # Convert PIL → numpy BGR
        img_np = _np.array(img.convert("RGB"))
        img_bgr = _cv2.cvtColor(img_np, _cv2.COLOR_RGB2BGR)

        h, w = img_bgr.shape[:2]
        MAX_DIM = 2400  # cap — prevents slow NLM denoising on phone-camera photos

        # Step 1a — Downscale oversized images (phone photos are typically 3000-4000px)
        if max(h, w) > MAX_DIM:
            scale = MAX_DIM / max(h, w)
            img_bgr = _cv2.resize(img_bgr, (int(w * scale), int(h * scale)),
                                  interpolation=_cv2.INTER_AREA)
            h, w = img_bgr.shape[:2]
            logger.debug("OpenCV: downscaled to %dx%d (ratio %.2f)", w, h, scale)

        # Step 1b — Upscale small images (helps Tesseract on low-DPI scans)
        if max(h, w) < 1500:
            scale = 2.0
            img_bgr = _cv2.resize(img_bgr, (int(w * scale), int(h * scale)),
                                  interpolation=_cv2.INTER_CUBIC)
            logger.debug("OpenCV: upscaled image %.1fx to %dx%d", scale, img_bgr.shape[1], img_bgr.shape[0])

        # Step 2 — Greyscale
        grey = _cv2.cvtColor(img_bgr, _cv2.COLOR_BGR2GRAY)

        # Step 3 — CLAHE for contrast enhancement (works well for handwriting + uneven lighting)
        clahe = _cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        grey = clahe.apply(grey)

        # Step 4 — Fast bilateral filter (preserves edges better than NLM, much faster)
        denoised = _cv2.bilateralFilter(grey, d=9, sigmaColor=75, sigmaSpace=75)

        # Step 5 — Sharpening to enhance ink stroke edges
        sharpen_kernel = _np.array([[-1, -1, -1],
                                     [-1,  9, -1],
                                     [-1, -1, -1]])
        sharpened = _cv2.filter2D(denoised, -1, sharpen_kernel)

        # Step 6 — Dual thresholding: pick whichever captures more ink
        thresh_adaptive = _cv2.adaptiveThreshold(
            sharpened, 255,
            _cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            _cv2.THRESH_BINARY,
            blockSize=25, C=10
        )
        _, thresh_otsu = _cv2.threshold(sharpened, 0, 255,
                                        _cv2.THRESH_BINARY + _cv2.THRESH_OTSU)
        dark_adaptive = _np.sum(thresh_adaptive < 128)
        dark_otsu = _np.sum(thresh_otsu < 128)
        thresh = thresh_adaptive if dark_adaptive >= dark_otsu else thresh_otsu
        logger.debug("OpenCV: threshold=%-8s (adaptive_dark=%d, otsu_dark=%d)",
                     "adaptive" if dark_adaptive >= dark_otsu else "otsu",
                     dark_adaptive, dark_otsu)

        # Step 7 — Morphological opening to remove tiny noise speckles
        kernel = _np.ones((1, 1), _np.uint8)
        cleaned = _cv2.morphologyEx(thresh, _cv2.MORPH_OPEN, kernel)

        # Step 8 — Deskew correction
        cleaned = _deskew(cleaned, _cv2, _np)

        return PILImage.fromarray(cleaned)
    except Exception as exc:
        logger.warning("OpenCV preprocessing failed (%s) — falling back to Pillow.", exc)
        return _preprocess_image_pillow(img)




def _deskew(img_np, _cv2, _np):
    """Detect and correct document skew using Hough line transform."""
    try:
        coords = _np.column_stack(_np.where(img_np < 128))  # dark pixels
        if len(coords) < 100:
            return img_np
        angle = _cv2.minAreaRect(coords.astype(_np.float32))[-1]
        if angle < -45:
            angle = 90 + angle
        if abs(angle) < 0.5:  # skip tiny corrections
            return img_np
        h, w = img_np.shape
        centre = (w // 2, h // 2)
        M = _cv2.getRotationMatrix2D(centre, angle, 1.0)
        rotated = _cv2.warpAffine(img_np, M, (w, h),
                                  flags=_cv2.INTER_CUBIC,
                                  borderMode=_cv2.BORDER_REPLICATE)
        logger.debug("Deskew: corrected %.2f degrees", angle)
        return rotated
    except Exception:
        return img_np


def _preprocess_image_pillow(img) -> "Image.Image":
    """Fallback Pillow-only preprocessing pipeline."""
    try:
        from PIL import Image as PILImage, ImageEnhance, ImageFilter
        img = img.convert("L")
        img = ImageEnhance.Contrast(img).enhance(2.0)
        img = img.filter(ImageFilter.MedianFilter(size=3))
        return img
    except Exception as exc:
        logger.warning("Pillow preprocessing failed (%s) — using raw image.", exc)
        return img


def _normalise_text(text: str) -> str:
    """
    Whitespace normalisation:
    - Replace tabs and form-feeds with spaces
    - Collapse runs of multiple spaces into a single space
    - Strip leading/trailing whitespace per line
    - Remove control characters (except newlines)
    """
    # Remove non-printable control chars (keep \n)
    text = re.sub(r"[\t\r\f\v]", " ", text)
    text = re.sub(r"[^\S\n]+", " ", text)          # collapse horizontal whitespace
    text = re.sub(r"\n{3,}", "\n\n", text)          # collapse excess blank lines
    lines = [line.strip() for line in text.split("\n")]
    return "\n".join(lines).strip()

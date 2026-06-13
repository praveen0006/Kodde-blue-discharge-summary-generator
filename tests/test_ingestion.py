"""
test_ingestion.py — Layer 1 Isolation Tests

Verifies:
  1. Digital PDF bytes route to pdfminer (not pytesseract)
  2. Image bytes route to pytesseract (not pdfminer)
  3. Scanned PDF falls back to OCR when pdfminer yields empty text
  4. Whitespace normalisation rules: tabs, multi-space, control chars
  5. Base64 decoding with/without padding works correctly
  6. Empty raw text yields a DocumentBlock with empty string (no crash)
"""
from __future__ import annotations

import base64
import io
from unittest.mock import MagicMock, patch

import pytest

from app.models import DocumentInput


# ─────────────────────────────────────────────────────────────────────────────
# Fixtures — synthetic document bytes
# ─────────────────────────────────────────────────────────────────────────────

DUMMY_TEXT = "Patient admitted with acute bronchitis. BP 120/80. SpO2 98%."


def _b64(content: bytes) -> str:
    return base64.b64encode(content).decode()


def _make_doc(file_name: str, content: bytes, hint: str | None = None) -> DocumentInput:
    return DocumentInput(
        file_name=file_name,
        content_b64=_b64(content),
        doc_type_hint=hint,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Test 1 — Digital PDF routes to pdfminer
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
@patch("app.layers.l1_ingestion._PDFMINER_AVAILABLE", True)
@patch("app.layers.l1_ingestion._PDF2IMAGE_AVAILABLE", True)
@patch("app.layers.l1_ingestion._TESSERACT_AVAILABLE", True)
@patch("app.layers.l1_ingestion.pdfminer_extract")
@patch("app.layers.l1_ingestion.convert_from_bytes")
def test_digital_pdf_routes_to_pdfminer(mock_convert, mock_pdfminer):
    """When pdfminer returns text, pdf2image/tesseract must NOT be called."""
    mock_pdfminer.return_value = DUMMY_TEXT
    mock_convert.return_value = []  # should not be called

    from app.layers.l1_ingestion import ingest_documents

    # Minimal PDF-like bytes; MIME detection is bypassed (MAGIC_AVAILABLE=False)
    # Extension 'pdf' triggers application/pdf MIME via fallback
    doc = _make_doc("notes.pdf", b"%PDF-1.4 fake digital pdf bytes")
    blocks = ingest_documents([doc])

    assert len(blocks) == 1
    assert blocks[0].source_type == "digital_pdf"
    assert DUMMY_TEXT.strip() in blocks[0].raw_text
    mock_pdfminer.assert_called_once()
    mock_convert.assert_not_called()


# ─────────────────────────────────────────────────────────────────────────────
# Test 2 — Scanned PDF falls back to OCR
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
@patch("app.layers.l1_ingestion._PDFMINER_AVAILABLE", True)
@patch("app.layers.l1_ingestion._PDF2IMAGE_AVAILABLE", True)
@patch("app.layers.l1_ingestion._TESSERACT_AVAILABLE", True)
@patch("app.layers.l1_ingestion.pdfminer_extract")
@patch("app.layers.l1_ingestion.convert_from_bytes")
@patch("app.layers.l1_ingestion.pytesseract")
def test_scanned_pdf_falls_back_to_ocr(mock_tess, mock_convert, mock_pdfminer):
    """When pdfminer returns empty text, must fall back to pdf2image + pytesseract."""
    mock_pdfminer.return_value = ""  # empty — triggers scanned fallback

    # Build a fake PIL image mock
    fake_image = MagicMock()
    fake_image.convert.return_value = fake_image
    mock_convert.return_value = [fake_image]

    mock_tess.image_to_string.return_value = DUMMY_TEXT

    from importlib import reload
    import app.layers.l1_ingestion as l1_mod
    # Patch at module level
    with patch.object(l1_mod, "pytesseract", mock_tess):
        blocks = l1_mod.ingest_documents([_make_doc("scan.pdf", b"%PDF-1.4 scanned")])

    assert len(blocks) == 1
    assert blocks[0].source_type == "scanned_pdf"
    mock_pdfminer.assert_called_once()
    mock_convert.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Test 3 — Image bytes route to pytesseract
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
@patch("app.layers.l1_ingestion._TESSERACT_AVAILABLE", True)
@patch("app.layers.l1_ingestion._PDFMINER_AVAILABLE", True)
@patch("app.layers.l1_ingestion.pdfminer_extract")
@patch("app.layers.l1_ingestion.pytesseract")
def test_image_routes_to_pytesseract(mock_tess, mock_pdfminer):
    """PNG extension must trigger the image OCR path, NOT pdfminer."""
    from PIL import Image as PILImage
    # Create minimal valid 1x1 PNG in memory
    buf = io.BytesIO()
    img = PILImage.new("RGB", (1, 1), color=(255, 255, 255))
    img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    mock_tess.image_to_string.return_value = DUMMY_TEXT

    from app.layers import l1_ingestion as l1_mod
    with patch.object(l1_mod, "pytesseract", mock_tess):
        blocks = l1_mod.ingest_documents([_make_doc("xray.png", png_bytes)])

    assert len(blocks) == 1
    assert blocks[0].source_type == "image"
    mock_pdfminer.assert_not_called()
    mock_tess.image_to_string.assert_called_once()


# ─────────────────────────────────────────────────────────────────────────────
# Test 4 — Whitespace normalisation
# ─────────────────────────────────────────────────────────────────────────────

def test_whitespace_normalisation():
    """Tabs, form feeds, and multi-spaces must be collapsed to single spaces."""
    from app.layers.l1_ingestion import _normalise_text

    dirty = "Patient\t\tadmitted.\n\n\n\nBP  120/80.\r\nSpO2\t98%.\f"
    clean = _normalise_text(dirty)

    assert "\t" not in clean, "Tabs must be removed"
    assert "\r" not in clean, "Carriage returns must be removed"
    assert "\f" not in clean, "Form feeds must be removed"
    assert "  " not in clean, "Double spaces must be collapsed"
    assert "Patient admitted." in clean
    assert "BP 120/80." in clean


# ─────────────────────────────────────────────────────────────────────────────
# Test 5 — Base64 decoding handles missing padding
# ─────────────────────────────────────────────────────────────────────────────

def test_base64_decoding_padding():
    """_decode_base64 must handle base64 strings with stripped padding."""
    from app.layers.l1_ingestion import _decode_base64

    original = b"Healthcare Ingestion Stream Demo"
    encoded = base64.b64encode(original).decode().rstrip("=")  # strip padding

    decoded = _decode_base64(encoded)
    assert decoded == original


# ─────────────────────────────────────────────────────────────────────────────
# Test 6 — Ingestion failure emits empty block, does not crash
# ─────────────────────────────────────────────────────────────────────────────

@patch("app.layers.l1_ingestion._MAGIC_AVAILABLE", False)
def test_invalid_content_yields_empty_block_not_crash():
    """
    Corrupt base64 must not raise an exception.
    The pipeline must produce exactly one block with empty raw_text.
    (source_type may be 'error' or a fallback type — both are acceptable;
    the contract is: no crash + empty text.)
    """
    from app.layers.l1_ingestion import ingest_documents

    bad_doc = DocumentInput(
        file_name="corrupt.pdf",
        content_b64="!!!NOT_VALID_BASE64!!!",
        doc_type_hint=None,
    )
    # Must not raise
    blocks = ingest_documents([bad_doc])

    assert len(blocks) == 1, "Must produce exactly one block per document"
    assert blocks[0].raw_text == "", (
        f"Corrupt input must yield empty raw_text, got: '{blocks[0].raw_text[:80]}'"
    )

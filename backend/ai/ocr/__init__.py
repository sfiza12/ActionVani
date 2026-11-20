"""
ActionVani – OCR & Document Information Extraction Submodule.

Provides digital PDF parsing, scanned document rasterization, EasyOCR text recognition,
and multilingual structured information extraction for Indian welfare certificates and identity cards.
Exports the public extract_document_information() interface conforming to Member 3 integration contracts.
"""

from backend.ai.ocr.service import extract_document_information

__all__ = ["extract_document_information"]

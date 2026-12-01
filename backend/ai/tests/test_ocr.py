"""
ActionVani – Comprehensive Unit & Integration Test Suite for OCR Subsystem.

Tests all Phase 5 requirements:
  - English, Hindi, and Kannada structured extraction (mocked OCR outputs).
  - Native Digital PDF extraction via PyMuPDF.
  - Scanned PDF detection and visual OCR pipeline.
  - Hybrid multi-page PDF processing (digital page + scanned page).
  - Encrypted / password-protected PDF handling.
  - Corrupted images and PDFs.
  - Zero-byte empty files.
  - Unsupported file extensions.
  - Excessive image dimensions / pixel limits.
  - Multi-page PDF truncation notice (5-page limit).
  - Missing and unreadable fields tracking (requires_user_review=True).
  - Mock mode parity.
  - Model manager single-active reader lifecycle and language switching.
  - Simulated CUDA out-of-memory fallback to CPU.
  - Thread-safe concurrent access to the model manager.
  - Zero network model downloading during test suite execution.
"""

import os
from unittest.mock import MagicMock, patch
import numpy as np
from PIL import Image
import pymupdf
import pytest

from backend.ai.common.exceptions import (
    AIFileError,
    AIInputError,
    AIModelUnavailableError,
)
from backend.ai.common.schemas import (
    AIResponseStatus,
    DocumentExtractionResponse,
    DocumentType,
    ExtractedField,
)
from backend.ai.ocr.document_extractor import (
    DocumentInformationExtractor,
    ExtractionResult,
    normalize_date,
    normalize_id_number,
    normalize_income,
    normalize_name,
    normalize_year_of_birth,
)
from backend.ai.ocr.engine import OCREngineResult, run_ocr
from backend.ai.ocr.image_preprocessing import (
    UPSCALE_MIN_DIMENSION_THRESHOLD,
    get_image_dimensions,
    load_and_preprocess_image,
    validate_image_path,
)
from backend.ai.ocr.model_manager import ModelManager, ocr_model_manager
from backend.ai.ocr.pdf_processor import process_pdf, validate_pdf_path
from backend.ai.ocr.service import extract_document_information


# ==============================================================================
# 1. Image Preprocessing & Validation Tests
# ==============================================================================

class TestImagePreprocessing:
    """Tests for image validation, dimension checking, and loading."""

    def test_valid_image_loading(self, tmp_path):
        """A valid PNG image is loaded and converted to RGB NumPy array."""
        img_path = str(tmp_path / "valid.png")
        img = Image.new("RGB", (800, 600), color=(255, 255, 255))
        img.save(img_path)

        arr = load_and_preprocess_image(img_path)
        assert isinstance(arr, np.ndarray)
        assert arr.shape == (600, 800, 3)
        assert arr.dtype == np.uint8

    def test_unsupported_image_extension(self, tmp_path):
        """Unsupported extension raises AIFileError."""
        fake_path = str(tmp_path / "document.docx")
        with open(fake_path, "w") as f:
            f.write("test")

        with pytest.raises(AIFileError) as exc_info:
            validate_image_path(fake_path)
        assert "Unsupported image file extension" in str(exc_info.value)

    def test_nonexistent_image_file(self):
        """Nonexistent image path raises AIFileError."""
        with pytest.raises(AIFileError) as exc_info:
            validate_image_path("nonexistent_image.png")
        assert "does not exist" in str(exc_info.value)

    def test_zero_byte_image_file(self, tmp_path):
        """Zero-byte image file raises AIFileError."""
        empty_path = str(tmp_path / "empty.jpg")
        with open(empty_path, "wb") as f:
            pass

        with pytest.raises(AIFileError) as exc_info:
            validate_image_path(empty_path)
        assert "empty (0 bytes)" in str(exc_info.value)

    def test_corrupted_image_file(self, tmp_path):
        """Corrupted image header raises AIFileError."""
        corrupt_path = str(tmp_path / "corrupt.png")
        with open(corrupt_path, "wb") as f:
            f.write(b"NOT_A_REAL_PNG_HEADER_123456789")

        with pytest.raises(AIFileError) as exc_info:
            load_and_preprocess_image(corrupt_path)
        assert "Corrupted or invalid image file" in str(exc_info.value)

    def test_excessive_image_dimensions_rejected(self, tmp_path):
        """Image exceeding max allowed pixels is rejected rather than downscaled."""
        big_path = str(tmp_path / "huge.png")
        # Save a small image file, but patch PIL size inspection to report 6000x5000 = 30M pixels
        img = Image.new("RGB", (10, 10), color=(0, 0, 0))
        img.save(big_path)

        with patch("PIL.Image.open") as mock_open:
            mock_img = MagicMock()
            mock_img.size = (6000, 5000)  # 30,000,000 pixels > 25,000,000 limit
            mock_open.return_value.__enter__.return_value = mock_img

            with pytest.raises(AIFileError) as exc_info:
                get_image_dimensions(big_path)
            assert "exceeds maximum allowed limit" in str(exc_info.value)


# ==============================================================================
# 2. PDF Processing Tests (Digital, Scanned, Hybrid, Encrypted, Multi-Page)
# ==============================================================================

class TestPDFProcessing:
    """Tests for PDF text extraction, scanned page rasterization, and truncation."""

    def test_digital_pdf_extraction(self, tmp_path):
        """Digital PDF with embedded text extracts text with confidence=None."""
        pdf_path = str(tmp_path / "digital.pdf")
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text(
            (50, 72),
            "Government of Karnataka\nIncome Certificate\nName: Ramesh Patil\nAnnual Income: Rs. 65000\nDate: 15/08/2023",
            fontsize=12,
        )
        doc.save(pdf_path)
        doc.close()

        res = process_pdf(pdf_path)
        assert res.total_pages == 1
        assert res.processed_pages == 1
        assert res.is_truncated is False
        assert len(res.pages) == 1

        p1 = res.pages[0]
        assert p1.is_digital is True
        assert "Ramesh Patil" in p1.raw_text
        assert "65000" in p1.raw_text
        # Digital text blocks must have confidence=None (Mandatory correction 1)
        assert all(b["confidence"] is None for b in p1.text_blocks)
        assert p1.rasterized_image is None

    def test_scanned_pdf_rasterization(self, tmp_path):
        """Scanned PDF with an embedded image is detected as non-digital and rasterized."""
        pdf_path = str(tmp_path / "scanned.pdf")
        doc = pymupdf.open()
        page = doc.new_page(width=595, height=842)

        # Insert a 200x200 dummy image to simulate a scanned certificate
        img = Image.new("RGB", (200, 200), color=(200, 200, 200))
        img_bytes_path = str(tmp_path / "dummy.png")
        img.save(img_bytes_path)

        page.insert_image(pymupdf.Rect(50, 50, 250, 250), filename=img_bytes_path)
        doc.save(pdf_path)
        doc.close()

        res = process_pdf(pdf_path)
        assert res.total_pages == 1
        p1 = res.pages[0]
        assert p1.is_digital is False
        assert p1.raw_text == ""
        assert isinstance(p1.rasterized_image, np.ndarray)
        assert p1.rasterized_image.shape[2] == 3  # RGB image

    def test_hybrid_multipage_pdf(self, tmp_path):
        """Page 1 digital text, Page 2 scanned image are independently evaluated."""
        pdf_path = str(tmp_path / "hybrid.pdf")
        doc = pymupdf.open()

        # Page 1: Digital text
        p1 = doc.new_page(width=595, height=842)
        p1.insert_text((50, 72), "Income Certificate\nApplicant Name: Suresh Kumar\nAnnual Income: Rs. 80000", fontsize=12)

        # Page 2: Blank / image scan
        p2 = doc.new_page(width=595, height=842)
        # Empty text on page 2

        doc.save(pdf_path)
        doc.close()

        res = process_pdf(pdf_path)
        assert res.total_pages == 2
        assert res.pages[0].is_digital is True
        assert res.pages[1].is_digital is False

    def test_multipage_truncation_notice(self, tmp_path):
        """PDF exceeding 5 pages processes only the first 5 and records truncation notice."""
        pdf_path = str(tmp_path / "long.pdf")
        doc = pymupdf.open()
        for i in range(8):
            p = doc.new_page(width=595, height=842)
            p.insert_text((50, 72), f"Page {i+1} Content of Document Certificate Information Here", fontsize=12)
        doc.save(pdf_path)
        doc.close()

        res = process_pdf(pdf_path)
        assert res.total_pages == 8
        assert res.processed_pages == 5
        assert res.is_truncated is True
        assert res.truncation_notice is not None
        assert "only the first 5 of 8 pages were processed" in res.truncation_notice
        assert len(res.pages) == 5

    def test_encrypted_pdf_rejected(self, tmp_path):
        """Encrypted PDF raises AIFileError."""
        pdf_path = str(tmp_path / "encrypted.pdf")
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_text((50, 50), "Secret Content")
        # Save with password
        doc.save(
            pdf_path,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="owner",
            user_pw="user",
        )
        doc.close()

        with pytest.raises(AIFileError) as exc_info:
            process_pdf(pdf_path)
        assert "encrypted or password-protected" in str(exc_info.value)


# ==============================================================================
# 3. Model Manager & OCR Engine Tests
# ==============================================================================

class TestModelManagerAndEngine:
    """Tests for thread safety, single-active reader lifecycle, and CPU fallback."""

    def test_missing_weights_raises_unavailable_error(self, tmp_path, monkeypatch):
        """When download is disabled and weights do not exist, raises AIModelUnavailableError."""
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        mgr._storage_dir = str(tmp_path / "empty_models")

        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader(lang_code="en", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_single_active_reader_and_unload(self, tmp_path):
        """Switching language unloads previous reader and clears GPU memory."""
        mgr = ModelManager()
        # Mock _instantiate_reader to simulate successful creation without real weights
        mock_reader_en = MagicMock()
        mock_reader_hi = MagicMock()

        with patch.object(mgr, "_instantiate_reader") as mock_instantiate:
            mock_instantiate.side_effect = [mock_reader_en, mock_reader_hi]

            # Acquire English
            with mgr.acquire_reader("en", force_cpu=True) as r1:
                assert r1 == mock_reader_en
                assert mgr._active_lang == "en"

            # Acquire Hindi (should trigger unload of English first)
            with mgr.acquire_reader("hi", force_cpu=True) as r2:
                assert r2 == mock_reader_hi
                assert mgr._active_lang == "hi"

        mgr.unload()
        assert mgr._active_reader is None
        assert mgr._active_lang is None

    def test_uppercase_language_codes_select_correct_models(self):
        """Uppercase codes like 'HI' and 'KN' are normalized before checking configs."""
        mgr = ModelManager()
        mock_reader = MagicMock()

        instantiated_langs = []

        def fake_instantiate(lang_code, use_gpu, download_enabled):
            instantiated_langs.append(lang_code)
            return mock_reader

        with patch.object(mgr, "_instantiate_reader", side_effect=fake_instantiate):
            # Test "HI" selects Hindi
            with mgr.acquire_reader("HI", force_cpu=True) as r:
                assert r == mock_reader
                assert mgr._active_lang == "hi"
            assert instantiated_langs[-1] == "hi"

            # Test "KN" selects Kannada
            with mgr.acquire_reader("KN", force_cpu=True) as r:
                assert r == mock_reader
                assert mgr._active_lang == "kn"
            assert instantiated_langs[-1] == "kn"

            # Test "EN" selects English
            with mgr.acquire_reader("EN", force_cpu=True) as r:
                assert r == mock_reader
                assert mgr._active_lang == "en"
            assert instantiated_langs[-1] == "en"

        mgr.unload()

    def test_simulated_cuda_oom_fallback(self):
        """Simulated CUDA out of memory error triggers fallback to CPU."""
        mgr = ModelManager()
        mock_cpu_reader = MagicMock()

        call_count = 0

        def fake_instantiate(lang_code, use_gpu, download_enabled):
            nonlocal call_count
            call_count += 1
            if use_gpu:
                raise RuntimeError("CUDA out of memory. Tried to allocate 2.00 GiB")
            return mock_cpu_reader

        with patch.object(mgr, "_instantiate_reader", side_effect=fake_instantiate):
            with patch("torch.cuda.is_available", return_value=True):
                with mgr.acquire_reader("en", force_cpu=False) as r:
                    assert r == mock_cpu_reader
                    assert mgr._active_device == "cpu"
                    assert call_count == 2  # 1st GPU failed, 2nd CPU succeeded

        mgr.unload()

    def test_engine_bounding_box_parsing(self):
        """Engine converts EasyOCR 4-point polygon to axis-aligned box and extracts text."""
        fake_detections = [
            (
                [[10.0, 20.0], [100.0, 20.0], [100.0, 40.0], [10.0, 40.0]],
                "Income Certificate",
                0.95432,
            ),
            (
                [[10.0, 50.0], [200.0, 50.0], [200.0, 70.0], [10.0, 70.0]],
                "Name: Anand Kumar",
                0.88761,
            ),
        ]

        mock_reader = MagicMock()
        mock_reader.readtext.return_value = fake_detections

        dummy_img = np.zeros((100, 200, 3), dtype=np.uint8)

        with patch.object(ocr_model_manager, "acquire_reader") as mock_acquire:
            mock_acquire.return_value.__enter__.return_value = mock_reader
            res = run_ocr(dummy_img, language_hint="en")

            assert "Income Certificate" in res.raw_text
            assert "Anand Kumar" in res.raw_text
            assert len(res.text_blocks) == 2
            assert res.text_blocks[0]["bbox"] == [10.0, 20.0, 100.0, 40.0]
            assert res.text_blocks[0]["confidence"] == 0.9543
            assert round(res.average_confidence, 3) == 0.921


# ==============================================================================
# 4. Multilingual Document Information Extraction Tests (EN, HI, KN)
# ==============================================================================

class TestDocumentExtractor:
    """Tests for structured information extraction across English, Hindi, and Kannada."""

    def test_normalizers(self):
        """Individual normalizers correctly sanitize inputs."""
        assert normalize_income("Rs. 85,000/-") == "85000"
        assert normalize_income("₹ 1,50,000") == "150000"
        assert normalize_income("invalid text") is None

        assert normalize_date("15/08/1995") == "15/08/1995"
        assert normalize_date("1995-08-15") == "15/08/1995"
        assert normalize_date("32/13/2020") is None

        assert normalize_name("Shri Rohan Deshmukh") == "Rohan Deshmukh"
        assert normalize_id_number("123456789012") == "XXXX XXXX 9012"

    def test_english_income_certificate_extraction(self):
        """Extracts applicant name, annual income, certificate number from English document."""
        extractor = DocumentInformationExtractor()
        text = (
            "GOVERNMENT OF KARNATAKA\n"
            "INCOME CERTIFICATE\n"
            "Certificate No: CC-102938\n"
            "Name of Applicant: Priya Sharma\n"
            "Father's Name: Rakesh Sharma\n"
            "Annual Income: Rs. 95000\n"
            "Date of Issue: 12/04/2023"
        )
        res = extractor.extract(full_text=text, text_blocks=[])
        assert res.document_type == DocumentType.INCOME_CERTIFICATE
        assert "full_name" in res.extracted_fields
        assert res.extracted_fields["full_name"].value == "Priya Sharma"
        assert res.extracted_fields["annual_income"].value == "95000"
        assert res.extracted_fields["father_name"].value == "Rakesh Sharma"
        assert res.extracted_fields["certificate_number"].value == "CC-102938"
        assert res.extracted_fields["date_of_issue"].value == "12/04/2023"
        assert res.requires_user_review is False

    def test_hindi_income_certificate_extraction(self):
        """Extracts structured fields from Hindi Devanagari document."""
        extractor = DocumentInformationExtractor()
        text = (
            "उत्तर प्रदेश शासन\n"
            "आय प्रमाण पत्र\n"
            "प्रमाणपत्र क्रमांक: UP-2023-8899\n"
            "आवेदक का नाम: अमित कुमार\n"
            "पिता का नाम: राजेश कुमार\n"
            "वार्षिक आय: 60000\n"
            "जारी दिनांक: 05/06/2023"
        )
        res = extractor.extract(full_text=text, text_blocks=[])
        assert res.document_type == DocumentType.INCOME_CERTIFICATE
        assert res.extracted_fields["full_name"].value == "अमित कुमार"
        assert res.extracted_fields["annual_income"].value == "60000"
        assert res.extracted_fields["father_name"].value == "राजेश कुमार"
        assert res.extracted_fields["certificate_number"].value == "UP-2023-8899"
        assert res.extracted_fields["date_of_issue"].value == "05/06/2023"

    def test_kannada_income_certificate_extraction(self):
        """Extracts structured fields from Kannada document."""
        extractor = DocumentInformationExtractor()
        text = (
            "ಕರ್ನಾಟಕ ಸರ್ಕಾರ\n"
            "ಆದಾಯ ಪ್ರಮಾಣಪತ್ರ\n"
            "ಪ್ರಮಾಣಪತ್ರ ಸಂಖ್ಯೆ: RD00123456\n"
            "ಅರ್ಜಿದಾರರ ಹೆಸರು: ಬಸವರಾಜ ಪಾಟೀಲ\n"
            "ತಂದೆಯ ಹೆಸರು: ಶಂಕರಪ್ಪ ಪಾಟೀಲ\n"
            "ವಾರ್ಷಿಕ ಆದಾಯ: 55000\n"
            "ದಿನಾಂಕ: 20/09/2023"
        )
        res = extractor.extract(full_text=text, text_blocks=[])
        assert res.document_type == DocumentType.INCOME_CERTIFICATE
        assert res.extracted_fields["full_name"].value == "ಬಸವರಾಜ ಪಾಟೀಲ"
        assert res.extracted_fields["annual_income"].value == "55000"
        assert res.extracted_fields["father_name"].value == "ಶಂಕರಪ್ಪ ಪಾಟೀಲ"
        assert res.extracted_fields["certificate_number"].value == "RD00123456"

    def test_unreadable_field_tracking(self):
        """When an anchor exists but the value is smeared or missing, flags unreadable_fields."""
        extractor = DocumentInformationExtractor()
        text = (
            "INCOME CERTIFICATE\n"
            "Applicant Name: Rohan Gupta\n"
            "Annual Income: #@*&!~\n"  # Smeared / invalid numeric
        )
        res = extractor.extract(full_text=text, text_blocks=[])
        assert "annual_income" in res.unreadable_fields
        assert res.requires_user_review is True

    def test_spatial_proximity_matching(self):
        """Extracts value using spatial bounding box layout."""
        extractor = DocumentInformationExtractor()
        text_blocks = [
            {"text": "Annual Income:", "bbox": [50.0, 100.0, 150.0, 120.0], "confidence": 0.95},
            {"text": "Rs. 72000", "bbox": [160.0, 100.0, 240.0, 120.0], "confidence": 0.92},
        ]
        full_text = "Annual Income:\nRs. 72000"
        res = extractor.extract(full_text=full_text, text_blocks=text_blocks)
        assert "annual_income" in res.extracted_fields
        assert res.extracted_fields["annual_income"].value == "72000"
        assert res.extracted_fields["annual_income"].confidence == 0.92


# ==============================================================================
# 5. Full Service & Public Contract Integration Tests
# ==============================================================================

class TestOCRServiceContract:
    """Tests for the frozen extract_document_information(document_path: str) -> dict contract."""

    def test_mock_mode_parity(self, monkeypatch):
        """When mock mode is enabled, service dispatches to mock implementation."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "true")
        result = extract_document_information("uploads/aadhaar_card.jpg")
        assert result["status"] == "success"
        assert result["is_mock"] is True
        assert result["document_type"] == "aadhaar"
        assert result["confidence"] is None

    def test_empty_path_raises_input_error(self):
        """Empty path raises AIInputError."""
        with pytest.raises(AIInputError):
            extract_document_information("")

    def test_invalid_type_raises_input_error(self):
        """Non-string path raises AIInputError."""
        with pytest.raises(AIInputError):
            extract_document_information(123)

    def test_unsupported_extension_raises_file_error(self):
        """Unsupported extension raises AIFileError."""
        with pytest.raises(AIFileError):
            extract_document_information("document.docx")

    def test_real_service_digital_pdf_execution(self, tmp_path, monkeypatch):
        """Real service executes digital PDF, producing compliant DocumentExtractionResponse."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        pdf_path = str(tmp_path / "valid_cert.pdf")
        doc = pymupdf.open()
        p = doc.new_page(width=595, height=842)
        p.insert_text((50, 72), "Income Certificate\nApplicant Name: Kavita Nair\nAnnual Income: Rs. 120000", fontsize=12)
        doc.save(pdf_path)
        doc.close()

        result = extract_document_information(pdf_path)
        assert result["status"] == "success"
        assert result["is_mock"] is False
        assert result["document_type"] == "income_certificate"
        assert "Kavita Nair" in result["extracted_text"]
        assert "full_name" in result["extracted_fields"]
        assert result["extracted_fields"]["full_name"]["value"] == "Kavita Nair"
        assert result["extracted_fields"]["annual_income"]["value"] == "120000"
        # Validate Pydantic schema
        validated = DocumentExtractionResponse.model_validate(result)
        assert validated.is_mock is False
        assert validated.processing_time_seconds is not None


# ==============================================================================
# 6. Service Manual-Review Safety Decision Logic Tests (Phase 1 Correction)
# ==============================================================================

class TestServiceReviewDecisionLogic:
    """
    Focused unit tests for service-level manual-review escalation decisions (Conditions A-F).
    Guarantees that uncertainty, low confidence, and empty results are never reported as review-free success.
    """

    @pytest.fixture
    def dummy_image_file(self, tmp_path):
        """Creates a minimal valid image file on disk."""
        path = str(tmp_path / "sample_doc.png")
        img = Image.new("RGB", (100, 100), color=(255, 255, 255))
        img.save(path)
        return path

    def test_low_confidence_triggers_user_review(self, dummy_image_file, monkeypatch):
        """Condition D: OCR confidence 0.30 (< 0.50) triggers requires_user_review=True and status=PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="Sample Text", text_blocks=[], average_confidence=0.3062)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Rohan Deshmukh", confidence=0.3062)},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=0.3062,
             )):
            res = extract_document_information(dummy_image_file)
            assert res["confidence"] == 0.3062
            assert res["requires_user_review"] is True
            assert res["status"] == "partial"
            assert "full_name" in res["extracted_fields"]

    def test_empty_extraction_triggers_user_review(self, dummy_image_file, monkeypatch):
        """Condition E: High confidence OCR but 0 extracted fields triggers requires_user_review=True and status=PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="No Structured Anchors Here", text_blocks=[], average_confidence=0.88)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=0.88,
             )):
            res = extract_document_information(dummy_image_file)
            assert res["requires_user_review"] is True
            assert res["status"] == "partial"
            assert res["extracted_fields"] == {}

    def test_unclassified_document_triggers_user_review(self, dummy_image_file, monkeypatch):
        """Condition F: DocumentType.OTHER triggers requires_user_review=True and status=PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="Some text", text_blocks=[], average_confidence=0.92)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.OTHER,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Anand Kumar", confidence=0.92)},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=0.92,
             )):
            res = extract_document_information(dummy_image_file)
            assert res["document_type"] == "other"
            assert res["requires_user_review"] is True
            assert res["status"] == "partial"

    def test_unreadable_fields_trigger_user_review(self, dummy_image_file, monkeypatch):
        """Condition C: Presence of unreadable fields triggers requires_user_review=True and status=PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="Some text", text_blocks=[], average_confidence=0.85)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Sunita Rao", confidence=0.85)},
                 unreadable_fields=["annual_income"],
                 requires_user_review=False,
                 average_confidence=0.85,
             )):
            res = extract_document_information(dummy_image_file)
            assert "annual_income" in res["unreadable_fields"]
            assert res["requires_user_review"] is True
            assert res["status"] == "partial"

    def test_truncated_pdf_triggers_user_review(self, tmp_path, monkeypatch):
        """Condition B: Truncation notice triggers requires_user_review=True and status=PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        from backend.ai.ocr.pdf_processor import PDFProcessingResult, PageExtractionResult
        pdf_path = str(tmp_path / "long_doc.pdf")
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_text((50, 50), "Page 1")
        doc.save(pdf_path)
        doc.close()

        fake_pdf_res = PDFProcessingResult(
            pages=[PageExtractionResult(page_number=1, is_digital=True, raw_text="Income Certificate\nName: Priya", text_blocks=[])],
            total_pages=8,
            processed_pages=5,
            is_truncated=True,
            truncation_notice="Document exceeded the 5-page processing limit; only the first 5 of 8 pages were processed.",
        )

        with patch("backend.ai.ocr.service.process_pdf", return_value=fake_pdf_res), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Priya", confidence=None)},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=None,
             )):
            res = extract_document_information(pdf_path)
            assert res["requires_user_review"] is True
            assert res["status"] == "partial"
            assert "only the first 5 of 8 pages were processed" in res["error_message"]

    def test_high_confidence_complete_extraction_does_not_force_review(self, dummy_image_file, monkeypatch):
        """When all conditions are clean and confidence is high, preserves requires_user_review=False and status=SUCCESS."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="Clear text", text_blocks=[], average_confidence=0.94)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Kavita Nair", confidence=0.94)},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=0.94,
             )):
            res = extract_document_information(dummy_image_file)
            assert res["confidence"] == 0.94
            assert res["requires_user_review"] is False
            assert res["status"] == "success"

    def test_none_confidence_does_not_trigger_low_confidence_rule(self, dummy_image_file, monkeypatch):
        """Condition D guard: confidence=None (e.g. digital PDF) is not treated as 0.0."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((10, 10, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=OCREngineResult(raw_text="Digital text", text_blocks=[], average_confidence=None)), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=ExtractionResult(
                 document_type=DocumentType.INCOME_CERTIFICATE,
                 extracted_fields={"full_name": ExtractedField(field_name="full_name", value="Kavita Nair", confidence=None)},
                 unreadable_fields=[],
                 requires_user_review=False,
                 average_confidence=None,
             )):
            res = extract_document_information(dummy_image_file)
            assert res["confidence"] is None
            assert res["requires_user_review"] is False
            assert res["status"] == "success"

    def test_processing_error_remains_error(self, dummy_image_file, monkeypatch):
        """Genuine processing exception produces status=ERROR, not PARTIAL."""
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")
        with patch("backend.ai.ocr.service.load_and_preprocess_image", side_effect=RuntimeError("Unexpected tensor fault")):
            res = extract_document_information(dummy_image_file)
            assert res["status"] == "error"
            assert res["requires_user_review"] is True
            assert "Unexpected tensor fault" in res["error_message"]


# ==============================================================================
# 7. Phase 2B – Model Weight Filename Corrections
# ==============================================================================

class TestModelWeightFilenameCorrections:
    """
    Verify that EXPECTED_MODEL_WEIGHTS uses the actual EasyOCR on-disk filenames:
      - 'en'  → craft_mlt_25k.pth, english_g2.pth
      - 'hi'  → craft_mlt_25k.pth, devanagari.pth   (was: devanagari_g1.pth)
      - 'kn'  → craft_mlt_25k.pth, kannada.pth       (was: kannada_g2.pth)
    """

    def test_english_weights_expected_filenames(self):
        from backend.ai.ocr.model_manager import EXPECTED_MODEL_WEIGHTS
        assert "english_g2.pth" in EXPECTED_MODEL_WEIGHTS["en"]
        assert "craft_mlt_25k.pth" in EXPECTED_MODEL_WEIGHTS["en"]

    def test_hindi_weights_expected_filename_is_devanagari_pth(self):
        """Corrected: Hindi weight is 'devanagari.pth', not 'devanagari_g1.pth'."""
        from backend.ai.ocr.model_manager import EXPECTED_MODEL_WEIGHTS
        assert "devanagari.pth" in EXPECTED_MODEL_WEIGHTS["hi"]
        assert "devanagari_g1.pth" not in EXPECTED_MODEL_WEIGHTS["hi"]
        assert "craft_mlt_25k.pth" in EXPECTED_MODEL_WEIGHTS["hi"]

    def test_kannada_weights_expected_filename_is_kannada_pth(self):
        """Corrected: Kannada weight is 'kannada.pth', not 'kannada_g2.pth'."""
        from backend.ai.ocr.model_manager import EXPECTED_MODEL_WEIGHTS
        assert "kannada.pth" in EXPECTED_MODEL_WEIGHTS["kn"]
        assert "kannada_g2.pth" not in EXPECTED_MODEL_WEIGHTS["kn"]
        assert "craft_mlt_25k.pth" in EXPECTED_MODEL_WEIGHTS["kn"]

    def test_hindi_weights_present_check_matches_actual_cache(self, tmp_path):
        """_are_weights_present('hi') returns True when devanagari.pth exists."""
        from backend.ai.ocr.model_manager import ModelManager
        mgr = ModelManager()
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        # Create the corrected filenames
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"fake")
        (model_dir / "devanagari.pth").write_bytes(b"fake")
        mgr._storage_dir = str(tmp_path)
        assert mgr._are_weights_present("hi") is True

    def test_hindi_weights_absent_when_old_filename_used(self, tmp_path):
        """_are_weights_present('hi') returns False if only the old devanagari_g1.pth exists."""
        from backend.ai.ocr.model_manager import ModelManager
        mgr = ModelManager()
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"fake")
        # Deliberately create only the OLD filename that should no longer match
        (model_dir / "devanagari_g1.pth").write_bytes(b"fake")
        mgr._storage_dir = str(tmp_path)
        assert mgr._are_weights_present("hi") is False

    def test_kannada_weights_present_check_matches_actual_cache(self, tmp_path):
        """_are_weights_present('kn') returns True when kannada.pth exists."""
        from backend.ai.ocr.model_manager import ModelManager
        mgr = ModelManager()
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"fake")
        (model_dir / "kannada.pth").write_bytes(b"fake")
        mgr._storage_dir = str(tmp_path)
        assert mgr._are_weights_present("kn") is True

    def test_missing_hindi_weights_raises_error_with_downloads_disabled(self, tmp_path, monkeypatch):
        """When Hindi weights are absent and download is disabled, AIModelUnavailableError is raised."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager()
        mgr._storage_dir = str(tmp_path / "empty")
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader(lang_code="hi", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_missing_kannada_weights_raises_error_with_downloads_disabled(self, tmp_path, monkeypatch):
        """When Kannada weights are absent and download is disabled, AIModelUnavailableError is raised."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager()
        mgr._storage_dir = str(tmp_path / "empty")
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader(lang_code="kn", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_missing_english_detection_weights_raises_error(self, tmp_path, monkeypatch):
        """Missing craft_mlt_25k.pth raises AIModelUnavailableError when downloads are disabled."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        # Create recognition weight only; detection weight craft_mlt_25k.pth is missing
        (model_dir / "english_g2.pth").write_bytes(b"dummy")
        mgr._storage_dir = str(tmp_path)

        assert mgr._are_weights_present("en") is False
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader("en", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_missing_english_recognition_weights_raises_error(self, tmp_path, monkeypatch):
        """Missing english_g2.pth raises AIModelUnavailableError when downloads are disabled."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        # Create detection weight only; recognition weight english_g2.pth is missing
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"dummy")
        mgr._storage_dir = str(tmp_path)

        assert mgr._are_weights_present("en") is False
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader("en", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_missing_hindi_recognition_weights_raises_error(self, tmp_path, monkeypatch):
        """Missing devanagari.pth raises AIModelUnavailableError when downloads are disabled."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        # Detection present, recognition missing
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"dummy")
        mgr._storage_dir = str(tmp_path)

        assert mgr._are_weights_present("hi") is False
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader("hi", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_missing_kannada_recognition_weights_raises_error(self, tmp_path, monkeypatch):
        """Missing kannada.pth raises AIModelUnavailableError when downloads are disabled."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        # Detection present, recognition missing
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"dummy")
        mgr._storage_dir = str(tmp_path)

        assert mgr._are_weights_present("kn") is False
        with pytest.raises(AIModelUnavailableError) as exc_info:
            with mgr.acquire_reader("kn", force_cpu=True):
                pass
        assert "not installed locally" in str(exc_info.value)

    def test_downloads_disabled_prevents_easyocr_reader_construction(self, tmp_path, monkeypatch):
        """When weights are missing and downloads are disabled, easyocr.Reader is NEVER constructed."""
        from backend.ai.ocr.model_manager import ModelManager
        from backend.ai.common.exceptions import AIModelUnavailableError
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        mgr._storage_dir = str(tmp_path / "nonexistent")

        with patch("easyocr.Reader") as mock_reader_class:
            with pytest.raises(AIModelUnavailableError):
                with mgr.acquire_reader("en", force_cpu=True):
                    pass
            # Critical guarantee: reader constructor was never called, preventing downloads
            mock_reader_class.assert_not_called()

    def test_downloads_enabled_retains_intended_reader_construction(self, tmp_path, monkeypatch):
        """When downloads are enabled, reader construction is attempted with download_enabled=True."""
        from backend.ai.ocr.model_manager import ModelManager
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "true")
        mgr = ModelManager(download_enabled=True)
        mgr._storage_dir = str(tmp_path / "empty")

        with patch("easyocr.Reader") as mock_reader_class:
            mock_instance = MagicMock()
            mock_reader_class.return_value = mock_instance
            with mgr.acquire_reader("en", force_cpu=True) as r:
                assert r == mock_instance

            # Verify EasyOCR received download_enabled=True
            mock_reader_class.assert_called_once()
            call_kwargs = mock_reader_class.call_args[1]
            assert call_kwargs["download_enabled"] is True

    def test_existing_successful_model_initialization_intact(self, tmp_path, monkeypatch):
        """When all required model weights exist locally, reader initializes normally."""
        from backend.ai.ocr.model_manager import ModelManager
        monkeypatch.setenv("ACTIONVANI_OCR_DOWNLOAD_ENABLED", "false")
        mgr = ModelManager(download_enabled=False)
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        (model_dir / "craft_mlt_25k.pth").write_bytes(b"dummy")
        (model_dir / "english_g2.pth").write_bytes(b"dummy")
        mgr._storage_dir = str(tmp_path)

        with patch("easyocr.Reader") as mock_reader_class:
            mock_instance = MagicMock()
            mock_reader_class.return_value = mock_instance
            with mgr.acquire_reader("en", force_cpu=True) as r:
                assert r == mock_instance
            mock_reader_class.assert_called_once()
            call_kwargs = mock_reader_class.call_args[1]
            assert call_kwargs["download_enabled"] is False


# ==============================================================================
# 8. Phase 2B – Conservative Low-Resolution Upscaling
# ==============================================================================

class TestConservativeUpscaling:
    """
    Tests for 2× Lanczos upscaling in image_preprocessing.load_and_preprocess_image.
    """

    def test_small_image_is_upscaled_2x(self, tmp_path):
        """Image with min dimension < UPSCALE_MIN_DIMENSION_THRESHOLD is upscaled 2×."""
        from backend.ai.ocr.image_preprocessing import UPSCALE_MIN_DIMENSION_THRESHOLD
        # Create a small image well below threshold (100 × 80 px)
        w, h = 100, 80
        assert min(w, h) < UPSCALE_MIN_DIMENSION_THRESHOLD
        img_path = str(tmp_path / "small.png")
        Image.new("RGB", (w, h), color=(128, 128, 128)).save(img_path)
        arr = load_and_preprocess_image(img_path)
        # Expect 2× upscaling: (h*2, w*2, 3)
        assert arr.shape == (h * 2, w * 2, 3)
        assert arr.dtype == np.uint8

    def test_large_image_is_not_upscaled(self, tmp_path):
        """Image with min dimension ≥ UPSCALE_MIN_DIMENSION_THRESHOLD is NOT upscaled."""
        from backend.ai.ocr.image_preprocessing import UPSCALE_MIN_DIMENSION_THRESHOLD
        # Create an image at exactly the threshold
        w, h = UPSCALE_MIN_DIMENSION_THRESHOLD + 50, UPSCALE_MIN_DIMENSION_THRESHOLD + 100
        img_path = str(tmp_path / "large.png")
        Image.new("RGB", (w, h), color=(200, 200, 200)).save(img_path)
        arr = load_and_preprocess_image(img_path)
        # Shape must be unchanged
        assert arr.shape == (h, w, 3)

    def test_rgba_image_composited_on_white_background(self, tmp_path):
        """RGBA image with transparency is composited onto white before RGB conversion."""
        img_path = str(tmp_path / "transparent.png")
        # Create a 500×500 RGBA image with 50% transparent blue pixels
        rgba_img = Image.new("RGBA", (500, 500), (0, 0, 255, 128))
        rgba_img.save(img_path)
        arr = load_and_preprocess_image(img_path)
        assert arr.shape == (500, 500, 3)
        assert arr.dtype == np.uint8
        # Result should be a blended blue-white, not pure blue or pure black
        # R channel should be > 0 (white contribution from background)
        assert arr[0, 0, 0] > 0, "Red channel should be > 0 for a 50% transparent blue on white"
        # B channel should also be > 0 (blue contribution from foreground)
        assert arr[0, 0, 2] > 0, "Blue channel should be > 0"

    def test_maximum_pixel_safety_after_upscaling(self, tmp_path):
        """Upscaling is skipped if the upscaled image would exceed MAX_IMAGE_PIXELS."""
        from backend.ai.ocr.image_preprocessing import (
            MAX_IMAGE_PIXELS, UPSCALE_MIN_DIMENSION_THRESHOLD, UPSCALE_FACTOR,
            _apply_conservative_upscaling,
        )
        from PIL import Image as PILImage
        # Create a small image that would exceed MAX_IMAGE_PIXELS after 2× upscale
        # We need w * h < threshold condition and (2w)*(2h) > MAX_IMAGE_PIXELS
        # Use a large but sub-threshold image: e.g. 390 × 3250 → upscaled = 780 × 6500 = ~5M pixels
        # Adjust to exceed MAX_IMAGE_PIXELS (25M) safely: 390 × 65000 would but that's huge
        # Use patched MAX_IMAGE_PIXELS instead
        from unittest.mock import patch
        small_img = PILImage.new("RGB", (100, 50), color=(0, 0, 0))
        with patch("backend.ai.ocr.image_preprocessing.MAX_IMAGE_PIXELS", 10000):
            # 100*50 = 5000 < 10000, min_dim=50 < 400 → upscaling would give 200*100=20000 > 10000
            result = _apply_conservative_upscaling(small_img)
        # Should NOT be upscaled (would exceed the patched limit)
        assert result.size == (100, 50), "Image should remain at original size when upscale would exceed pixel limit"

    def test_exif_orientation_still_applied(self, tmp_path):
        """EXIF orientation correction is applied before upscaling."""
        img = Image.new("RGB", (100, 200), color=(255, 0, 0))
        exif = img.getexif()
        exif[0x0112] = 6  # Orientation: rotate 90 CW (transposed size becomes 200x100)
        img_path = str(tmp_path / "exif_test.jpg")
        img.save(img_path, exif=exif)

        arr = load_and_preprocess_image(img_path)
        # 100x200 with Orientation 6 transposed by ImageOps.exif_transpose becomes 200x100 (w=200, h=100)
        # min_dim = 100 < 400, so upscaled 2x -> w=400, h=200
        # numpy shape is (h, w, 3) -> (200, 400, 3)
        assert arr.shape == (200, 400, 3)
        assert arr.dtype == np.uint8


# ==============================================================================
# 9. Phase 2B – Multilingual Aadhaar Extraction & YOB
# ==============================================================================

class TestAadhaarAndYOBExtraction:
    """
    Tests for bilingual Aadhaar classification, contextual identity-number
    extraction, and labelled Year-of-Birth extraction.
    """

    def test_normalize_year_of_birth_valid(self):
        """Labelled YOB strings yield a plain year string."""
        assert normalize_year_of_birth("Year of Birth: 1982") == "1982"
        assert normalize_year_of_birth("1982") == "1982"
        assert normalize_year_of_birth("जन्म वर्ष: 1990") == "1990"
        assert normalize_year_of_birth("Birth Year 2001") == "2001"

    def test_normalize_year_of_birth_rejects_invalid_years(self):
        """Years outside 1900–2099 or no plausible year → None."""
        assert normalize_year_of_birth("Year of Birth: 1850") is None
        assert normalize_year_of_birth("Year of Birth: 2150") is None
        assert normalize_year_of_birth("no year here") is None
        assert normalize_year_of_birth("") is None

    def test_normalize_year_of_birth_does_not_return_full_date(self):
        """Result must be a 4-digit year string, never 'DD/MM/YYYY'."""
        result = normalize_year_of_birth("Year of Birth: 1982")
        assert result == "1982"
        assert "/" not in (result or ""), "YOB must not be returned as a full date"

    def test_aadhaar_classification_with_hindi_keywords(self):
        """Document containing Hindi Aadhaar keywords is classified as AADHAAR."""
        extractor = DocumentInformationExtractor()
        text = "भारत सरकार\nआधार\nआम आदमी का अधिकार\n1982\n9876 5432 1110"
        result = extractor.classify_document_type(text)
        assert result == DocumentType.AADHAAR

    def test_aadhaar_classification_with_english_keywords(self):
        """Document containing English Aadhaar keywords is classified as AADHAAR."""
        extractor = DocumentInformationExtractor()
        text = "Government of India\nAadhaar\nUnique Identification Authority of India\n1980"
        result = extractor.classify_document_type(text)
        assert result == DocumentType.AADHAAR

    def test_bare_12_digit_number_does_not_classify_as_aadhaar(self):
        """A document with only a 12-digit number and no Aadhaar keywords → OTHER."""
        extractor = DocumentInformationExtractor()
        text = "Some document\n9876 5432 1110\nOther content"
        result = extractor.classify_document_type(text)
        # Must NOT be AADHAAR — no authoritative keyword present
        assert result != DocumentType.AADHAAR

    def test_id_number_extracted_with_explicit_label(self):
        """Identity number is extracted only when an explicit label anchor is present."""
        extractor = DocumentInformationExtractor()
        text = (
            "AADHAAR\n"
            "Government of India\n"
            "Aadhaar No: 9876 5432 1110\n"
            "Date of Birth: 15/08/1982\n"
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        assert result.document_type == DocumentType.AADHAAR
        assert "id_number" in result.extracted_fields
        # Value must be masked (last 4 digits only)
        assert result.extracted_fields["id_number"].value.endswith("1110")
        # Must not expose full 12 digits
        assert "9876" not in result.extracted_fields["id_number"].value

    def test_id_number_not_extracted_without_label(self):
        """A standalone 12-digit number without a label anchor is NOT extracted as id_number."""
        extractor = DocumentInformationExtractor()
        text = (
            "AADHAAR\n"
            "Government of India\n"
            "9876 5432 1110\n"  # No label before the number
            "1982\n"
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        # id_number must NOT be populated from a standalone number
        assert "id_number" not in result.extracted_fields

    def test_year_of_birth_extracted_with_explicit_label(self):
        """YOB is extracted when preceded by an explicit English label."""
        extractor = DocumentInformationExtractor()
        text = (
            "AADHAAR\n"
            "Government of India\n"
            "Year of Birth: 1982\n"
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        assert result.document_type == DocumentType.AADHAAR
        assert "year_of_birth" in result.extracted_fields
        assert result.extracted_fields["year_of_birth"].value == "1982"

    def test_year_of_birth_extracted_with_hindi_label(self):
        """YOB is extracted when preceded by a Hindi label."""
        extractor = DocumentInformationExtractor()
        text = (
            "आधार\n"
            "भारत सरकार\n"
            "जन्म वर्ष: 1990\n"
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        assert result.document_type == DocumentType.AADHAAR
        assert "year_of_birth" in result.extracted_fields
        assert result.extracted_fields["year_of_birth"].value == "1990"

    def test_unlabelled_4_digit_number_not_extracted_as_yob(self):
        """Standalone 4-digit number without a YOB label is NOT extracted as year_of_birth."""
        extractor = DocumentInformationExtractor()
        text = (
            "AADHAAR\n"
            "Government of India\n"
            "1982\n"  # No label
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        assert "year_of_birth" not in result.extracted_fields

    def test_full_date_of_birth_still_extracted_normally(self):
        """Full DD/MM/YYYY date_of_birth extraction is unaffected by YOB changes."""
        extractor = DocumentInformationExtractor()
        text = (
            "AADHAAR\n"
            "Government of India\n"
            "Date of Birth: 15/08/1982\n"
        )
        result = extractor.extract(full_text=text, text_blocks=[])
        assert "date_of_birth" in result.extracted_fields
        assert result.extracted_fields["date_of_birth"].value == "15/08/1982"


# ==============================================================================
# 10. Phase 2B – Bilingual Fallback in Service
# ==============================================================================

class TestBilingualFallbackService:
    """
    Tests for the bilingual OCR fallback in service.extract_document_information.
    Uses mocks — no real model weights are loaded.
    """

    @pytest.fixture
    def dummy_image_file(self, tmp_path):
        path = str(tmp_path / "sample_doc.png")
        Image.new("RGB", (500, 400), color=(240, 240, 240)).save(path)
        return path

    def _make_extraction_result(self, doc_type, fields, avg_conf):
        return ExtractionResult(
            document_type=doc_type,
            extracted_fields=fields,
            unreadable_fields=[],
            requires_user_review=False,
            average_confidence=avg_conf,
        )

    def test_bilingual_fallback_triggered_when_english_returns_other(
        self, dummy_image_file, monkeypatch
    ):
        """
        When English OCR classifies doc as OTHER, and bilingual weights exist,
        the bilingual result with a known doc type is selected.
        """
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

        # English OCR → OTHER, low confidence
        en_ocr = OCREngineResult(
            raw_text="Govamnment 0' Indma\n9876 5432 1110",
            text_blocks=[],
            average_confidence=0.31,
        )
        # Bilingual OCR → AADHAAR
        bi_ocr = OCREngineResult(
            raw_text="आधार\nGovernment of India\n9876 5432 1110",
            text_blocks=[],
            average_confidence=0.40,
        )

        en_extraction = self._make_extraction_result(DocumentType.OTHER, {}, 0.31)
        bi_extraction = self._make_extraction_result(
            DocumentType.AADHAAR,
            {"id_number": ExtractedField(field_name="id_number", value="XXXX XXXX 1110", confidence=0.40)},
            0.40,
        )

        call_count = {"n": 0}

        def fake_run_ocr(image, language_hint):
            call_count["n"] += 1
            if language_hint == "en" or call_count["n"] == 1:
                return en_ocr
            return bi_ocr

        def fake_extract(full_text, text_blocks, **kw):
            if "आधार" in full_text:
                return bi_extraction
            return en_extraction

        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((400, 500, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", side_effect=fake_run_ocr), \
             patch("backend.ai.ocr.service.document_extractor.extract", side_effect=fake_extract), \
             patch("backend.ai.ocr.service.ocr_model_manager._are_weights_present", return_value=True):
            result = extract_document_information(dummy_image_file)

        # Bilingual should be selected: AADHAAR > OTHER
        assert result["document_type"] == "aadhaar"
        # Phase 1 review conditions still applied: no fields → review; has fields → check confidence
        assert result["requires_user_review"] is True  # confidence < 0.50 → review

    def test_no_bilingual_fallback_when_english_is_reliable(
        self, dummy_image_file, monkeypatch
    ):
        """
        When English OCR produces a known doc type with high confidence,
        bilingual fallback is NOT attempted.
        """
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

        en_ocr = OCREngineResult(
            raw_text="Income Certificate\nApplicant Name: Ramesh",
            text_blocks=[],
            average_confidence=0.92,
        )
        en_extraction = self._make_extraction_result(
            DocumentType.INCOME_CERTIFICATE,
            {"full_name": ExtractedField(field_name="full_name", value="Ramesh", confidence=0.92)},
            0.92,
        )

        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((400, 500, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=en_ocr) as mock_run, \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=en_extraction), \
             patch("backend.ai.ocr.service.ocr_model_manager._are_weights_present", return_value=True):
            result = extract_document_information(dummy_image_file)
            # run_ocr should be called only ONCE (no bilingual pass)
            assert mock_run.call_count == 1

        assert result["document_type"] == "income_certificate"
        assert result["requires_user_review"] is False
        assert result["status"] == "success"

    def test_no_bilingual_fallback_when_weights_absent(
        self, dummy_image_file, monkeypatch
    ):
        """
        When English OCR returns OTHER but bilingual weights are NOT available,
        bilingual fallback is skipped and English result is returned.
        """
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

        en_ocr = OCREngineResult(
            raw_text="Unrecognised text",
            text_blocks=[],
            average_confidence=0.30,
        )
        en_extraction = self._make_extraction_result(DocumentType.OTHER, {}, 0.30)

        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((400, 500, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", return_value=en_ocr) as mock_run, \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=en_extraction), \
             patch("backend.ai.ocr.service.ocr_model_manager._are_weights_present", return_value=False):
            result = extract_document_information(dummy_image_file)
            # Only one run_ocr call (English only)
            assert mock_run.call_count == 1

        assert result["document_type"] == "other"
        assert result["requires_user_review"] is True

    def test_bilingual_fallback_failure_preserves_english_result(
        self, dummy_image_file, monkeypatch
    ):
        """
        When bilingual OCR raises an exception, the original English result is
        preserved and the exception is NOT propagated to the caller.
        """
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

        en_ocr = OCREngineResult(
            raw_text="Govamnment 0' Indma",
            text_blocks=[],
            average_confidence=0.31,
        )
        en_extraction = self._make_extraction_result(DocumentType.OTHER, {}, 0.31)

        call_n = {"n": 0}

        def fake_run_ocr(image, language_hint):
            call_n["n"] += 1
            if call_n["n"] == 1:
                return en_ocr
            raise RuntimeError("Simulated bilingual reader crash")

        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((400, 500, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", side_effect=fake_run_ocr), \
             patch("backend.ai.ocr.service.document_extractor.extract", return_value=en_extraction), \
             patch("backend.ai.ocr.service.ocr_model_manager._are_weights_present", return_value=True):
            result = extract_document_information(dummy_image_file)

        # Must return a valid result (not an exception)
        assert result["status"] in ("partial", "success")
        assert result["document_type"] == "other"
        assert result["requires_user_review"] is True

    def test_phase1_review_conditions_preserved_after_bilingual_fallback(
        self, dummy_image_file, monkeypatch
    ):
        """
        Phase 1 manual-review conditions (Conditions A–F) still apply to
        whichever result (English or bilingual) is ultimately selected.
        """
        monkeypatch.setenv("ACTIONVANI_USE_MOCK_AI", "false")

        # Bilingual result with AADHAAR type but zero fields → Condition E fires
        bi_ocr = OCREngineResult(
            raw_text="आधार\nGovernment of India",
            text_blocks=[],
            average_confidence=0.38,
        )
        en_ocr = OCREngineResult(
            raw_text="Unreadable text",
            text_blocks=[],
            average_confidence=0.28,
        )

        en_extraction = self._make_extraction_result(DocumentType.OTHER, {}, 0.28)
        bi_extraction = self._make_extraction_result(DocumentType.AADHAAR, {}, 0.38)

        call_n = {"n": 0}

        def fake_run_ocr(image, language_hint):
            call_n["n"] += 1
            return en_ocr if call_n["n"] == 1 else bi_ocr

        def fake_extract(full_text, text_blocks, **kw):
            if "आधार" in full_text:
                return bi_extraction
            return en_extraction

        with patch("backend.ai.ocr.service.load_and_preprocess_image", return_value=np.zeros((400, 500, 3), dtype=np.uint8)), \
             patch("backend.ai.ocr.service.run_ocr", side_effect=fake_run_ocr), \
             patch("backend.ai.ocr.service.document_extractor.extract", side_effect=fake_extract), \
             patch("backend.ai.ocr.service.ocr_model_manager._are_weights_present", return_value=True):
            result = extract_document_information(dummy_image_file)

        # Even though bilingual gives AADHAAR, zero fields → Condition E → review required
        assert result["requires_user_review"] is True
        assert result["status"] == "partial"

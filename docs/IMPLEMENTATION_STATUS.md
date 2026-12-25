# ActionVani — Implementation Status

*Last audited against source and tests at baseline `v1.0-functional-baseline`.*

| Feature | Status | Primary Source Files | Verification Method | Test Status | Known Limitations |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **ActionVani Auth & Document Vault** | Implemented | `backend/app/api_routes.py`, `backend/app/profile_store.py`, `mobile_app/lib/ui/screens/auth_screen.dart` | Backend pytest + Flutter tests | Passing | Local SQLite persistence only |
| **OCR & PDF Extraction** | Implemented | `backend/ai/ocr/document_extractor.py`, `pdf_processor.py`, `engine.py` | `backend/ai/tests/test_ocr.py`, `test_phase3c2_documents.py` | Passing | Complex/low-DPI scans may require manual review |
| **Whisper STT & Flutter TTS** | Implemented | `backend/ai/speech/service.py`, `mobile_app/lib/services/media_services.dart` | `backend/ai/tests/test_speech.py`, `stage6_media_and_flow_test.dart` | Passing | English primary; Hindi/Kannada deferred |
| **MuRIL Intent Classification** | Implemented | `backend/ai/intent/service.py`, `backend/app/ai_bridge.py` | `backend/ai/tests/test_intent.py` | Passing | English primary focus |
| **Semantic Engine & Field Validation** | Implemented | `backend/app/semantic_engine.py`, `candidate_resolver.py`, `field_validator.py` | `test_semantic_engine_audit.py`, `test_section_c_reliability.py` | Passing | Latency optimization deferred |
| **NSSAP Auth & Draft Isolation** | Implemented | `backend/browser/nssap_portal.py`, `backend/app/workflow_router.py` | `test_nssap_phase2c.py`, `test_section_c_reliability.py` | Passing | Demo portal only (`localhost:3000`) |
| **Autonomous Sections A–G** | Implemented | `backend/app/workflow_orchestrator.py`, `backend/browser/form_filler.py` | `test_section_b_stall_and_recovery.py`, `test_section_c_reliability.py` | Passing | Live speed depends on local Ollama inference |
| **Section H Restricted Banking** | Implemented | `backend/app/banking_service.py`, `mobile_app/lib/ui/overlays/bank_details_dialog.dart`, `home_screen.dart` | `test_section_h_banking.py` (3x live E2E) | Passing | Uses fictional demo accounts; real bank creds prohibited |
| **Section I Document Upload** | Partially Implemented | `backend/app/document_matcher.py`, `workflow_orchestrator.py`, `api_routes.py`, `home_screen.dart` | `test_final_workflow_mobile_e2e.py` | Passing in backend/mock tests | **Known Issue:** Physical Android file-picker/upload edge cases still occur and are scheduled for `enhancement/v2` |
| **Application Preview & Review** | Implemented | `workflow_orchestrator.py`, `home_screen.dart`, `workflow_controller.dart` | `test_final_workflow_mobile_e2e.py`, `workflow_integration_test.dart` | Passing | Inline review edits rely on section correction flow |
| **Mobile CAPTCHA Display & Verify** | Implemented | `workflow_orchestrator.py`, `workflow_router.py`, `captcha_dialog.dart` | `test_final_workflow_mobile_e2e.py`, `final_workflow_ui_test.dart` | Passing (verified on device) | Supports NSSAP `.captcha-display` challenge |
| **Final Submission & Receipts** | Implemented | `workflow_orchestrator.py`, `receipt_store.py`, `home_screen.dart`, `receipts_screen.dart` | `test_final_workflow_mobile_e2e.py` (3x live E2E) | Passing | Requires `ACTIONVANI_DEMO_SUBMISSION_ENABLED=1` |
| **Local-Dev Release APK Connectivity** | Implemented | `mobile_app/lib/services/backend_config.dart`, `AndroidManifest.xml`, `network_security_config.xml` | Physical device launch + ADB reverse | Verified | Requires `--dart-define` flags at build time |

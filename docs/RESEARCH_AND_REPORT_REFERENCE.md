# ActionVani — Academic Research & Technical Report Reference

> **Scope Note:** All claims in this document are grounded strictly in the ActionVani and NSSAP source codebases. NSSAP (`http://localhost:3000`) is a locally developed demonstration portal; no official government portal integration or external production deployment is claimed.

---

## Abstract

ActionVani is a document-aware, conversational AI execution agent designed to assist citizens in completing complex, multi-section government scholarship applications from an Android smartphone. Unlike conventional informational chatbots or standalone OCR tools, ActionVani integrates PyMuPDF and EasyOCR document extraction, user-verified provenance storage, Whisper speech recognition, MuRIL intent classification, local Llama 3 8B semantic reasoning (via Ollama), deterministic field validation, and Playwright browser automation behind a FastAPI WebSocket orchestrator. Evaluated against the local National Student Scholarship Assistance Portal (NSSAP) demonstration environment across Sections A–I, preview, mobile CAPTCHA verification, explicit submission consent, and acknowledgement PDF retrieval, ActionVani demonstrates end-to-end mobile-driven form execution with strict human-in-the-loop and privacy boundaries.

---

## 1. Problem Statement & Motivation

Citizens applying for public welfare and scholarship schemes face fragmented web portals characterized by:
1. Heterogeneous form terminology across portals and sections (e.g., *Register Number* vs. *Examination Registration Number*).
2. Repeated manual re-entry of data already present on uploaded certificates and identity cards.
3. Strict portal constraints on date formats, dropdown options, numeric counts, and document file sizes/extensions.
4. Poor mobile ergonomics on desktop-oriented web portals.

---

## 2. Research Objectives

1. Design a **separated identity architecture** preserving citizen document ownership independently of target portal authentication.
2. Implement **comprehensive document intelligence** combining native PDF parsing and image OCR with user verification and provenance tracking.
3. Build a **centralized semantic resolution and validation engine** (`SemanticEngine` + `FieldValidator`) combining deterministic aliases, lexical similarity, and bounded LLM reasoning.
4. Enforce **human-in-the-loop security gates** for restricted banking, manual CAPTCHA verification, Applicant Declaration, and final submission.
5. Deliver a **mobile-first execution experience** where the desktop Playwright browser operates as invisible backend infrastructure.

---

## 3. Existing Solution Limitations

- **Static Q&A Chatbots**: Provide instructions without inspecting live DOM state or executing portal actions.
- **Standalone OCR Utilities**: Extract raw text without semantic mapping, cross-document conflict detection, or portal validation.
- **Fragile RPA Scripts**: Rely on brittle positional selectors and hardcoded applicant fixtures, failing on layout or wording variations.

---

## 4. Proposed Methodology & System Architecture

ActionVani follows an **Observe -> Retrieve -> Plan -> Execute -> Verify -> Advance/Ask** loop per form section:
- **Client Layer (`mobile_app/`)**: Flutter Android client communicating over WebSocket (`/ws/session`) and authenticated REST (`/api/*`), with `WorkflowController` managing `workflow_seq` and `draft_revision`.
- **Control & Persistence (`backend/app/`)**: FastAPI server, `WorkflowRouter` (authoritative state machine), SQLite stores (`profile_store.py`, `receipt_store.py`), and `WorkflowOrchestrator` (single-thread Playwright executor).
- **AI Modules (`backend/ai/`)**:
  - Speech-to-Text: Whisper (`backend/ai/speech/`).
  - Intent Classification: MuRIL (`backend/ai/intent/`).
  - Document Extraction: PyMuPDF + EasyOCR (`backend/ai/ocr/`).
  - Semantic Reasoning: Local Llama 3 8B via Ollama (`backend/ai/reasoning/`).

---

## 5. Algorithms, Models & Technical Novelty

1. **Layered Hybrid Semantic Retrieval (`semantic_engine.py`, `candidate_resolver.py`)**: Resolves fields via (a) confirmed application answers, (b) verified profile facts, (c) verified document facts, (d) semantic aliases and lexical matching, and (e) bounded section-level Llama 3 8B reasoning constrained to source-fact references (never fabricating values).
2. **Centralized Semantic Field Validation (`field_validator.py`)**: Enforces domain constraints prior to draft persistence and browser execution (e.g., rejecting numeric values in occupation/bank/branch fields, treating `0` as valid income, enforcing `earningMembers <= familyMembers`, and resolving guardian occupation deterministically from verified parental relationships).
3. **Mobile-Bound CAPTCHA Delivery (`workflow_orchestrator.py`, `captcha_dialog.dart`)**: Captures live `.captcha-display` PNG screenshots with single-use `captcha_challenge_id` tokens for manual solving on Android without OCR/LLM CAPTCHA bypassing.
4. **Guarded Single-Use Submission Authorization (`session_store.py`, `workflow_orchestrator.py`)**: Binds final submission to preview SHA-256 fingerprint, verified CAPTCHA, accepted declaration, and `(session_id, draft_revision)`.

---

## 6. Results, Validation & Limitations

- **Validation**: Verified via backend pytest suites (including 3x consecutive live Playwright runs on NSSAP Sections A–C–D, Section H, and Section I -> Preview -> CAPTCHA -> Declaration -> Submission -> Acknowledgement PDF) and Flutter widget/integration tests. Exact current counts are recorded in [TESTING_AND_VALIDATION.md](TESTING_AND_VALIDATION.md).
- **Limitations**:
  - Target portal is the custom local NSSAP demonstration portal (`localhost:3000`), not a live government server.
  - Physical Android Section I document upload edge cases remain under active investigation for `enhancement/v2`.
  - Latency optimization and comprehensive Hindi/Kannada evaluation are deferred to `enhancement/v2`.
- **Conclusion**: ActionVani establishes a complete, security-preserving, mobile-driven AI execution baseline (`v1.0-documented-baseline`) ready for iterative enhancement and academic evaluation.

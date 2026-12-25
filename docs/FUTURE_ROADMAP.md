# ActionVani — Future Enhancement Roadmap (`enhancement/v2`)

The following milestones are planned on the `enhancement/v2` branch after baseline `v1.0-documented-baseline`:

1. **Latency Profiling & Performance Optimization**
   - Profile end-to-end execution across PyMuPDF/EasyOCR, Ollama Llama 3 8B inference, Playwright DOM extraction/navigation, and WebSocket round-trips.
   - Cache non-sensitive section semantic plans and minimize redundant LLM calls.
2. **Document Upload Reliability & Document Intelligence**
   - Resolve remaining physical Android file-picker URI / upload edge cases in Section I.
   - Expand table extraction, multi-page PDF layout handling, and unfamiliar-label retrieval.
3. **Natural Conversational Interaction**
   - Improve free-form mid-workflow clarifications, corrections, and intent switching without brittle phrasing assumptions.
4. **Multiple-Field Answers & Contextual Reasoning**
   - Support single-utterance multi-field replies (e.g., providing city, taluk, and PIN code together) with deterministic validation.
5. **Multilingual Interaction Improvements**
   - Complete end-to-end validation and prompt/response localization for Hindi and Kannada alongside English.
6. **UI/UX & Accessibility Improvements**
   - Refine Section I checklist feedback, inline review field editing, and voice-first accessibility cues.
7. **Workflow Recovery & Session Resilience**
   - Strengthen automatic reconciliation after backend restarts, browser context drops, or network interruptions.
8. **Headless Execution & Deployment Readiness**
   - Harden headless Chromium execution and TLS (`wss://` / `https://`) deployment configuration.
9. **Security & Reliability Improvements**
   - Expand automated fault-injection tests, secret-redaction checks, and cross-user isolation audits.
10. **Final Demonstration Preparation**
    - Execute end-to-end rehearsal scripts across multiple synthetic citizen profiles for academic evaluation.

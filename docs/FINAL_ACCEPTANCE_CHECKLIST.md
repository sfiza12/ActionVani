# ActionVani — Final Personal Acceptance Review Checklist

> **Instructions for Project Owner:** Every item below is `[ ]` (pending personal acceptance). Do not mark any step as passed until personally verified on the laptop and physical Samsung Galaxy A13 (`RZ8T40FTQLK`).

---

## 1. Environment Startup & Connectivity
1. [ ] Run `ActionVani\scripts\start_dev.ps1` from PowerShell.
   - Verify NSSAP is reachable at `http://localhost:3000`.
   - Verify Ollama is reachable at `http://127.0.0.1:11434`.
   - Verify FastAPI `/health` returns `200 OK` at `http://127.0.0.1:8000/health`.
   - Confirm `ACTIONVANI_DEMO_SUBMISSION_ENABLED=0` by default.
2. [ ] Connect Samsung Galaxy A13 via USB (`adb devices` shows `RZ8T40FTQLK device`) and verify `adb reverse tcp:8000 tcp:8000`.
3. [ ] Install APK preserving data:
   `adb -s RZ8T40FTQLK install -r ActionVani\mobile_app\build\app\outputs\flutter-apk\app-debug.apk`
4. [ ] Launch app and verify **Backend Connection** card shows `ws://127.0.0.1:8000/ws/session` (or current Wi-Fi IP) and passes **Test Connection**.

## 2. Authentication & Biometrics
5. [ ] **Create Account (Signup):** Register a new ActionVani account with email + >=8-char password. Confirm duplicate email returns a real error and does not enter demo mode.
6. [ ] **Login & Invalid Credentials:** Enter an incorrect password and confirm real error feedback (no silent demo fallback). Log in with valid credentials.
7. [ ] **Biometrics (Physical Device):** Open **Profile -> Security & Biometrics**, enable biometric unlock, lock/logout, and verify native biometric prompt unlocks using validated `/api/auth/me` token.

## 3. Multilingual Switching, Voice & TTS
8. [ ] **Language Persistence:** Switch language (`English` -> `हिन्दी` -> `ಕನ್ನಡ`), restart the app, and verify the selected language persists across Home and Profile.
9. [ ] **Voice Input:** Tap the large microphone button in English, Hindi, and Kannada, speak a short sentence, and verify real Whisper transcription (`openai/whisper-small` EN/HI; `vasista22/whisper-kannada-medium` KN).
10. [ ] **Text-to-Speech:** Verify spoken responses play in available device voices and show clear text fallback if Hindi or Kannada TTS voice data is missing on the phone.

## 4. Document Vault, Batch Upload, Verification & Profile
11. [ ] **Multi-Document Batch Upload:** Select all 10 synthetic documents in `sample documents/`, verify staging list, per-file upload + OCR progress, and partial-failure retry if simulated.
12. [ ] **Document Review & Verification:** Inspect human-readable field labels, fix any OCR noise (e.g., `SUNITA SHARMARD` -> `SUNITA SHARMA`, `Vijayanagar Znd, Stage`), and tap **Approve & Verify**.
13. [ ] **Category Edit & Reprocess:** Edit a document category, tap **Reprocess** on a document, and confirm original file remains intact.
14. [ ] **Structured Verified Profile & Personal Info:** Inspect grouped sections (Personal, Contact & Address, Family & Income, Class 10, Class 12, Current Education) and confirm bank account numbers are hidden. Edit a field in **Profile -> Personal information** and verify persistence.

## 5. NSSAP Portal Connection & Live Sections A–I Execution
15. [ ] **Portal-Account Connection:** In **Profile -> NSSAP Portal Account** (or during portal login prompt), register/connect an applicant-specific NSSAP account (not `rahul.demo`).
16. [ ] **Scholarship Initiation & Mid-Workflow Language Switch:** Start a scholarship request in English, switch to Hindi/Kannada on a pending question, and confirm pending question preserves ID and translates prompt.
17. [ ] **Sections A–G Execution:** Observe headed Playwright on the laptop filling Section A–G from verified documents, handling grouped answers (e.g. Taluk + PIN + `sameAsCommunication`), and asking only genuinely missing items.
18. [ ] **Workflow Interruption & Recovery:** Ask *"Why do you need this?"*, pause, resume, and verify previous confirmed answers are preserved.
19. [ ] **Section H (Banking):** Confirm restricted bank details are entered only through the secure Banking dialog (or manual browser) and masked in preview.
20. [ ] **Section I (Attachments):** Verify document slots match the 10 uploaded synthetic files cleanly.

## 6. Review, Manual CAPTCHA, Submission & Receipts
21. [ ] **Application Review:** Inspect extracted portal preview, verify masked banking details, and confirm review.
22. [ ] **Manual CAPTCHA Checkpoint:** Complete CAPTCHA manually in the headed browser (do not automate).
23. [ ] **Explicit Final Submission (Only When Authorized):** Accept final declaration and authorize submission explicitly (requires `ACTIONVANI_DEMO_SUBMISSION_ENABLED=1` if testing real final submit).
24. [ ] **Application Tracking & Receipts:** Open **Activity** and **Receipts**, verify reference number, download portal-generated PDF acknowledgement, and verify cross-user isolation.
25. [ ] **Logout & Re-login:** Tap **Logout**, verify return to genuine LoginScreen, log back in, and verify documents, profile, and application history remain intact.

# ActionVani — Deployment & Local Development Guide

## 1. Prerequisites

- **Python**: 3.11+ with virtual environment at `ActionVani\.venv`
- **Node.js**: 18+ (for the local NSSAP Vite/React demonstration portal)
- **Ollama**: Running locally on `127.0.0.1:11434` with `llama3:latest`
- **Flutter SDK**: Installed and on `PATH`, with Android SDK & `adb`
- **Playwright**: Chromium installed inside `.venv` (`playwright install chromium`)

---

## 2. Environment Setup

### Backend Dependencies
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani"
python -m venv .venv
.\.venv\Scripts\pip.exe install -r backend\requirements.txt
.\.venv\Scripts\playwright.exe install chromium
```

### Non-Secret Demonstration Environment Variables
| Variable | Value | Purpose |
| :--- | :--- | :--- |
| `ACTIONVANI_HEADED` | `1` (or `0` for headless) | Shows Playwright Chromium window on laptop |
| `ACTIONVANI_DEMO_PORTAL_ENABLED` | `1` | Enables local NSSAP portal adapter (`localhost:3000`) |
| `ACTIONVANI_ALLOW_SYNTHETIC_BANKING` | `1` | Enables fictional demo banking on allowlisted local NSSAP |
| `ACTIONVANI_DEMO_SUBMISSION_ENABLED` | `1` | Enables guarded final demo submission after CAPTCHA & consent |

---

## 3. Startup Commands

### A. Start NSSAP Demonstration Portal (Separate Local Repo)
```powershell
cd "C:\Users\Priyanka Mandloi\Downloads\national-student-scholarship-assistance-portal-(nssap)"
npm install
npm run dev
```
Accessible at `http://localhost:3000`.

### B. Start ActionVani FastAPI Backend
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani\backend"
Get-NetTCPConnection -LocalPort 8000 -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
$env:ACTIONVANI_HEADED="1"
$env:ACTIONVANI_DEMO_PORTAL_ENABLED="1"
$env:ACTIONVANI_ALLOW_SYNTHETIC_BANKING="1"
$env:ACTIONVANI_DEMO_SUBMISSION_ENABLED="1"
..\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### C. Health Check
```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/health"
```
Expected response: `{"status":"ok","message":"ActionVani backend is running."}`.

---

## 4. Flutter Release APK Build & Device Installation

### Build Release APK with Local-Development Flags
```powershell
cd "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani\mobile_app"
flutter build apk --release --dart-define=ACTIONVANI_BACKEND_URL=ws://127.0.0.1:8000/ws/session --dart-define=ACTIONVANI_ALLOW_PLAINTEXT_DEV=true
```
Output APK: `ActionVani\mobile_app\build\app\outputs\flutter-apk\app-release.apk`.

> **Security Note:** Do not omit `--dart-define=ACTIONVANI_ALLOW_PLAINTEXT_DEV=true` for USB ADB testing; release builds intentionally block `ws://` outside explicit local-dev builds, and `network_security_config.xml` restricts cleartext strictly to `127.0.0.1` and `localhost`.

### Install APK & Configure ADB Reverse (Preserves App Data)
```powershell
adb devices
adb install -r "C:\Users\Priyanka Mandloi\OneDrive\Documents\ActionVani\ActionVani\mobile_app\build\app\outputs\flutter-apk\app-release.apk"
adb reverse tcp:8000 tcp:8000
```

---

## 5. Troubleshooting

- **`[Errno 10048]` on port 8000**: Another `uvicorn` process is already bound to `8000`. Run the `Stop-Process` line above before starting.
- **`Plaintext ws:// connections are disabled outside local development`**: Rebuild the APK with both `--dart-define` flags shown in Section 4.
- **Phone cannot reach `127.0.0.1:8000`**: Re-run `adb reverse tcp:8000 tcp:8000` after reconnecting the USB cable.
- **Browser window not visible on laptop**: Ensure `$env:ACTIONVANI_HEADED="1"` is set in the same PowerShell session before starting `uvicorn`.

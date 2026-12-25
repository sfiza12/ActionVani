<#
.SYNOPSIS
  ActionVani Release Development Launch Script
  Starts NSSAP (localhost:3000), Ollama (127.0.0.1:11434), ActionVani FastAPI backend
  (127.0.0.1:8000 with real AI models and headed Playwright), ADB reverse, and Android app.
#>
$ErrorActionPreference = "Continue"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
$NssapDir = "C:\Users\Priyanka Mandloi\Downloads\national-student-scholarship-assistance-portal-(nssap)"
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"

Write-Host "1. Checking NSSAP on http://localhost:3000..."
try {
    $null = Invoke-WebRequest -Uri "http://localhost:3000" -UseBasicParsing -TimeoutSec 2
    Write-Host "   NSSAP already running on port 3000."
} catch {
    Write-Host "   Starting NSSAP Vite dev server on port 3000..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/c cd /d `"$NssapDir`" && npm run dev -- --port 3000 --bypass-lock" -WindowStyle Minimized
    Start-Sleep -Seconds 2
}

Write-Host "2. Checking Ollama on http://127.0.0.1:11434..."
try {
    $null = Invoke-RestMethod -Uri "http://127.0.0.1:11434/api/tags" -TimeoutSec 2
    Write-Host "   Ollama daemon already running."
} catch {
    Write-Host "   Starting Ollama daemon..."
    Start-Process -FilePath "ollama" -ArgumentList "serve" -WindowStyle Minimized
    Start-Sleep -Seconds 2
}

Write-Host "3. Checking ActionVani FastAPI backend on http://127.0.0.1:8000..."
$backendRunning = $false
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:8000/health" -TimeoutSec 2
    if ($health) {
        $backendRunning = $true
        Write-Host "   FastAPI backend already running on port 8000."
    }
} catch {}

if (-not $backendRunning) {
    Write-Host "   Starting FastAPI backend with real AI, headed Playwright, and submission disabled..."
    $env:ACTIONVANI_CONVERSATIONAL_LLM = "1"
    $env:ACTIONVANI_OLLAMA_URL = "http://127.0.0.1:11434"
    $env:ACTIONVANI_OLLAMA_MODEL = "llama3:latest"
    $env:ACTIONVANI_REASONING_TIMEOUT = "25.0"
    $env:ACTIONVANI_USE_MOCK_AI = "0"
    $env:ACTIONVANI_USE_MOCK_SPEECH = "0"
    $env:ACTIONVANI_DEMO_MODE = "1"
    $env:ACTIONVANI_DEMO_PORTAL_ENABLED = "1"
    $env:ACTIONVANI_DEMO_PORTAL_URL = "http://localhost:3000"
    $env:ACTIONVANI_HEADLESS = "0"
    $env:ACTIONVANI_PLAYWRIGHT_HEADLESS = "0"
    $env:ACTIONVANI_DEMO_SUBMISSION_ENABLED = "0"

    Start-Process -FilePath $VenvPython -ArgumentList "-m uvicorn app.main:app --host 127.0.0.1 --port 8000" -WorkingDirectory (Join-Path $RepoRoot "backend")
}

Write-Host "4. Checking ADB device and configuring reverse tcp:8000 -> tcp:8000..."
$adbOut = (adb devices) -join "`n"
if ($adbOut -match "\tdevice\b") {
    adb reverse tcp:8000 tcp:8000
    adb shell monkey -p com.example.mobile_app -c android.intent.category.LAUNCHER 1
} else {
    Write-Host "   No Android device connected via ADB. Reconnect device and run: adb reverse tcp:8000 tcp:8000"
}

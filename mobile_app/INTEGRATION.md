# Flutter and backend connectivity check

## Scope and flow

The existing Flutter screens remain the M1 UI. `lib/services/session_service.dart` is the minimal M2-owned client boundary, and the existing FastAPI `/ws/session` endpoint owns M3 session creation and message acknowledgment. The connectivity panel is separate from the existing sample voice interaction. It does not run speech, AI, OCR, database persistence, Playwright, or portal actions.

The client opens the WebSocket and sends `session.start`. The server returns `session.ready` with its generated session ID and revision. The client then sends a test message using `client.text.test`; the backend validates but does not store its text and replies with `client.text.test_result`. All messages use the existing strict four-field envelope:

```json
{
  "event": "client.text.test",
  "session_id": "<server-issued-session-id>",
  "request_id": "<unique-request-id>",
  "data": {"text": "Hello ActionVaani, testing backend connection."}
}
```

`client.text.test` is the one small addition to the backend router because the existing `user.text.submit` event writes citizen data into the application draft and is not a safe generic connectivity test. Its response contains a fixed acknowledgment, not an AI-generated answer. No message is resent automatically after disconnect.

## Configure and run on Android

The URL is centralized in `lib/services/backend_config.dart`. The default `ws://10.0.2.2:8000/ws/session` supports the standard Android emulator. For a physical phone, use the laptop's LAN IPv4 address as a single build-time override.

From the repository root, find the laptop IPv4 address:

```powershell
Get-NetIPAddress -AddressFamily IPv4 |
  Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
  Select-Object InterfaceAlias, IPAddress
```

Use the Wi-Fi adapter address. Start the backend from `backend/` in PowerShell (the backend README's development environment is `.venv`):

The isolated `backend/.venv-test` used for pytest contains only the approved test packages and does not include Uvicorn; use the project's normal backend development environment to start the server.

```powershell
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Check the firewall profiles:

```powershell
Get-NetFirewallProfile | Select-Object Name, Enabled, DefaultInboundAction
```

If Windows Firewall prompts, allow Python/Uvicorn on the **Private** network. If needed, run this in an elevated PowerShell to add a narrowly scoped inbound rule:

```powershell
New-NetFirewallRule -DisplayName "ActionVani FastAPI dev 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private
```

Keep the phone and laptop on the same Wi-Fi. Do not expose this development server to a public network.

From a second PowerShell window at the repository root, replace the example address with the laptop's Wi-Fi IPv4 address:

```powershell
cd mobile_app
flutter pub get
flutter run -d <ANDROID_DEVICE_ID> --dart-define=ACTIONVANI_BACKEND_URL=ws://192.168.1.25:8000/ws/session
```

Use `adb devices` to find the device ID. After opening the home screen, tap **Connect / reconnect** and confirm **Status: Connected**. Enter a non-sensitive message such as `Hello ActionVaani, testing backend connection.` and tap **Send test message**. Confirm the fixed backend acknowledgment appears. The backend does not log the message content. Check the Uvicorn console for the WebSocket connection; application messages are not logged by this test handler.

If connection fails, check that the phone and laptop share Wi-Fi, that the selected address is the laptop's active Wi-Fi IPv4 address, that port 8000 is allowed on the Private profile, and that the server is bound to `0.0.0.0`. Debug Android cleartext support is limited to `src/debug/AndroidManifest.xml`; release configuration is unchanged.

## Automated tests

From the repository root:

```powershell
cd mobile_app
flutter test
flutter analyze
cd ..\backend
.\.venv-test\Scripts\python.exe -m pytest tests/test_websocket.py -q
.\.venv-test\Scripts\python.exe -m pytest -q
```

The Flutter service test runs an in-process WebSocket server and verifies the handshake, envelope, session ID, and acknowledgment. It does not replace the physical-device check. The backend test suite exercises the session handshake, acknowledgment, invalid payload, and existing M3–M4 regressions.

## Limitations

- Backend test text is deliberately not persisted or returned verbatim.
- Disconnecting ends the current socket session. Reconnect starts a new session; pending user messages are not replayed.
- Backend URL configuration is a build-time `--dart-define`; development `ws://` must not be used for production.
- The existing login and voice conversation are still labeled demo behavior. This connectivity check is not the final voice/AI pipeline.

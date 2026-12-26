import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';

import '../database/session_dao.dart';
import 'backend_config.dart';
import 'platform_web_helper.dart';
import 'sensitive_input.dart';
import 'websocket/websocket_client.dart';
import 'websocket/websocket_message.dart';

enum SessionConnectionState {
  disconnected,
  connecting,
  connected,
  sending,
  error,
}

enum BackendConnectionPhase {
  disconnected,
  unreachable,
  httpReachable,
  wsConnecting,
  wsConnected,
  sessionEstablished,
  authFailed,
  connectionLost,
}

class BackendTextResult {
  const BackendTextResult({required this.message});

  final String message;
}

/// Unified session lifecycle service combining server-issued session ID
/// handshake, Member 2's WebSocketClient/WebSocketMessage transport, and
/// optional local SessionDao persistence.
///
/// Automatic reconnection is intentionally not implemented because the backend
/// creates a new in-memory Playwright/session context per WebSocket connection
/// and does not support resuming an old session ID.
class SessionService extends ChangeNotifier {
  SessionService({
    String? websocketUrl,
    WebSocketClient? webSocketClient,
    SessionDao? sessionDao,
    Duration handshakeTimeout = const Duration(seconds: 8),
    Duration requestTimeout = const Duration(seconds: 45),
  }) : _explicitWebsocketUrl = websocketUrl,
       _client =
           webSocketClient ??
           WebSocketClient(
             serverUrl: websocketUrl ?? BackendConfig.websocketUrl,
             serverUrlResolver: websocketUrl == null
                 ? () => BackendConfig.websocketUrl
                 : null,
           ),
       _sessionDao = sessionDao,
       _handshakeTimeout = handshakeTimeout,
       _requestTimeout = requestTimeout {
    _messageSubscription = _client.messages.listen(
      _handleIncomingMessage,
      onError: (_) => _fail('Received an invalid response from the backend.'),
    );
    _stateSubscription = _client.connectionStates.listen(_handleClientState);
  }

  final String? _explicitWebsocketUrl;
  final WebSocketClient _client;
  final SessionDao? _sessionDao;
  final Duration _handshakeTimeout;
  final Duration _requestTimeout;

  final StreamController<WebSocketMessage> _messageController =
      StreamController<WebSocketMessage>.broadcast();

  StreamSubscription<WebSocketMessage>? _messageSubscription;
  StreamSubscription<WebSocketConnectionState>? _stateSubscription;

  Completer<void>? _ready;
  Completer<BackendTextResult>? _pendingText;

  SessionConnectionState _state = SessionConnectionState.disconnected;
  BackendConnectionPhase _phase = BackendConnectionPhase.disconnected;
  String? _sessionId;
  String? _error;
  String? _startRequestId;
  String? _textRequestId;
  int _requestCounter = 0;
  bool _disposed = false;
  bool _intentionalDisconnect = false;

  SessionConnectionState get state => _state;
  BackendConnectionPhase get connectionPhase => _phase;
  String get currentWebsocketUrl =>
      _explicitWebsocketUrl ?? _client.effectiveServerUrl;
  String get connectionStatusLabel => switch (_phase) {
    BackendConnectionPhase.disconnected => 'Disconnected',
    BackendConnectionPhase.unreachable => 'Backend unreachable',
    BackendConnectionPhase.httpReachable => 'HTTP connection successful',
    BackendConnectionPhase.wsConnecting => 'WebSocket connecting',
    BackendConnectionPhase.wsConnected => 'WebSocket connected',
    BackendConnectionPhase.sessionEstablished => 'Session established',
    BackendConnectionPhase.authFailed => 'Authentication failed',
    BackendConnectionPhase.connectionLost => 'Connection lost',
  };
  String? get error => _error;
  String? get sessionId => _sessionId;
  bool get isConnected => _state == SessionConnectionState.connected;
  bool get isSessionReady =>
      _sessionId != null &&
      (_state == SessionConnectionState.connected ||
          _state == SessionConnectionState.sending);

  /// Broadcast stream of validated incoming backend messages.
  Stream<WebSocketMessage> get messages => _messageController.stream;

  String _nextRequestId() =>
      'mobile-${DateTime.now().microsecondsSinceEpoch}-${_requestCounter++}';

  /// Connects to the backend WebSocket, sends `session.start`, waits for
  /// `session.ready`, adopts the server-issued `session_id`, and persists it
  /// locally if a [SessionDao] is configured.
  Future<void> connect() async {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }
    if (_state == SessionConnectionState.connecting || isConnected) {
      return;
    }

    _intentionalDisconnect = false;
    _error = null;
    _sessionId = null;
    _startRequestId = _nextRequestId();
    final ready = _ready = Completer<void>();
    // Prevent unhandled zone errors if _client.connect() fails before ready.future is awaited.
    ready.future.ignore();
    _setState(SessionConnectionState.connecting);

    try {
      await _client.connect().timeout(_handshakeTimeout);

      final startMessage = WebSocketMessage(
        event: 'session.start',
        sessionId: 'client-placeholder',
        requestId: _startRequestId!,
        data: const <String, dynamic>{},
      );
      _client.sendMessage(startMessage);

      await ready.future.timeout(_handshakeTimeout);
    } catch (_) {
      if (_state != SessionConnectionState.error) {
        _fail('Could not connect to the ActionVani backend.');
      }
      rethrow;
    }
  }

  /// Sends an application event using the adopted server-issued `session_id`
  /// and returns the generated `request_id`.
  String sendEvent(String event, Map<String, dynamic> data) {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }
    if (!isSessionReady || !_client.isConnected || _sessionId == null) {
      throw StateError('Session is not ready. Connect before sending events.');
    }
    if (event.trim().isEmpty) {
      throw ArgumentError.value(event, 'event', 'must not be empty');
    }

    final requestId = _nextRequestId();
    final message = WebSocketMessage(
      event: event,
      sessionId: _sessionId!,
      requestId: requestId,
      data: data,
    );
    _client.sendMessage(message);
    return requestId;
  }

  /// Sends a connectivity test message (`client.text.test`) and awaits
  /// `client.text.test_result`. Preserved for [BackendTestPanel] compatibility.
  Future<BackendTextResult> sendTestMessage(String text) async {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }
    if (!isSessionReady || !_client.isConnected || _sessionId == null) {
      throw StateError('Connect to the backend before sending a test message.');
    }
    if (_pendingText != null) {
      throw StateError('A message is already being sent.');
    }
    final cleanText = text.trim();
    if (cleanText.isEmpty) {
      throw ArgumentError.value(text, 'text', 'must not be empty');
    }
    if (SensitiveInput.containsSensitiveInput(cleanText)) {
      throw StateError(
        'Sensitive information cannot be sent using the connectivity test.',
      );
    }

    final pending = _pendingText = Completer<BackendTextResult>();
    _setState(SessionConnectionState.sending);
    try {
      _textRequestId = sendEvent('client.text.test', {'text': cleanText});
      return await pending.future.timeout(_requestTimeout);
    } catch (_) {
      if (identical(_pendingText, pending)) {
        _pendingText = null;
        _textRequestId = null;
      }
      if (_state == SessionConnectionState.sending) {
        _setState(SessionConnectionState.connected);
      }
      rethrow;
    }
  }

  void _handleClientState(WebSocketConnectionState clientState) {
    if (_disposed || _intentionalDisconnect) {
      return;
    }
    // Broadcast state changes can arrive after a reconnect has already moved
    // the transport forward. Ignore stale notifications from the old socket.
    if (clientState != _client.state) {
      return;
    }
    if (clientState == WebSocketConnectionState.error) {
      _phase = BackendConnectionPhase.unreachable;
      _fail('WebSocket connection failed.');
    } else if (clientState == WebSocketConnectionState.connected &&
        _sessionId == null &&
        _state == SessionConnectionState.connecting) {
      _phase = BackendConnectionPhase.wsConnected;
      notifyListeners();
    } else if (clientState == WebSocketConnectionState.disconnected &&
        _state != SessionConnectionState.disconnected &&
        _state != SessionConnectionState.error) {
      final wasEstablished = _sessionId != null;
      unawaited(_markSessionStatus('disconnected'));
      _sessionId = null;
      _completeReadyError('Connection closed before session.ready arrived.');
      _completePendingError('Connection closed before a response arrived.');
      _phase = wasEstablished
          ? BackendConnectionPhase.connectionLost
          : BackendConnectionPhase.disconnected;
      _setState(SessionConnectionState.disconnected);
    }
  }

  void _handleIncomingMessage(WebSocketMessage message) {
    if (_disposed) {
      return;
    }

    if (message.event == 'session.ready') {
      final data = message.data;
      if (_state == SessionConnectionState.connected &&
          message.sessionId == _sessionId &&
          message.requestId == _startRequestId) {
        // Treat a repeated copy of the active handshake as idempotent.
        return;
      }
      if (_state != SessionConnectionState.connecting ||
          message.requestId != _startRequestId ||
          message.sessionId.trim().isEmpty ||
          data is! Map<String, dynamic> ||
          data['revision'] is! int) {
        _fail('Received an invalid response from the backend.');
        return;
      }
      _sessionId = message.sessionId;
      unawaited(_persistNewSession(message.sessionId));
      _phase = BackendConnectionPhase.sessionEstablished;
      _setState(SessionConnectionState.connected);
      if (!(_ready?.isCompleted ?? true)) {
        _ready!.complete();
      }
      _emitMessage(message);
      return;
    }

    // Ignore/reject non-handshake frames arriving before handshake completes.
    if (_sessionId == null) {
      _fail('Received an unexpected message before session.ready.');
      return;
    }

    // Ignore stale/foreign frames that do not belong to the active session.
    if (message.sessionId != _sessionId) {
      return;
    }

    if (message.event == 'client.text.test_result') {
      final pending = _pendingText;
      final data = message.data;
      if (pending != null &&
          message.requestId == _textRequestId &&
          message.sessionId == _sessionId &&
          data is Map<String, dynamic> &&
          data['message'] is String) {
        _pendingText = null;
        _textRequestId = null;
        if (!pending.isCompleted) {
          pending.complete(
            BackendTextResult(message: data['message'] as String),
          );
        }
        _setState(SessionConnectionState.connected);
        _emitMessage(message);
        return;
      }
    }

    if (message.event == 'error') {
      final pending = _pendingText;
      if (pending != null &&
          message.sessionId == _sessionId &&
          message.requestId == _textRequestId &&
          !pending.isCompleted) {
        _pendingText = null;
        _textRequestId = null;
        pending.completeError(StateError('Backend rejected the test message.'));
        _setState(SessionConnectionState.connected);
        _emitMessage(message);
        return;
      }
    }

    _emitMessage(message);
  }

  void _emitMessage(WebSocketMessage message) {
    if (!_disposed && !_messageController.isClosed) {
      _messageController.add(message);
    }
  }

  Future<void> _persistNewSession(String sessionId) async {
    final dao = _sessionDao;
    if (dao == null) return;
    try {
      await dao.insertSession(sessionId, status: 'active');
    } catch (_) {
      // Local persistence failures must not corrupt the active WebSocket session.
    }
  }

  Future<void> _markSessionStatus(String status) async {
    final dao = _sessionDao;
    final sid = _sessionId;
    if (dao == null || sid == null) return;
    try {
      await dao.updateSessionStatus(sid, status);
    } catch (_) {
      // Local persistence failures must not corrupt disconnect/cleanup flow.
    }
  }

  void _completeReadyError(String message) {
    final ready = _ready;
    if (ready != null && !ready.isCompleted) {
      ready.completeError(StateError(message));
    }
  }

  void _completePendingError(String message) {
    final pending = _pendingText;
    _pendingText = null;
    _textRequestId = null;
    if (pending != null && !pending.isCompleted) {
      pending.completeError(StateError(message));
    }
  }

  void _fail(String message) {
    if (_disposed) {
      return;
    }
    _error = message;
    _setState(SessionConnectionState.error);
    _completeReadyError(message);
    _completePendingError(message);
    unawaited(_markSessionStatus('failed'));
    _sessionId = null;
    unawaited(_client.disconnect());
  }

  void _setState(SessionConnectionState value) {
    if (_disposed) {
      return;
    }
    _state = value;
    notifyListeners();
  }

  /// Intentionally disconnects the WebSocket session and records `'disconnected'`.
  /// Use [completeSession] only when an application workflow has genuinely completed.
  Future<void> disconnect() => _disconnectWithStatus('disconnected');

  /// Marks a genuinely completed workflow session as `'completed'` and closes
  /// the WebSocket connection.
  Future<void> completeSession() => _disconnectWithStatus('completed');

  Future<void> _disconnectWithStatus(String status) async {
    if (_disposed) {
      return;
    }
    _intentionalDisconnect = true;
    await _markSessionStatus(status);
    _sessionId = null;
    _error = null;
    _completeReadyError('Disconnected before session.ready arrived.');
    _completePendingError('Disconnected before a response arrived.');
    await _client.disconnect();
    _intentionalDisconnect = false;
    _phase = BackendConnectionPhase.disconnected;
    _setState(SessionConnectionState.disconnected);
  }

  /// Probes the backend `/health` HTTP endpoint without modifying WebSocket state.
  static Future<({bool ok, BackendConnectionPhase phase, String message})>
  testHttpConnection({
    String? httpBaseUrl,
    HttpClient Function()? clientFactory,
    Duration timeout = const Duration(seconds: 4),
  }) async {
    final base = (httpBaseUrl ?? BackendConfig.httpBaseUrl).trim();
    if (kIsWeb) {
      try {
        final res = await webFetch(
          method: 'GET',
          url: '$base/health',
          timeout: timeout,
        );
        if (res.statusCode >= 200 && res.statusCode < 300) {
          return (
            ok: true,
            phase: BackendConnectionPhase.httpReachable,
            message: 'HTTP connection successful ($base/health).',
          );
        }
        return (
          ok: false,
          phase: BackendConnectionPhase.unreachable,
          message: 'Backend returned HTTP ${res.statusCode}.',
        );
      } catch (_) {
        return (
          ok: false,
          phase: BackendConnectionPhase.unreachable,
          message: 'Backend unreachable at $base.',
        );
      }
    }
    final factory = clientFactory ?? HttpClient.new;
    final client = factory()..connectionTimeout = timeout;
    try {
      final uri = Uri.parse('$base/health');
      final req = await client.getUrl(uri).timeout(timeout);
      final res = await req.close().timeout(timeout);
      final body = await res.transform(utf8.decoder).join().timeout(timeout);
      if (res.statusCode >= 200 && res.statusCode < 300) {
        return (
          ok: true,
          phase: BackendConnectionPhase.httpReachable,
          message: 'HTTP connection successful ($base/health).',
        );
      }
      return (
        ok: false,
        phase: BackendConnectionPhase.unreachable,
        message: 'Backend returned HTTP ${res.statusCode}${body.isNotEmpty ? '' : ''}.',
      );
    } on TimeoutException {
      return (
        ok: false,
        phase: BackendConnectionPhase.unreachable,
        message: 'Backend unreachable: connection timed out for $base.',
      );
    } on SocketException catch (exc) {
      return (
        ok: false,
        phase: BackendConnectionPhase.unreachable,
        message: 'Backend unreachable at $base (${exc.message}).',
      );
    } catch (_) {
      return (
        ok: false,
        phase: BackendConnectionPhase.unreachable,
        message: 'Backend unreachable at $base.',
      );
    } finally {
      client.close(force: true);
    }
  }

  /// Closes any existing WebSocket session, updates the target URL, and
  /// performs bounded reconnection attempts.
  Future<bool> updateBackendUrlAndReconnect(
    String newWebsocketUrl, {
    int maxAttempts = 2,
  }) async {
    if (_disposed) return false;
    await disconnect();
    _client.updateServerUrl(newWebsocketUrl);
    return reconnect(maxAttempts: maxAttempts);
  }

  /// Performs bounded reconnection attempts (closes any stale connection first).
  Future<bool> reconnect({int maxAttempts = 2}) async {
    if (_disposed) return false;
    final attempts = maxAttempts.clamp(1, 3);
    for (var i = 0; i < attempts; i++) {
      if (_disposed) return false;
      if (_state != SessionConnectionState.disconnected) {
        await disconnect();
      }
      _phase = BackendConnectionPhase.wsConnecting;
      notifyListeners();
      try {
        await connect();
        if (isSessionReady) {
          return true;
        }
      } catch (_) {
        // Error recorded by connect().
      }
    }
    return false;
  }

  @override
  void dispose() {
    if (_disposed) {
      return;
    }
    _disposed = true;
    _completeReadyError('SessionService disposed.');
    _completePendingError('SessionService disposed.');
    unawaited(_messageSubscription?.cancel());
    unawaited(_stateSubscription?.cancel());
    unawaited(_messageController.close());
    unawaited(_client.dispose());
    super.dispose();
  }
}


import 'dart:async';
import 'dart:math';

import '../../database/session_dao.dart';
import '../websocket/websocket_client.dart';
import '../websocket/websocket_message.dart';

class SessionService {
  SessionService({
    required this.webSocketClient,
    this.sessionDao,
    List<Duration>? reconnectDelays,
  }) : _reconnectDelays = reconnectDelays ??
            const [
              Duration(seconds: 2),
              Duration(seconds: 4),
              Duration(seconds: 8),
              Duration(seconds: 16),
              Duration(seconds: 30),
            ] {
    _connectionSubscription =
        webSocketClient.connectionStates.listen(
      _handleConnectionState,
    );
  }

  final WebSocketClient webSocketClient;
  final SessionDao? sessionDao;
  final List<Duration> _reconnectDelays;

  final Random _random = Random.secure();

  late final StreamSubscription<WebSocketConnectionState>
      _connectionSubscription;

  String? _sessionId;
  int _requestCounter = 0;
  int _reconnectGeneration = 0;

  bool _disposed = false;
  bool _isEnding = false;
  bool _hadActiveConnection = false;
  bool _reconnectInProgress = false;

  String? get sessionId => _sessionId;

  bool get isConnected => webSocketClient.isConnected;

  Stream<WebSocketMessage> get messages =>
      webSocketClient.messages;

  Stream<WebSocketConnectionState> get connectionStates =>
      webSocketClient.connectionStates;

  void _handleConnectionState(
    WebSocketConnectionState state,
  ) {
    if (state == WebSocketConnectionState.connected) {
      return;
    }

    if (state != WebSocketConnectionState.disconnected &&
        state != WebSocketConnectionState.error) {
      return;
    }

    if (_disposed ||
        _isEnding ||
        !_hadActiveConnection ||
        _sessionId == null ||
        _reconnectInProgress) {
      return;
    }

    unawaited(_recoverConnection());
  }

  String _generateId(String prefix) {
    final timestamp = DateTime.now().microsecondsSinceEpoch;
    final randomPart = _random.nextInt(1 << 32);

    return '${prefix}_${timestamp}_$randomPart';
  }

  String _generateRequestId() {
    _requestCounter++;

    return 'request_${_requestCounter}_${_random.nextInt(1 << 32)}';
  }

  /// Connects to the backend and starts a new session.
  Future<String> startSession() async {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }

    if (isConnected && _sessionId != null) {
      return _sessionId!;
    }

    _sessionId = _generateId('session');
    _requestCounter = 0;

    final currentSessionId = _sessionId!;
    final dao = sessionDao;

    var recordCreated = false;

    try {
      await webSocketClient.connect();

      if (!isConnected) {
        throw StateError(
          'WebSocket connection was not established.',
        );
      }

      if (dao != null) {
        await dao.insertSession(
          currentSessionId,
          status: 'starting',
        );

        recordCreated = true;
      }

      final startMessage = WebSocketMessage(
        event: 'session.start',
        sessionId: currentSessionId,
        requestId: _generateRequestId(),
        data: <String, dynamic>{},
      );

      webSocketClient.sendMessage(startMessage);

      if (dao != null) {
        await dao.updateSessionStatus(
          currentSessionId,
          'active',
        );
      }

      _hadActiveConnection = true;

      return currentSessionId;
    } catch (_) {
      if (recordCreated && dao != null) {
        try {
          await dao.updateSessionStatus(
            currentSessionId,
            'failed',
          );
        } catch (_) {
          // Preserve the original startup error.
        }
      }

      _sessionId = null;
      _requestCounter = 0;
      _hadActiveConnection = false;

      try {
        await webSocketClient.disconnect();
      } catch (_) {
        // Preserve the original startup error.
      }

      rethrow;
    }
  }

  /// Attempts to restore a lost connection using bounded retries.
  ///
  /// A successful retry starts a completely new backend session.
  Future<void> _recoverConnection() async {
    if (_reconnectInProgress || _disposed || _isEnding) {
      return;
    }

    _reconnectInProgress = true;
    _hadActiveConnection = false;

    // Identifies this retry cycle. endSession() invalidates it.
    final generation = _reconnectGeneration;

    try {
      for (final delay in _reconnectDelays) {
        if (_disposed ||
            _isEnding ||
            generation != _reconnectGeneration) {
          return;
        }

        await Future<void>.delayed(delay);

        if (_disposed ||
            _isEnding ||
            generation != _reconnectGeneration) {
          return;
        }

        try {
          await startSession();

          // Do not keep a session created by an outdated retry cycle.
          if (_disposed ||
              _isEnding ||
              generation != _reconnectGeneration) {
            return;
          }

          return;
        } catch (_) {
          // Try the next configured delay.
        }
      }
    } finally {
      _reconnectInProgress = false;
    }
  }

  /// Sends an event using the currently active session.
  String sendEvent({
    required String event,
    required dynamic data,
  }) {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }

    if (!isConnected || _sessionId == null) {
      throw StateError('No active connected session.');
    }

    final requestId = _generateRequestId();

    final message = WebSocketMessage(
      event: event,
      sessionId: _sessionId!,
      requestId: requestId,
      data: data,
    );

    webSocketClient.sendMessage(message);

    return requestId;
  }

  /// Ends the active session and intentionally disconnects.
  Future<void> endSession() async {
    // Invalidate any retry cycle already waiting to reconnect.
    _reconnectGeneration++;

    _isEnding = true;

    final currentSessionId = _sessionId;
    final dao = sessionDao;

    Object? persistenceError;
    StackTrace? persistenceStackTrace;

    try {
      if (currentSessionId != null && dao != null) {
        await dao.updateSessionStatus(
          currentSessionId,
          'completed',
        );
      }
    } catch (error, stackTrace) {
      persistenceError = error;
      persistenceStackTrace = stackTrace;
    }

    _sessionId = null;
    _requestCounter = 0;
    _hadActiveConnection = false;

    try {
      await webSocketClient.disconnect();
    } catch (error, stackTrace) {
      if (persistenceError == null) {
        persistenceError = error;
        persistenceStackTrace = stackTrace;
      }
    } finally {
      _isEnding = false;
    }

    if (persistenceError != null) {
      Error.throwWithStackTrace(
        persistenceError,
        persistenceStackTrace!,
      );
    }
  }

  /// Releases the service and WebSocket resources.
  Future<void> dispose() async {
    if (_disposed) return;

    await endSession();

    await _connectionSubscription.cancel();

    _disposed = true;

    await webSocketClient.dispose();
  }
}

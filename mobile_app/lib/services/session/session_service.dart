
import 'dart:async';
import 'dart:math';

import '../../database/session_dao.dart';
import '../websocket/websocket_client.dart';
import '../websocket/websocket_message.dart';

class SessionService {
  SessionService({
    required this.webSocketClient,
    this.sessionDao,
  });

  final WebSocketClient webSocketClient;
  final SessionDao? sessionDao;

  final Random _random = Random.secure();

  String? _sessionId;
  int _requestCounter = 0;
  bool _disposed = false;

  String? get sessionId => _sessionId;

  bool get isConnected => webSocketClient.isConnected;

  Stream<WebSocketMessage> get messages =>
      webSocketClient.messages;

  Stream<WebSocketConnectionState> get connectionStates =>
      webSocketClient.connectionStates;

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
  /// If a DAO is provided, the session is also persisted locally.
  Future<String> startSession() async {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }

    // Reuse the current session if already connected.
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

      // Save the session locally before sending the start event.
      if (dao != null) {
        await dao.insertSession(
          currentSessionId,
          status: 'starting',
        );

        recordCreated = true;
      }

      // Send the backend-approved session.start envelope.
      final startMessage = WebSocketMessage(
        event: 'session.start',
        sessionId: currentSessionId,
        requestId: _generateRequestId(),
        data: <String, dynamic>{},
      );

      webSocketClient.sendMessage(startMessage);

      // Mark the session active after sending the start event.
      if (dao != null) {
        await dao.updateSessionStatus(
          currentSessionId,
          'active',
        );
      }

      return currentSessionId;
    } catch (_) {
      // Mark the local record as failed if it was created.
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

      try {
        await webSocketClient.disconnect();
      } catch (_) {
        // Preserve the original startup error.
      }

      rethrow;
    }
  }

  /// Sends a generic event using the active session ID.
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

  /// Marks the local session as completed and disconnects.
  Future<void> endSession() async {
    final currentSessionId = _sessionId;
    final dao = sessionDao;

    Object? persistenceError;
    StackTrace? persistenceStackTrace;

    // Update the local database before disconnecting.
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

    // Always attempt to disconnect, even if persistence fails.
    try {
      await webSocketClient.disconnect();
    } catch (error, stackTrace) {
      if (persistenceError == null) {
        Error.throwWithStackTrace(error, stackTrace);
      }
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

    try {
      await endSession();
    } finally {
      await webSocketClient.dispose();
      _disposed = true;
    }
  }
}

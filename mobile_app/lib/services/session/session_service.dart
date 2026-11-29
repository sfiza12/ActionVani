
import 'dart:async';
import 'dart:math';

import '../websocket/websocket_client.dart';
import '../websocket/websocket_message.dart';

class SessionService {
  SessionService({
    required this._webSocketClient,
  }); 

  final WebSocketClient _webSocketClient;
  final Random _random = Random.secure();

  String? _sessionId;
  int _requestCounter = 0;
  bool _disposed = false;

  String? get sessionId => _sessionId;

  bool get isConnected => _webSocketClient.isConnected;

  Stream<WebSocketMessage> get messages =>
      _webSocketClient.messages;

  Stream<WebSocketConnectionState> get connectionStates =>
      _webSocketClient.connectionStates;

  String _generateId(String prefix) {
    final timestamp = DateTime.now().microsecondsSinceEpoch;
    final randomPart = _random.nextInt(1 << 32);

    return '${prefix}_${timestamp}_$randomPart';
  }

  String _generateRequestId() {
    _requestCounter++;

    return 'request_${_requestCounter}_${_random.nextInt(1 << 32)}';
  }

  /// Starts a new backend session using the client-generated session ID.
  Future<String> startSession() async {
    if (_disposed) {
      throw StateError('SessionService has been disposed.');
    }

    // Reuse the current session if it is already connected.
    if (isConnected && _sessionId != null) {
      return _sessionId!;
    }

    // A new connection must start a new session.
    _sessionId = _generateId('session');
    _requestCounter = 0;

    try {
      await _webSocketClient.connect();

      if (!isConnected) {
        throw StateError(
          'WebSocket connection was not established.',
        );
      }

      final startMessage = WebSocketMessage(
        event: 'session.start',
        sessionId: _sessionId!,
        requestId: _generateRequestId(),
        data: <String, dynamic>{},
      );

      _webSocketClient.sendMessage(startMessage);

      return _sessionId!;
    } catch (_) {
      _sessionId = null;
      _requestCounter = 0;

      await _webSocketClient.disconnect();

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

    _webSocketClient.sendMessage(message);

    return requestId;
  }

  /// Ends the current session and disconnects.
  Future<void> endSession() async {
    _sessionId = null;
    _requestCounter = 0;

    await _webSocketClient.disconnect();
  }

  /// Releases the service and WebSocket resources.
  Future<void> dispose() async {
    if (_disposed) return;

    await endSession();
    await _webSocketClient.dispose();

    _disposed = true;
  }
}

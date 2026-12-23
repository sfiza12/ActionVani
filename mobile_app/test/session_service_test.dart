import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:drift/native.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/database/app_database.dart';
import 'package:mobile_app/database/session_dao.dart';
import 'package:mobile_app/services/backend_config.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/websocket/websocket_client.dart';
import 'package:mobile_app/services/websocket/websocket_message.dart';

class _FailingSessionDao extends SessionDao {
  _FailingSessionDao(super.database);

  @override
  Future<int> insertSession(
    String sessionId, {
    String status = 'active',
  }) async {
    throw StateError('Simulated database insert failure.');
  }

  @override
  Future<bool> updateSessionStatus(String sessionId, String newStatus) async {
    throw StateError('Simulated database update failure.');
  }
}

class _ControllableWebSocketClient extends WebSocketClient {
  _ControllableWebSocketClient() : super(serverUrl: 'ws://localhost/test');

  final StreamController<WebSocketMessage> _testMessages =
      StreamController<WebSocketMessage>.broadcast();
  final StreamController<WebSocketConnectionState> _testStates =
      StreamController<WebSocketConnectionState>.broadcast();
  WebSocketConnectionState _testState = WebSocketConnectionState.disconnected;
  int _sessionNumber = 0;

  @override
  WebSocketConnectionState get state => _testState;
  @override
  bool get isConnected => _testState == WebSocketConnectionState.connected;
  @override
  Stream<WebSocketMessage> get messages => _testMessages.stream;
  @override
  Stream<WebSocketConnectionState> get connectionStates => _testStates.stream;

  void _setState(WebSocketConnectionState value) {
    _testState = value;
    _testStates.add(value);
  }

  @override
  Future<void> connect() async => _setState(WebSocketConnectionState.connected);

  @override
  void sendMessage(WebSocketMessage message) {
    if (message.event != 'session.start') return;
    _sessionNumber++;
    _testMessages.add(
      WebSocketMessage(
        event: 'session.ready',
        sessionId: 'fake-session-$_sessionNumber',
        requestId: message.requestId,
        data: const {'status': 'active', 'revision': 0},
      ),
    );
  }

  void emitStaleDisconnected() =>
      _testStates.add(WebSocketConnectionState.disconnected);

  @override
  Future<void> disconnect() async =>
      _setState(WebSocketConnectionState.disconnected);

  @override
  Future<void> dispose() async {
    await _testMessages.close();
    await _testStates.close();
  }
}

Future<({HttpServer server, StreamSubscription<HttpRequest> sub})>
_startMockWsServer(
  void Function(WebSocket socket, Map<String, dynamic> message) onMessage,
) async {
  final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
  final sub = server.listen((request) async {
    final socket = await WebSocketTransformer.upgrade(request);
    socket.listen((raw) {
      final decoded = jsonDecode(raw as String) as Map<String, dynamic>;
      onMessage(socket, decoded);
    });
  });
  return (server: server, sub: sub);
}

void main() {
  test('uses the centralized backend URL default', () {
    expect(BackendConfig.websocketUrl, 'ws://10.0.2.2:8000/ws/session');
  });

  test(
    'connectivity test rejects sensitive text before sending any frame',
    () async {
      final received = <Map<String, dynamic>>[];
      final mock = await _startMockWsServer((socket, message) {
        received.add(message);
        if (message['event'] == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'privacy-session',
              'request_id': message['request_id'],
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        }
      });
      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
      );
      try {
        await service.connect();
        var rejected = 0;
        for (final input in [
          'password: local-test-token',
          'my Aadhaar number is 123456789012',
        ]) {
          try {
            await service.sendTestMessage(input);
          } on StateError catch (error) {
            rejected++;
            expect(error.toString(), isNot(contains('local-test-token')));
            expect(error.toString(), isNot(contains('123456789012')));
          }
        }
        await Future<void>.delayed(const Duration(milliseconds: 30));
        expect(rejected, 2);
        expect(received.map((message) => message['event']), ['session.start']);
      } finally {
        await service.disconnect();
        service.dispose();
        await mock.sub.cancel();
        await mock.server.close(force: true);
      }
    },
  );

  test(
    'ignores a delayed disconnected notification from the previous socket',
    () async {
      final client = _ControllableWebSocketClient();
      final service = SessionService(webSocketClient: client);
      await service.connect();
      expect(service.sessionId, 'fake-session-1');
      await service.disconnect();
      await service.connect();
      expect(service.sessionId, 'fake-session-2');
      client.emitStaleDisconnected();
      await Future<void>.delayed(Duration.zero);
      expect(service.state, SessionConnectionState.connected);
      expect(service.sessionId, 'fake-session-2');
      await service.disconnect();
      service.dispose();
    },
  );

  test('adopts server-issued session_id, sends client.text.test, and emits messages', () async {
    final received = <Map<String, dynamic>>[];
    final mock = await _startMockWsServer((socket, message) {
      received.add(message);
      if (message['event'] == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'server-session-1',
            'request_id': message['request_id'],
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (message['event'] == 'client.text.test') {
        socket.add(
          jsonEncode({
            'event': 'client.text.test_result',
            'session_id': 'server-session-1',
            'request_id': message['request_id'],
            'data': {
              'message': 'Message received successfully by ActionVani backend.',
            },
          }),
        );
      } else if (message['event'] == 'user.text.submit') {
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'server-session-1',
            'request_id': message['request_id'],
            'data': {'revision': 1, 'draft_revision': 1},
          }),
        );
      }
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
    );
    final incomingEvents = <WebSocketMessage>[];
    final sub = service.messages.listen(incomingEvents.add);

    try {
      // Cannot send normal event before handshake.
      expect(
        () => service.sendEvent('user.text.submit', {'patch': {}}),
        throwsStateError,
      );

      await service.connect();
      expect(service.state, SessionConnectionState.connected);
      expect(service.isSessionReady, isTrue);
      expect(service.sessionId, 'server-session-1');

      final result = await service.sendTestMessage('Hello ActionVaani');
      expect(
        result.message,
        'Message received successfully by ActionVani backend.',
      );
      expect(service.state, SessionConnectionState.connected);

      final reqId1 = service.sendEvent('user.text.submit', {
        'patch': {'name': 'Asha'},
        'revision': 0,
      });
      final reqId2 = service.sendEvent('user.text.submit', {
        'patch': {'name': 'Asha'},
        'revision': 1,
      });
      expect(reqId1, isNot(reqId2));

      await Future<void>.delayed(const Duration(milliseconds: 50));

      expect(received.map((m) => m['event']), [
        'session.start',
        'client.text.test',
        'user.text.submit',
        'user.text.submit',
      ]);
      expect(received[0]['session_id'], 'client-placeholder');
      expect(received[1]['session_id'], 'server-session-1');
      expect(received[2]['session_id'], 'server-session-1');
      expect(received[3]['session_id'], 'server-session-1');
      expect(
        incomingEvents.map((m) => m.event),
        containsAll([
          'session.ready',
          'client.text.test_result',
          'user.text.submit_result',
        ]),
      );
    } finally {
      await sub.cancel();
      await service.disconnect();
      expect(service.state, SessionConnectionState.disconnected);
      expect(service.sessionId, isNull);
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('moves to error state for malformed backend responses', () async {
    final mock = await _startMockWsServer((socket, message) {
      if (message['event'] == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'server-session-2',
            'request_id': message['request_id'],
            'data': {'status': 'active', 'revision': 0},
          }),
        );
        socket.add('{"event":"broken_envelope"}');
      }
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
    );
    final enteredError = Completer<void>();
    service.addListener(() {
      if (service.state == SessionConnectionState.error &&
          !enteredError.isCompleted) {
        enteredError.complete();
      }
    });

    try {
      await service.connect();
      await enteredError.future.timeout(const Duration(seconds: 2));
      expect(service.state, SessionConnectionState.error);
      expect(service.isConnected, isFalse);
      expect(service.sessionId, isNull);
    } finally {
      await service.disconnect();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('rejects non-handshake message arriving before session.ready', () async {
    final mock = await _startMockWsServer((socket, message) {
      if (message['event'] == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'server-session-early',
            'request_id': message['request_id'],
            'data': {},
          }),
        );
      }
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
    );

    try {
      await expectLater(service.connect(), throwsStateError);
      expect(service.state, SessionConnectionState.error);
      expect(service.sessionId, isNull);
    } finally {
      await service.disconnect();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('fails on handshake timeout when session.ready is not sent', () async {
    final mock = await _startMockWsServer((socket, message) {
      // Intentionally do not reply to session.start.
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
      handshakeTimeout: const Duration(milliseconds: 150),
    );

    try {
      await expectLater(service.connect(), throwsA(isA<TimeoutException>()));
      expect(service.state, SessionConnectionState.error);
      expect(service.sessionId, isNull);
    } finally {
      await service.disconnect();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('fails cleanly on unreachable connection', () async {
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:1/ws/session',
      handshakeTimeout: const Duration(seconds: 1),
    );

    try {
      await expectLater(service.connect(), throwsA(anything));
      expect(service.state, SessionConnectionState.error);
      expect(service.sessionId, isNull);
    } finally {
      service.dispose();
    }
  });

  test(
    'persists server-issued session ID to SessionDao and updates on disconnect',
    () async {
      final db = AppDatabase(NativeDatabase.memory());
      final dao = SessionDao(db);
      final mock = await _startMockWsServer((socket, message) {
        if (message['event'] == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'server-persisted-1',
              'request_id': message['request_id'],
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
        sessionDao: dao,
      );

      try {
        await service.connect();
        await Future<void>.delayed(const Duration(milliseconds: 50));

        final stored = await dao.getSessionById('server-persisted-1');
        expect(stored, isNotNull);
        expect(stored!.sessionId, 'server-persisted-1');
        expect(stored.status, 'active');

        await service.disconnect();
        final disconnected = await dao.getSessionById('server-persisted-1');
        expect(disconnected, isNotNull);
        expect(disconnected!.status, 'disconnected');
      } finally {
        service.dispose();
        await db.close();
        await mock.sub.cancel();
        await mock.server.close(force: true);
      }
    },
  );

  test('completeSession marks completed status in SessionDao', () async {
    final db = AppDatabase(NativeDatabase.memory());
    final dao = SessionDao(db);
    final mock = await _startMockWsServer((socket, message) {
      if (message['event'] == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'server-completed-1',
            'request_id': message['request_id'],
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      }
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
      sessionDao: dao,
    );

    try {
      await service.connect();
      await Future<void>.delayed(const Duration(milliseconds: 50));

      await service.completeSession();
      final completed = await dao.getSessionById('server-completed-1');
      expect(completed, isNotNull);
      expect(completed!.status, 'completed');
    } finally {
      service.dispose();
      await db.close();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('database failure does not corrupt active WebSocket session', () async {
    final db = AppDatabase(NativeDatabase.memory());
    final failingDao = _FailingSessionDao(db);
    final mock = await _startMockWsServer((socket, message) {
      if (message['event'] == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'server-db-fail-1',
            'request_id': message['request_id'],
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (message['event'] == 'client.text.test') {
        socket.add(
          jsonEncode({
            'event': 'client.text.test_result',
            'session_id': 'server-db-fail-1',
            'request_id': message['request_id'],
            'data': {'message': 'OK'},
          }),
        );
      }
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}/ws/session',
      sessionDao: failingDao,
    );

    try {
      await service.connect();
      expect(service.isConnected, isTrue);
      expect(service.sessionId, 'server-db-fail-1');

      final res = await service.sendTestMessage('Still works');
      expect(res.message, 'OK');
      await service.disconnect();
      expect(service.state, SessionConnectionState.disconnected);
    } finally {
      service.dispose();
      await db.close();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test(
    'dispose closes streams, is idempotent, and blocks subsequent calls',
    () async {
      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:1/ws/session',
      );
      var streamDone = false;
      service.messages.listen((_) {}, onDone: () => streamDone = true);

      service.dispose();
      service.dispose();
      await Future<void>.delayed(const Duration(milliseconds: 20));

      expect(streamDone, isTrue);
      await expectLater(service.connect(), throwsStateError);
      expect(
        () => service.sendEvent('user.text.submit', {'patch': {}}),
        throwsStateError,
      );
    },
  );
}

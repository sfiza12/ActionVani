
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/websocket/websocket_client.dart';
import 'package:mobile_app/services/websocket/websocket_message.dart';

void main() {
  group('WebSocketClient Tests', () {
    HttpServer? server;
    WebSocket? socket;
    WebSocketClient? client;

    StreamSubscription<dynamic>? serverSubscription;
    StreamSubscription<WebSocketConnectionState>? stateSubscription;

    final observedStates = <WebSocketConnectionState>[];

    Future<void> startTestServer() async {
      observedStates.clear();

      server = await HttpServer.bind(
        InternetAddress.loopbackIPv4,
        0,
      );

      final upgraded = Completer<WebSocket>();

      serverSubscription = server!.listen((request) async {
        final upgradedSocket =
            await WebSocketTransformer.upgrade(request);

        if (!upgraded.isCompleted) {
          upgraded.complete(upgradedSocket);
        }
      });

      client = WebSocketClient(
        serverUrl: 'ws://127.0.0.1:${server!.port}',
      );

      // Listen before connecting so we capture every state.
      stateSubscription =
          client!.connectionStates.listen(observedStates.add);

      await client!.connect();

      socket = await upgraded.future;
    }

    tearDown(() async {
      await stateSubscription?.cancel();

      await client?.dispose();

      if (socket?.readyState == WebSocket.open) {
        await socket?.close();
      }

      await serverSubscription?.cancel();
      await server?.close(force: true);
    });

    test('Emits connecting and connected states', () async {
      await startTestServer();

      expect(
        observedStates,
        containsAllInOrder([
          WebSocketConnectionState.connecting,
          WebSocketConnectionState.connected,
        ]),
      );
    });

    test('Sends a JSON envelope to the backend', () async {
      await startTestServer();

      final received = Completer<String>();

      final subscription = socket!.listen((data) {
        if (!received.isCompleted) {
          received.complete(data as String);
        }
      });

      client!.sendMessage(
        const WebSocketMessage(
          event: 'test.client',
          sessionId: 'session-test',
          requestId: 'request-test',
          data: {'value': 7},
        ),
      );

      final decoded = jsonDecode(
        await received.future.timeout(
          const Duration(seconds: 3),
        ),
      ) as Map<String, dynamic>;

      expect(decoded['event'], 'test.client');
      expect(decoded['session_id'], 'session-test');
      expect(decoded['request_id'], 'request-test');
      expect(decoded['data']['value'], 7);

      await subscription.cancel();
    });

    test('Delivers a valid incoming JSON message', () async {
      await startTestServer();

      final responseFuture = client!.messages.first.timeout(
        const Duration(seconds: 3),
      );

      socket!.add(
        jsonEncode({
          'event': 'assistant.prompt',
          'session_id': 'session-test',
          'request_id': 'request-test',
          'data': {'message': 'Enter your district'},
        }),
      );

      final message = await responseFuture;

      expect(message.event, 'assistant.prompt');
      expect(message.sessionId, 'session-test');
      expect(message.requestId, 'request-test');
      expect(message.data['message'], 'Enter your district');
    });

    test(
      'Reports malformed incoming JSON through message stream error',
      () async {
        await startTestServer();

        final errorFuture = client!.messages.first;

        socket!.add('{"event":');

        await expectLater(
          errorFuture.timeout(const Duration(seconds: 3)),
          throwsA(isA<FormatException>()),
        );
      },
    );

    test(
      'Reports missing envelope fields through message stream error',
      () async {
        await startTestServer();

        final errorFuture = client!.messages.first;

        socket!.add(
          jsonEncode({
            'event': 'assistant.prompt',
            'session_id': 'session-test',
          }),
        );

        await expectLater(
          errorFuture.timeout(const Duration(seconds: 3)),
          throwsA(isA<FormatException>()),
        );
      },
    );

    test(
      'Reports non-text incoming frames through message stream error',
      () async {
        await startTestServer();

        final errorFuture = client!.messages.first;

        socket!.add([0, 1, 2, 3]);

        await expectLater(
          errorFuture.timeout(const Duration(seconds: 3)),
          throwsA(isA<FormatException>()),
        );
      },
    );

    test('Rejects sending when not connected', () async {
      client = WebSocketClient(
        serverUrl: 'ws://127.0.0.1:1',
      );

      expect(
        () => client!.sendMessage(
          const WebSocketMessage(
            event: 'test.event',
            sessionId: 'session-test',
            requestId: 'request-test',
            data: {},
          ),
        ),
        throwsA(isA<StateError>()),
      );

      await client!.dispose();
    });

    test('Rejects a URL that does not use ws or wss', () async {
      client = WebSocketClient(
        serverUrl: 'http://127.0.0.1:8000',
      );

      await expectLater(
        client!.connect(),
        throwsA(isA<ArgumentError>()),
      );

      expect(
        client!.state,
        WebSocketConnectionState.error,
      );

      await client!.dispose();
    });

    test('Disconnects cleanly and can reconnect', () async {
      await startTestServer();

      await client!.disconnect();

      expect(client!.isConnected, isFalse);
      expect(
        client!.state,
        WebSocketConnectionState.disconnected,
      );

      // The local test server accepts the new connection.
      await client!.connect();

      expect(client!.isConnected, isTrue);
    });

    test('Cannot connect after disposal', () async {
      client = WebSocketClient(
        serverUrl: 'ws://127.0.0.1:1',
      );

      await client!.dispose();

      await expectLater(
        client!.connect(),
        throwsA(isA<StateError>()),
      );
    });
  });
}

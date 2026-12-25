import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/backend_config.dart';
import 'package:mobile_app/services/security/credential_vault.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/ui/widgets/backend_connection_card.dart';

class _BypassHttpOverrides extends HttpOverrides {}

class _MemorySecureStorage implements CredentialStorage {
  final Map<String, String> _store = <String, String>{};

  @override
  Future<bool> containsKey({required String key}) async =>
      _store.containsKey(key);

  @override
  Future<void> delete({required String key}) async {
    _store.remove(key);
  }

  @override
  Future<String?> read({required String key}) async => _store[key];

  @override
  Future<void> write({required String key, required String value}) async {
    _store[key] = value;
  }
}

Future<({HttpServer server, StreamSubscription<HttpRequest> sub})>
_startMockBackendServer() async {
  final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
  final sub = server.listen((request) async {
    if (request.uri.path == '/health') {
      request.response.statusCode = HttpStatus.ok;
      request.response.write(jsonEncode({'status': 'ok'}));
      await request.response.close();
      return;
    }
    if (WebSocketTransformer.isUpgradeRequest(request)) {
      final socket = await WebSocketTransformer.upgrade(request);
      socket.listen((raw) {
        final msg = jsonDecode(raw as String) as Map<String, dynamic>;
        if (msg['event'] == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-${server.port}',
              'request_id': msg['request_id'],
              'data': {'revision': 0},
            }),
          );
        }
      });
      return;
    }
    request.response.statusCode = HttpStatus.notFound;
    await request.response.close();
  });
  return (server: server, sub: sub);
}

void main() {
  tearDown(() async {
    await BackendConfig.resetToDefault();
  });

  test('BackendConfig validates addresses, derives HTTP/WS URLs, and persists via vault', () async {
    final vault = CredentialVault(storage: _MemorySecureStorage());

    final saved = await BackendConfig.saveEndpoint(
      vault,
      hostOrUrl: '10.36.227.245',
      port: 8000,
    );
    expect(saved, 'ws://10.36.227.245:8000/ws/session');
    expect(BackendConfig.websocketUrl, 'ws://10.36.227.245:8000/ws/session');
    expect(BackendConfig.httpBaseUrl, 'http://10.36.227.245:8000');

    // Reset in memory, then reload from vault.
    await BackendConfig.resetToDefault();
    expect(BackendConfig.websocketUrl, BackendConfig.defaultWebsocketUrl);

    await BackendConfig.loadSavedUrl(vault);
    expect(BackendConfig.websocketUrl, 'ws://10.36.227.245:8000/ws/session');

    // Invalid inputs throw FormatException.
    expect(
      () => BackendConfig.buildEndpointUri(hostOrUrl: '', port: 8000),
      throwsFormatException,
    );
    expect(
      () => BackendConfig.buildEndpointUri(
        hostOrUrl: 'http://user:pass@10.36.227.245:8000',
      ),
      throwsFormatException,
    );
    expect(
      () => BackendConfig.buildEndpointUri(hostOrUrl: '10.36.227.245', port: 99999),
      throwsFormatException,
    );
  });

  test('SessionService.testHttpConnection and updateBackendUrlAndReconnect work against live mock servers', () async {
    final serverA = await _startMockBackendServer();
    final serverB = await _startMockBackendServer();

    final probeOk = await HttpOverrides.runWithHttpOverrides(
      () => SessionService.testHttpConnection(
        httpBaseUrl: 'http://127.0.0.1:${serverA.server.port}',
      ),
      _BypassHttpOverrides(),
    );
    expect(probeOk.ok, isTrue);
    expect(probeOk.phase, BackendConnectionPhase.httpReachable);

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${serverA.server.port}/ws/session',
    );
    await service.connect();
    expect(service.sessionId, 'sess-${serverA.server.port}');
    expect(service.connectionPhase, BackendConnectionPhase.sessionEstablished);

    // Switch URL without rebuilding service.
    final switched = await service.updateBackendUrlAndReconnect(
      'ws://127.0.0.1:${serverB.server.port}/ws/session',
    );
    expect(switched, isTrue);
    expect(service.sessionId, 'sess-${serverB.server.port}');
    expect(service.connectionPhase, BackendConnectionPhase.sessionEstablished);

    service.dispose();
    await serverA.sub.cancel();
    await serverA.server.close(force: true);
    await serverB.sub.cancel();
    await serverB.server.close(force: true);
  });

  testWidgets('BackendConnectionCard validates invalid host and requires confirmation when authenticated', (tester) async {
    final vault = CredentialVault(storage: _MemorySecureStorage());
    var reauthCalled = false;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: BackendConnectionCard(
              credentialVault: vault,
              isAuthenticated: true,
              onOriginChangedRequireReauth: () async {
                reauthCalled = true;
              },
            ),
          ),
        ),
      ),
    );

    // Invalid empty host produces recoverable error.
    await tester.enterText(find.byKey(const Key('backend-host-input')), '');
    await tester.tap(find.byKey(const Key('backend-save-connect-btn')));
    await tester.pump();
    expect(find.byKey(const Key('backend-connection-message')), findsOneWidget);
    expect(reauthCalled, isFalse);

    // Changing origin while authenticated prompts explicit confirmation.
    await tester.enterText(
      find.byKey(const Key('backend-host-input')),
      '10.36.227.245',
    );
    await tester.enterText(find.byKey(const Key('backend-port-input')), '8000');
    await tester.tap(find.byKey(const Key('backend-save-connect-btn')));
    await tester.pumpAndSettle();

    expect(find.text('Switch backend server?'), findsOneWidget);
    await tester.tap(find.text('Switch & Sign In'));
    await tester.pumpAndSettle();

    expect(reauthCalled, isTrue);
    expect(BackendConfig.websocketUrl, 'ws://10.36.227.245:8000/ws/session');
  });
}

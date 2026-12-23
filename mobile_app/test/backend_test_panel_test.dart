import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/sensitive_input.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/ui/widgets/backend_test_panel.dart';

class _FakeSessionService extends SessionService {
  _FakeSessionService({this.failSend = false});

  final bool failSend;
  SessionConnectionState _fakeState = SessionConnectionState.disconnected;
  final List<String> transmittedMessages = <String>[];

  @override
  SessionConnectionState get state => _fakeState;

  @override
  String? get error => null;

  @override
  bool get isConnected =>
      _fakeState == SessionConnectionState.connected ||
      _fakeState == SessionConnectionState.sending;

  @override
  Future<void> connect() async {
    _fakeState = SessionConnectionState.connected;
    notifyListeners();
  }

  @override
  Future<BackendTextResult> sendTestMessage(String text) async {
    if (SensitiveInput.containsSensitiveInput(text)) {
      throw StateError(
        'Sensitive information cannot be sent using the connectivity test.',
      );
    }
    transmittedMessages.add(text);
    _fakeState = SessionConnectionState.sending;
    notifyListeners();
    _fakeState = SessionConnectionState.connected;
    notifyListeners();
    if (failSend) {
      throw StateError('Test send failed.');
    }
    return const BackendTextResult(
      message: 'Message received successfully by ActionVani backend.',
    );
  }

  @override
  Future<void> disconnect() async {
    _fakeState = SessionConnectionState.disconnected;
    notifyListeners();
  }
}

void main() {
  testWidgets('panel shows connected state and backend acknowledgment', (
    tester,
  ) async {
    final service = _FakeSessionService();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: BackendTestPanel(service: service)),
      ),
    );

    await tester.tap(find.text('Connect / reconnect'));
    await tester.pumpAndSettle();
    expect(find.text('Status: Connected'), findsOneWidget);

    await tester.enterText(
      find.byKey(const Key('backend-test-input')),
      'Harmless test message',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('backend-send')));
    await tester.pumpAndSettle();
    expect(
      find.textContaining(
        'Backend acknowledgment: Message received successfully',
      ),
      findsOneWidget,
    );

    await tester.tap(find.byTooltip('Disconnect'));
    await tester.pumpAndSettle();
    expect(find.text('Status: Disconnected'), findsOneWidget);
    service.dispose();
  });

  testWidgets('panel displays a send error and remains retryable', (
    tester,
  ) async {
    final service = _FakeSessionService(failSend: true);
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: BackendTestPanel(service: service)),
      ),
    );

    await tester.tap(find.text('Connect / reconnect'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('backend-test-input')),
      'Harmless test message',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('backend-send')));
    await tester.pumpAndSettle();

    expect(find.byKey(const Key('backend-send-error')), findsOneWidget);
    expect(
      tester
          .widget<FilledButton>(find.byKey(const Key('backend-send')))
          .onPressed,
      isNotNull,
    );
    service.dispose();
  });

  testWidgets('panel clears rejected sensitive text and does not echo it', (
    tester,
  ) async {
    final service = _FakeSessionService();
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(body: BackendTestPanel(service: service)),
      ),
    );

    await tester.tap(find.text('Connect / reconnect'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.byKey(const Key('backend-test-input')),
      'password: local-test-value',
    );
    await tester.pump();
    await tester.tap(find.byKey(const Key('backend-send')));
    await tester.pumpAndSettle();

    final input = tester.widget<TextField>(
      find.byKey(const Key('backend-test-input')),
    );
    expect(input.controller!.text.isEmpty, isTrue);
    expect(service.transmittedMessages.isEmpty, isTrue);
    expect(
      find.text(
        'Sensitive information cannot be sent using the connectivity test.',
      ),
      findsOneWidget,
    );
    expect(find.textContaining('local-test-value'), findsNothing);

    service.dispose();
  });
}

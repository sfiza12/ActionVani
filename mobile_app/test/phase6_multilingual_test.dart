import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/l10n/app_strings.dart';
import 'package:mobile_app/services/language_service.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/theme/app_theme.dart';

class _FakeSessionService extends SessionService {
  final List<({String event, Map<String, dynamic> data})> sent = [];

  @override
  SessionConnectionState get state => SessionConnectionState.connected;

  @override
  String sendEvent(String event, Map<String, dynamic> data) {
    sent.add((event: event, data: data));
    return 'req-${sent.length}';
  }
}

void main() {
  test('AppStrings provides localized labels for English, Hindi, and Kannada', () {
    const en = AppStrings(AppLanguage.english);
    const hi = AppStrings(AppLanguage.hindi);
    const kn = AppStrings(AppLanguage.kannada);

    expect(en.navChat, 'Chat');
    expect(hi.navChat, 'चैट');
    expect(kn.navChat, 'ಚಾಟ್');

    expect(en.navDocuments, 'Documents');
    expect(hi.navDocuments, 'दस्तावेज़');
    expect(kn.navDocuments, 'ದಾಖಲೆಗಳು');
  });

  test('WorkflowController sends language metadata and session.language on active switch', () {
    final session = _FakeSessionService();
    final ctrl = WorkflowController(sessionService: session);

    ctrl.setLanguageCode('hi');
    expect(session.sent.last.event, 'session.language');
    expect(session.sent.last.data['language'], 'hi');

    ctrl.setLanguageCode('kn');
    expect(session.sent.last.event, 'session.language');
    expect(session.sent.last.data['language'], 'kn');
    ctrl.dispose();
  });

  testWidgets('Devanagari and Kannada Unicode strings render cleanly in MaterialApp', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: const Scaffold(
          body: Column(
            children: [
              Text('नमस्ते! छात्रवृत्ति आवेदन'),
              Text('ನಮಸ್ಕಾರ! ವಿದ್ಯಾರ್ಥಿವೇತನ ಅರ್ಜಿ'),
            ],
          ),
        ),
      ),
    );
    expect(find.text('नमस्ते! छात्रवृत्ति आवेदन'), findsOneWidget);
    expect(find.text('ನಮಸ್ಕಾರ! ವಿದ್ಯಾರ್ಥಿವೇತನ ಅರ್ಜಿ'), findsOneWidget);
  });
}

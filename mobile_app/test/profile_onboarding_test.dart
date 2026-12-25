import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/media_services.dart';
import 'package:mobile_app/services/security/credential_vault.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/screens/auth_screen.dart';
import 'package:mobile_app/ui/screens/document_profile_screen.dart';
import 'package:mobile_app/ui/widgets/activity_feed.dart';

class _InMemoryVaultStorage implements CredentialStorage {
  final Map<String, String> values = <String, String>{};

  @override
  Future<bool> containsKey({required String key}) async =>
      values.containsKey(key);

  @override
  Future<void> delete({required String key}) async => values.remove(key);

  @override
  Future<String?> read({required String key}) async => values[key];

  @override
  Future<void> write({required String key, required String value}) async {
    values[key] = value;
  }
}

class _FakeAuthProfileService extends AuthProfileService {
  _FakeAuthProfileService() : super(httpBaseUrl: 'http://localhost:8000');

  bool loginCalled = false;
  bool verifyCalled = false;

  @override
  Future<AuthUserSession> login({
    required String email,
    required String password,
  }) async {
    loginCalled = true;
    return AuthUserSession(
      userId: 'user-1',
      email: email,
      fullName: 'Priyanka Mandloi',
      token: 'tok-abc-123',
    );
  }

  @override
  Future<VerifiedProfileSummary> getProfile({
    required String authToken,
    String scheme = 'ssp',
  }) async {
    return VerifiedProfileSummary(
      scheme: scheme,
      fields: const {'name': 'Priyanka Mandloi', 'dob': '2002-04-23'},
      documents: const [
        UploadedDocumentRecord(
          documentId: 'doc-1',
          filename: 'id_card.png',
          category: 'identity',
          verified: false,
          isMock: false,
          extractedFields: {'name': 'Priyanka Mandloi'},
          verifiedFields: {},
          confidence: 0.94,
        ),
      ],
      conflicts: const [
        ProfileConflictItem(
          field: 'name',
          values: ['Priyanka Mandloi', 'Priyanka M.'],
          documentIds: ['doc-1', 'doc-2'],
        ),
      ],
    );
  }

  @override
  Future<UploadedDocumentRecord> verifyDocument({
    required String authToken,
    required String documentId,
    required Map<String, String> correctedFields,
  }) async {
    verifyCalled = true;
    return UploadedDocumentRecord(
      documentId: documentId,
      filename: 'id_card.png',
      category: 'identity',
      verified: true,
      isMock: false,
      extractedFields: correctedFields,
      verifiedFields: correctedFields,
      confidence: 0.94,
    );
  }
}

void main() {
  testWidgets(
    'LoginScreen uses AuthProfileService and stores auth token in CredentialVault',
    (WidgetTester tester) async {
      final storage = _InMemoryVaultStorage();
      final vault = CredentialVault(storage: storage);
      final fakeAuth = _FakeAuthProfileService();

      await tester.pumpWidget(
        MaterialApp(
          home: LoginScreen(
            credentialVault: vault,
            authProfileService: fakeAuth,
          ),
        ),
      );

      await tester.enterText(
        find.byType(TextFormField).at(0),
        'priyanka@example.com',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'StrongPassword123',
      );
      final loginButton = find.widgetWithText(ElevatedButton, 'Login');
      await tester.ensureVisible(loginButton);
      await tester.pumpAndSettle();
      await tester.tap(loginButton);
      await tester.pumpAndSettle();

      expect(fakeAuth.loginCalled, isTrue);
      expect(storage.values['actionvani.auth_token'], 'tok-abc-123');
      expect(
        storage.values['actionvani.local_user_email'],
        'priyanka@example.com',
      );
    },
  );

  testWidgets(
    'DocumentProfileScreen displays conflicts, extracted fields, and verifies document',
    (WidgetTester tester) async {
      final fakeAuth = _FakeAuthProfileService();

      await tester.pumpWidget(
        MaterialApp(
          home: DocumentProfileScreen(
            authToken: 'tok-abc-123',
            authProfileService: fakeAuth,
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.text('Conflicting Document Values Detected'),
        findsOneWidget,
      );
      await tester.scrollUntilVisible(find.text('id_card.png'), 200);
      expect(find.text('id_card.png'), findsOneWidget);

      final verifyButton = find.text('Approve & Verify');
      await tester.ensureVisible(verifyButton);
      await tester.pumpAndSettle();
      await tester.tap(verifyButton);
      await tester.pumpAndSettle();

      expect(fakeAuth.verifyCalled, isTrue);
    },
  );

  testWidgets(
    'ActivityFeed displays structured automation counts without browser screenshots',
    (WidgetTester tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: ActivityFeed(
              steps: [
                ActivityStep(
                  id: 'fill',
                  description: 'Filling portal form',
                  status: ActivityStepStatus.completed,
                ),
              ],
              progress: AutomationProgress(
                fieldsDiscovered: 6,
                mappingsAccepted: 4,
                fieldsFilled: 4,
                documentsUploaded: 1,
              ),
            ),
          ),
        ),
      );

      expect(find.text('Discovered: 6'), findsOneWidget);
      expect(find.text('Mapped: 4'), findsOneWidget);
      expect(find.text('Filled: 4'), findsOneWidget);
      expect(find.text('Docs: 1'), findsOneWidget);
    },
  );

  test(
    'WorkflowController guards low-confidence speech, auto-starts SSP workflow, and checks status',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final events = <String>[];
      final wsSub = server.transform(WebSocketTransformer()).listen((socket) {
        socket.listen((raw) {
          final msg = jsonDecode(raw as String) as Map<String, dynamic>;
          final event = msg['event'] as String;
          events.add(event);
          final sid = (msg['session_id'] as String?)?.isNotEmpty == true
              ? msg['session_id']
              : 'sid-auto-1';
          final rid = msg['request_id'];

          if (event == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': sid,
                'request_id': rid,
                'data': {'revision': 0, 'draft_revision': 0},
              }),
            );
          } else if (event == 'intent.classify') {
            socket.add(
              jsonEncode({
                'event': 'intent.classify_result',
                'session_id': sid,
                'request_id': rid,
                'data': {
                  'intent': 'apply_scholarship',
                  'target_scheme': 'ssp',
                  'clarification_required': false,
                },
              }),
            );
          } else if (event == 'profile.preload') {
            socket.add(
              jsonEncode({
                'event': 'profile.preload_result',
                'session_id': sid,
                'request_id': rid,
                'data': {
                  'preloaded_fields': ['name', 'dob'],
                  'revision': 1,
                  'draft_revision': 1,
                },
              }),
            );
          } else if (event == 'form.navigate') {
            socket.add(
              jsonEncode({
                'event': 'form.navigate_result',
                'session_id': sid,
                'request_id': rid,
                'data': {'success': true, 'title': 'Demo Scholarship'},
              }),
            );
          } else if (event == 'form.extract') {
            socket.add(
              jsonEncode({
                'event': 'form.extract_result',
                'session_id': sid,
                'request_id': rid,
                'data': {
                  'fields': [
                    {'label': 'Full Name', 'type': 'text', 'required': true},
                  ],
                  'progress': {'fields_discovered': 5},
                },
              }),
            );
          } else if (event == 'form.fill') {
            socket.add(
              jsonEncode({
                'event': 'form.fill_result',
                'session_id': sid,
                'request_id': rid,
                'data': {
                  'fill_success': true,
                  'ready_for_review': false,
                  'missing_fields': ['study_mode'],
                  'pending_field': 'study_mode',
                  'next_question': 'What is your study mode (Regular or Distance)?',
                  'progress': {
                    'fields_discovered': 5,
                    'mappings_accepted': 4,
                    'fields_filled': 4,
                    'documents_uploaded': 1,
                  },
                },
              }),
            );
          } else if (event == 'application.status_check') {
            socket.add(
              jsonEncode({
                'event': 'application.status_result',
                'session_id': sid,
                'request_id': rid,
                'data': {'message': 'Application is ready for your review.'},
              }),
            );
          }
        });
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${server.port}',
      );
      final controller = WorkflowController(sessionService: service)
        ..setAuthToken('tok-abc-123');

      // 1. Low-confidence voice must ask to repeat and NOT send WS events.
      await controller.handleVoiceTranscript(
        const SpeechTranscriptionResult(
          transcript: 'unclear noise',
          detectedLanguage: 'en',
          isMock: false,
          confidence: 0.30,
        ),
      );
      expect(events, isEmpty);
      expect(
        controller.messages.last.text,
        contains('Could you please repeat?'),
      );

      // 2. Clear SSP request automatically preloads profile, navigates, extracts, fills.
      await controller.submitNaturalOrStructuredInput(
        'I want to apply for the SSP scholarship.',
      );
      expect(events, [
        'session.start',
        'intent.classify',
        'profile.preload',
        'form.navigate',
        'form.extract',
        'form.fill',
      ]);
      expect(controller.pendingField, 'study_mode');
      expect(controller.automationProgress?.fieldsFilled, 4);
      expect(controller.automationProgress?.documentsUploaded, 1);

      // 3. Status check query.
      await controller.submitNaturalOrStructuredInput(
        'Check my application status',
      );
      expect(events.last, 'application.status_check');
      expect(
        controller.messages.last.text,
        'Application is ready for your review.',
      );

      controller.dispose();
      service.dispose();
      await wsSub.cancel();
      await server.close(force: true);
    },
  );

  testWidgets(
    'DocumentProfileScreen supports multi-document selection, batch upload, and partial-failure retry',
    (WidgetTester tester) async {
      final tempDir = Directory.systemTemp.createTempSync('av_multi_doc_test_');
      final f1 = File('${tempDir.path}/marksheet.png')..writeAsBytesSync([1, 2, 3]);
      final f2 = File('${tempDir.path}/income.pdf')..writeAsBytesSync([1, 2, 3]);
      final f3 = File('${tempDir.path}/caste.jpg')..writeAsBytesSync([1, 2, 3]);
      final f4 = File('${tempDir.path}/bank.png')..writeAsBytesSync([1, 2, 3]);

      final fakeOcr = _FakeMultiDocOcrService([
        PickedDocument(path: f1.path, name: 'marksheet.png', size: 3, mimeType: 'image/png'),
        PickedDocument(path: f2.path, name: 'income.pdf', size: 3, mimeType: 'application/pdf'),
        PickedDocument(path: f3.path, name: 'caste.jpg', size: 3, mimeType: 'image/jpeg'),
        PickedDocument(path: f4.path, name: 'bank.png', size: 3, mimeType: 'image/png'),
      ]);
      final fakeAuth = _FakeBatchAuthProfileService();

      await tester.pumpWidget(
        MaterialApp(
          home: DocumentProfileScreen(
            authToken: 'tok-abc-123',
            authProfileService: fakeAuth,
            documentOcrService: fakeOcr,
          ),
        ),
      );
      await tester.pumpAndSettle();

      await tester.tap(find.text('Select Documents'));
      await tester.pumpAndSettle();

      expect(find.text('Selected Documents (4)'), findsOneWidget);
      expect(find.text('Upload All (4)'), findsOneWidget);

      final uploadAllBtn = find.text('Upload All (4)');
      await tester.ensureVisible(uploadAllBtn);
      await tester.pumpAndSettle();
      await tester.tap(uploadAllBtn);
      await tester.pumpAndSettle();

      // income.pdf fails on first attempt while the other 3 succeed.
      expect(fakeAuth.uploadedFilenames.length, 3);
      await tester.scrollUntilVisible(
        find.text('Selected Documents (1)'),
        -200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Selected Documents (1)'), findsOneWidget);
      expect(find.byIcon(Icons.refresh), findsAtLeastNWidgets(2));

      // Retry the failed item.
      final retryBtn = find.byTooltip('Retry Upload');
      await tester.ensureVisible(retryBtn);
      await tester.pumpAndSettle();
      await tester.tap(retryBtn);
      await tester.pumpAndSettle();
      expect(fakeAuth.uploadedFilenames.length, 4);
      expect(find.text('Selected Documents (1)'), findsNothing);

      tempDir.deleteSync(recursive: true);
    },
  );
}

class _FakeMultiDocOcrService extends DocumentOcrService {
  _FakeMultiDocOcrService(this._docs);
  final List<PickedDocument> _docs;

  @override
  Future<List<PickedDocument>> pickDocuments() async => _docs;
}

class _FakeBatchAuthProfileService extends AuthProfileService {
  _FakeBatchAuthProfileService() : super(httpBaseUrl: 'http://localhost:8000');

  final List<String> uploadedFilenames = <String>[];
  bool _failedOnce = false;

  @override
  Future<VerifiedProfileSummary> getProfile({
    required String authToken,
    String scheme = 'ssp',
  }) async {
    return VerifiedProfileSummary(
      scheme: scheme,
      fields: const {'full_name': 'Priyanka Mandloi'},
      documents: [
        for (var i = 0; i < uploadedFilenames.length; i++)
          UploadedDocumentRecord(
            documentId: 'doc-$i',
            filename: uploadedFilenames[i],
            category: 'academic',
            verified: false,
            isMock: false,
            extractedFields: const {'full_name': 'Priyanka Mandloi'},
            verifiedFields: const {},
          ),
      ],
      conflicts: const [],
    );
  }

  @override
  Future<UploadedDocumentRecord> uploadDocument({
    required String authToken,
    required File file,
    String category = 'general',
    String? filename,
  }) async {
    final name = filename ?? file.uri.pathSegments.last;
    if (name == 'income.pdf' && !_failedOnce) {
      _failedOnce = true;
      throw StateError('Temporary network error');
    }
    uploadedFilenames.add(name);
    return UploadedDocumentRecord(
      documentId: 'doc-${uploadedFilenames.length}',
      filename: name,
      category: category,
      verified: false,
      isMock: false,
      extractedFields: const {'full_name': 'Priyanka Mandloi'},
      verifiedFields: const {},
    );
  }
}

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/database/app_database.dart';
import 'package:mobile_app/database/session_dao.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/sensitive_input.dart';
import 'package:mobile_app/services/websocket/websocket_message.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/screens/application_review_screen.dart';
import 'package:mobile_app/ui/screens/home_screen.dart';
import 'package:mobile_app/ui/widgets/activity_feed.dart';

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

void _sendStandardBackendFlow(
  WebSocket socket,
  Map<String, dynamic> message, {
  required bool readyForReview,
  String confirmationOutcome = 'submitted',
}) {
  final event = message['event'] as String?;
  final reqId = message['request_id'];
  switch (event) {
    case 'session.start':
      socket.add(
        jsonEncode({
          'event': 'session.ready',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {'status': 'active', 'revision': 0},
        }),
      );
      break;
    case 'user.text.submit':
      final data = (message['data'] as Map<String, dynamic>?) ?? const {};
      final fields = Map<String, dynamic>.from(
        (data['patch'] as Map<String, dynamic>?) ?? const {},
      );
      socket.add(
        jsonEncode({
          'event': 'user.text.submit_result',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {
            'session_revision': 1,
            'draft_revision': 1,
            'draft_fields': fields,
            'message': 'Draft updated.',
          },
        }),
      );
      break;
    case 'form.navigate':
      socket.add(
        jsonEncode({
          'event': 'form.navigate_result',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {
            'success': true,
            'url': 'http://127.0.0.1:8000/test_form',
            'title': 'Demo Application Form',
          },
        }),
      );
      break;
    case 'form.extract':
      socket.add(
        jsonEncode({
          'event': 'form.extract_result',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {
            'fields': [
              {
                'label': 'name',
                'type': 'text',
                'required': true,
                'tag': 'input',
              },
              {
                'label': 'dob',
                'type': 'date',
                'required': true,
                'tag': 'input',
              },
            ],
            'count': 2,
          },
        }),
      );
      break;
    case 'form.fill':
      socket.add(
        jsonEncode({
          'event': 'form.fill_result',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {
            'fill_success': true,
            'fill_results': [
              {
                'field': 'name',
                'status': 'filled',
                'verified': true,
                'message': 'Filled and verified',
              },
            ],
            'ai_status': readyForReview ? 'complete' : 'partial',
            'ai_issues': readyForReview
                ? <Map<String, dynamic>>[]
                : <Map<String, dynamic>>[
                    {'message': 'Manual consent checkbox required.'},
                  ],
            'validation_summary': {
              'native_valid': true,
              'required_valid': readyForReview,
            },
            'ready_for_review': readyForReview,
            'confirmation_id': readyForReview ? 'conf-123' : null,
          },
        }),
      );
      break;
    case 'user.confirm':
      socket.add(
        jsonEncode({
          'event': 'form.confirm_result',
          'session_id': 'server-session-1',
          'request_id': reqId,
          'data': {
            'outcome': confirmationOutcome,
            'portal_message': 'Application submitted in demo mode.',
            'reference': null,
            'submission_id': 'sub-001',
            'note': 'Demo submission recorded.',
          },
        }),
      );
      break;
  }
}

void main() {
  test('WorkflowController runs text -> navigate -> extract -> fill -> confirm -> completed', () async {
    final db = AppDatabase(NativeDatabase.memory());
    final dao = SessionDao(db);
    final receivedEvents = <String>[];
    final receivedRequests = <Map<String, dynamic>>[];

    final mock = await _startMockWsServer((socket, message) {
      receivedEvents.add(message['event'] as String);
      receivedRequests.add(message);
      _sendStandardBackendFlow(socket, message, readyForReview: true);
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      sessionDao: dao,
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    const inputText = 'name: Asha Rao, dob: 2002-04-23, gender: female';
    await controller.submitTextRequest(
      WorkflowController.parseKeyValueText(inputText),
      userDisplayText: inputText,
    );

    expect(receivedEvents, [
      'session.start',
      'user.text.submit',
      'form.navigate',
      'form.extract',
      'form.fill',
    ]);
    expect(controller.draftFields['name'], 'Asha Rao');
    expect(controller.draftFields['dob'], '2002-04-23');
    expect(controller.extractedFields.length, 2);
    expect(controller.fillResults.length, 1);
    expect(controller.readyForReview, isTrue);
    expect(controller.confirmationId, 'conf-123');
    expect(controller.lastError, isNull);

    await controller.confirmSubmission();

    expect(receivedEvents.last, 'user.confirm');
    final confirmData = receivedRequests.last['data'] as Map<String, dynamic>;
    expect(confirmData['expected_draft_revision'], controller.draftRevision);
    expect(controller.submissionOutcome, isNotNull);
    expect(controller.submissionOutcome!.outcome, 'submitted');
    expect(controller.submissionOutcome!.reference, isNull);
    expect(
      controller.activities.firstWhere((s) => s.id == 'confirm').status,
      ActivityStepStatus.completed,
    );

    final persisted = await dao.getSessionById('server-session-1');
    expect(persisted?.status, 'completed');

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
    await db.close();
  });

  test(
    'WorkflowController blocks confirmSubmission when readyForReview is false',
    () async {
      final receivedEvents = <String>[];
      final mock = await _startMockWsServer((socket, message) {
        receivedEvents.add(message['event'] as String);
        _sendStandardBackendFlow(socket, message, readyForReview: false);
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

      await controller.submitTextRequest(
        WorkflowController.parseKeyValueText('name: Asha Rao'),
        userDisplayText: 'name: Asha Rao',
      );

      expect(controller.readyForReview, isFalse);
      expect(controller.confirmationId, isNull);
      expect(controller.aiIssues, ['Manual consent checkbox required.']);
      expect(
        controller.activities.firstWhere((s) => s.id == 'confirm').status,
        ActivityStepStatus.pending,
      );

      await controller.confirmSubmission();
      expect(receivedEvents.contains('user.confirm'), isFalse);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'non-submitted confirmation outcome does not complete local session',
    () async {
      final db = AppDatabase(NativeDatabase.memory());
      final dao = SessionDao(db);
      final mock = await _startMockWsServer((socket, message) {
        _sendStandardBackendFlow(
          socket,
          message,
          readyForReview: true,
          confirmationOutcome: 'cancelled',
        );
      });
      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        sessionDao: dao,
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      try {
        await controller.submitTextRequest({'name': 'Asha Rao'});
        final confirmed = await controller.confirmSubmission();
        expect(confirmed, isFalse);
        expect(controller.submissionOutcome?.outcome, 'cancelled');
        final saved = await dao.getSessionById('server-session-1');
        expect(saved?.status, 'active');
      } finally {
        controller.dispose();
        service.dispose();
        await mock.sub.cancel();
        await mock.server.close(force: true);
        await db.close();
      }
    },
  );

  testWidgets(
    'ActivityFeed displays pending, active, completed, and failed steps',
    (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Scaffold(
            body: ActivityFeed(
              steps: [
                ActivityStep(
                  id: 'connect',
                  description: 'Connecting to ActionVani',
                  status: ActivityStepStatus.completed,
                ),
                ActivityStep(
                  id: 'navigate',
                  description: 'Opening the application page',
                  status: ActivityStepStatus.inProgress,
                ),
                ActivityStep(
                  id: 'extract',
                  description: 'Reading application fields',
                  status: ActivityStepStatus.pending,
                ),
                ActivityStep(
                  id: 'fill',
                  description: 'Filling supported information',
                  status: ActivityStepStatus.failed,
                  errorMessage: 'Portal timed out.',
                ),
              ],
            ),
          ),
        ),
      );

      expect(find.text('LIVE WORKFLOW ACTIVITY'), findsOneWidget);
      expect(find.text('Connecting to ActionVani'), findsOneWidget);
      expect(find.text('Opening the application page'), findsOneWidget);
      expect(find.text('Reading application fields'), findsOneWidget);
      expect(find.text('Portal timed out.'), findsOneWidget);
    },
  );

  testWidgets(
    'ApplicationReviewScreen requires explicit dialog confirmation and supports cancellation',
    (tester) async {
      final receivedEvents = <String>[];
      late ({HttpServer server, StreamSubscription<HttpRequest> sub}) mock;
      late SessionService service;
      late WorkflowController controller;

      await tester.runAsync(() async {
        mock = await _startMockWsServer((socket, message) {
          receivedEvents.add(message['event'] as String);
          _sendStandardBackendFlow(socket, message, readyForReview: true);
        });
        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        controller = WorkflowController(sessionService: service);

        const inputText = 'name: Asha Rao, dob: 2002-04-23';
        await controller.submitTextRequest(
          WorkflowController.parseKeyValueText(inputText),
          userDisplayText: inputText,
        );
      });

      await tester.pumpWidget(
        MaterialApp(
          home: ApplicationReviewScreen(workflowController: controller),
        ),
      );

      expect(find.text('Asha Rao'), findsOneWidget);
      expect(find.text('Form Fill Status'), findsOneWidget);

      // Cancel in confirmation dialog must NOT send user.confirm.
      await tester.scrollUntilVisible(
        find.text('Confirm Application'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(find.text('Confirm Application'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Go Back'));
      await tester.pumpAndSettle();
      expect(receivedEvents.contains('user.confirm'), isFalse);

      // Explicit confirm sends user.confirm and renders outcome.
      await tester.scrollUntilVisible(
        find.text('Confirm Application'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(find.text('Confirm Application'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pump();
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 150)),
      );
      await tester.pumpAndSettle();

      expect(receivedEvents.contains('user.confirm'), isTrue);
      expect(find.text('Outcome: submitted'), findsOneWidget);
      expect(find.text('Reference: Not provided'), findsOneWidget);

      controller.dispose();
      service.dispose();
      await tester.runAsync(() async {
        await mock.sub.cancel();
        await mock.server.close(force: true);
      });
    },
  );

  // ---------------------------------------------------------------------------
  // Stage 6A.1: Task 1 — Workflow state reset & duplicate session.ready
  // ---------------------------------------------------------------------------

  test('new session invalidates a pending operation and ignores a delayed old-session response', () async {
    final oldSubmitReceived = Completer<Map<String, dynamic>>();
    final newSessionReady = Completer<void>();
    final staleResponseSent = Completer<void>();
    final received = <Map<String, dynamic>>[];
    var sessionNumber = 0;
    String? oldRequestId;
    WebSocket? newSessionSocket;
    Map<String, dynamic>? heldNewSubmit;
    final mock = await _startMockWsServer((socket, message) {
      received.add(message);
      final event = message['event'] as String;
      final requestId = message['request_id'] as String;
      final sessionId = message['session_id'] as String?;
      if (event == 'session.start') {
        sessionNumber++;
        final sid = 'pending-session-$sessionNumber';
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': sid,
            'request_id': requestId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
        return;
      }
      if (event == 'user.text.submit' && sessionId == 'pending-session-1') {
        oldRequestId = requestId;
        oldSubmitReceived.complete(message);
        // Hold the old operation without a response until reconnect.
        return;
      }
      if (event == 'user.text.submit' && sessionId == 'pending-session-2') {
        // A delayed old response arrives after session 2 is active. It must
        // be discarded before the valid session-2 response is processed.
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'pending-session-1',
            'request_id': oldRequestId,
            'data': {
              'revision': 99,
              'draft_revision': 99,
              'draft_fields': {'name': 'Old Session Value'},
            },
          }),
        );
        // Probe session correlation with the active request ID too. Keep that
        // request pending until the test releases its valid response.
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'pending-session-1',
            'request_id': requestId,
            'data': {
              'revision': 99,
              'draft_revision': 99,
              'draft_fields': {'name': 'Old Session Value'},
            },
          }),
        );
        newSessionSocket = socket;
        heldNewSubmit = message;
        staleResponseSent.complete();
        return;
      }
      switch (event) {
        case 'form.navigate':
          socket.add(
            jsonEncode({
              'event': 'form.navigate_result',
              'session_id': sessionId,
              'request_id': requestId,
              'data': {'success': true},
            }),
          );
          break;
        case 'form.extract':
          socket.add(
            jsonEncode({
              'event': 'form.extract_result',
              'session_id': sessionId,
              'request_id': requestId,
              'data': {'fields': []},
            }),
          );
          break;
        case 'form.fill':
          socket.add(
            jsonEncode({
              'event': 'form.fill_result',
              'session_id': sessionId,
              'request_id': requestId,
              'data': {
                'fill_success': true,
                'fill_results': [],
                'ai_status': 'complete',
                'ai_issues': [],
                'validation_summary': {
                  'native_valid': true,
                  'required_valid': true,
                },
                'ready_for_review': true,
                'confirmation_id': 'new-session-confirmation',
                'draft_revision': 1,
              },
            }),
          );
          break;
      }
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
    service.messages.listen((message) {
      if (message.event == 'session.ready' &&
          message.sessionId == 'pending-session-2' &&
          !newSessionReady.isCompleted) {
        newSessionReady.complete();
      }
    });

    try {
      final oldFlow = controller.submitTextRequest({'name': 'Old Draft'});
      await oldSubmitReceived.future.timeout(const Duration(seconds: 3));
      expect(controller.isBusy, isTrue);
      expect(service.sessionId, 'pending-session-1');

      await service.disconnect();
      await service.connect();
      await newSessionReady.future.timeout(const Duration(seconds: 3));
      await oldFlow.timeout(const Duration(seconds: 3));

      expect(controller.isBusy, isFalse);
      expect(controller.draftFields, isEmpty);
      expect(controller.confirmationId, isNull);
      expect(controller.lastError, isNull);
      expect(service.sessionId, 'pending-session-2');

      final newFlow = controller.submitTextRequest({'name': 'Current Draft'});
      await staleResponseSent.future.timeout(const Duration(seconds: 3));

      expect(controller.isBusy, isTrue);
      expect(controller.draftFields, isEmpty);
      expect(controller.draftRevision, 0);
      expect(controller.confirmationId, isNull);
      expect(controller.lastError, isNull);
      expect(
        controller.activities.firstWhere((step) => step.id == 'submit').status,
        ActivityStepStatus.inProgress,
      );

      newSessionSocket!.add(
        jsonEncode({
          'event': 'user.text.submit_result',
          'session_id': 'pending-session-2',
          'request_id': heldNewSubmit!['request_id'],
          'data': {
            'revision': 1,
            'draft_revision': 1,
            'draft_fields':
                (heldNewSubmit!['data'] as Map<String, dynamic>)['patch'],
          },
        }),
      );
      await newFlow.timeout(const Duration(seconds: 3));

      expect(controller.draftFields, {'name': 'Current Draft'});
      expect(controller.draftRevision, 1);
      expect(controller.readyForReview, isTrue);
      expect(controller.confirmationId, 'new-session-confirmation');
      expect(controller.lastError, isNull);
      expect(
        controller.messages.map((entry) => entry.text).join(' '),
        isNot(contains('Old Session Value')),
      );
      expect(
        controller.activities.every(
          (step) => step.status != ActivityStepStatus.failed,
        ),
        isTrue,
      );
      expect(
        received.where((message) => message['event'] == 'session.start').length,
        2,
      );
    } finally {
      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  test('WorkflowController resets state on new session after completion or disconnect, ignores duplicate session.ready', () async {
    var sessionCounter = 0;
    final eventsBySession = <String, List<String>>{};

    final mock = await _startMockWsServer((socket, message) {
      final event = message['event'] as String;
      final reqId = message['request_id'];
      if (event == 'session.start') {
        sessionCounter++;
        final sid = 'session-$sessionCounter';
        eventsBySession[sid] = <String>[event];
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': sid,
            'request_id': reqId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
        // Duplicate copy of the same handshake must be harmless.
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': sid,
            'request_id': reqId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
        return;
      }
      final sid = message['session_id'] as String;
      eventsBySession.putIfAbsent(sid, () => <String>[]).add(event);
      switch (event) {
        case 'user.text.submit':
          socket.add(
            jsonEncode({
              'event': 'user.text.submit_result',
              'session_id': sid,
              'request_id': reqId,
              'data': {'revision': 1, 'draft_revision': 1},
            }),
          );
          break;
        case 'form.navigate':
          socket.add(
            jsonEncode({
              'event': 'form.navigate_result',
              'session_id': sid,
              'request_id': reqId,
              'data': {'success': true, 'title': 'Demo Form'},
            }),
          );
          break;
        case 'form.extract':
          socket.add(
            jsonEncode({
              'event': 'form.extract_result',
              'session_id': sid,
              'request_id': reqId,
              'data': {
                'fields': [
                  {'label': 'name', 'type': 'text', 'required': true},
                ],
              },
            }),
          );
          break;
        case 'form.fill':
          socket.add(
            jsonEncode({
              'event': 'form.fill_result',
              'session_id': sid,
              'request_id': reqId,
              'data': {
                'fill_success': true,
                'fill_results': [],
                'ai_status': 'ok',
                'ai_issues': [],
                'validation_summary': {
                  'native_valid': true,
                  'required_valid': true,
                },
                'ready_for_review': true,
                'confirmation_id': 'conf-$sid',
              },
            }),
          );
          break;
        case 'user.confirm':
          socket.add(
            jsonEncode({
              'event': 'form.confirm_result',
              'session_id': sid,
              'request_id': reqId,
              'data': {
                'outcome': 'submitted',
                'portal_message': 'Submitted $sid',
                'reference': null,
              },
            }),
          );
          break;
      }
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    // Session 1: complete full flow.
    await controller.submitTextRequest({'name': 'Asha Rao'});
    expect(controller.confirmationId, 'conf-session-1');

    await controller.confirmSubmission();
    expect(controller.submissionOutcome?.outcome, 'submitted');

    // Session 2 after completed session: must reset & re-run form.navigate.
    await controller.submitTextRequest({'name': 'Ravi Kumar'});
    expect(
      controller.lastError,
      isNull,
      reason:
          'service=${service.state} serviceError=${service.error} sessions=${eventsBySession.keys.toList()}',
    );
    expect(eventsBySession.keys, contains('session-2'));
    expect(eventsBySession['session-2'], [
      'session.start',
      'user.text.submit',
      'form.navigate',
      'form.extract',
      'form.fill',
    ]);
    expect(controller.draftFields['name'], 'Ravi Kumar');
    expect(controller.confirmationId, 'conf-session-2');
    expect(controller.submissionOutcome, isNull);

    // Session 3 after disconnect: old confirmationId cleared & blocked.
    await service.disconnect();
    await controller.submitTextRequest({'name': 'Meera Nair'});
    expect(controller.confirmationId, 'conf-session-3');
    expect(controller.confirmationId, isNot('conf-session-1'));

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
  });

  // ---------------------------------------------------------------------------
  // Stage 6A.1: Task 2 — Fail fast on connection drop & reconnect
  // ---------------------------------------------------------------------------

  for (final dropOnEvent in [
    'user.text.submit',
    'form.navigate',
    'form.fill',
  ]) {
    test(
      'WorkflowController fails fast when connection drops during $dropOnEvent and recovers on reconnect',
      () async {
        var shouldDrop = true;
        final mock = await _startMockWsServer((socket, message) {
          final event = message['event'] as String;
          final reqId = message['request_id'];
          if (event == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': shouldDrop ? 'drop-sid' : 'recover-sid',
                'request_id': reqId,
                'data': {'status': 'active', 'revision': 0},
              }),
            );
            return;
          }
          if (shouldDrop && event == dropOnEvent) {
            unawaited(socket.close());
            return;
          }
          if (event == 'user.text.submit') {
            socket.add(
              jsonEncode({
                'event': 'user.text.submit_result',
                'session_id': shouldDrop ? 'drop-sid' : 'recover-sid',
                'request_id': reqId,
                'data': {'revision': 1, 'draft_revision': 1},
              }),
            );
          } else if (event == 'form.navigate') {
            socket.add(
              jsonEncode({
                'event': 'form.navigate_result',
                'session_id': shouldDrop ? 'drop-sid' : 'recover-sid',
                'request_id': reqId,
                'data': {'success': true, 'title': 'Demo Form'},
              }),
            );
          } else if (event == 'form.extract') {
            socket.add(
              jsonEncode({
                'event': 'form.extract_result',
                'session_id': shouldDrop ? 'drop-sid' : 'recover-sid',
                'request_id': reqId,
                'data': {'fields': []},
              }),
            );
          } else if (event == 'form.fill') {
            socket.add(
              jsonEncode({
                'event': 'form.fill_result',
                'session_id': shouldDrop ? 'drop-sid' : 'recover-sid',
                'request_id': reqId,
                'data': {
                  'fill_success': true,
                  'fill_results': [],
                  'ai_status': 'ok',
                  'ai_issues': [],
                  'validation_summary': {
                    'native_valid': true,
                    'required_valid': true,
                  },
                  'ready_for_review': true,
                  'confirmation_id': 'conf-recover',
                },
              }),
            );
          }
        });

        final service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

        final sw = Stopwatch()..start();
        await controller.submitTextRequest({'name': 'Asha Rao'});
        sw.stop();

        // Must fail fast (well under the 15s request timeout).
        expect(sw.elapsedMilliseconds, lessThan(3000));
        expect(controller.isBusy, isFalse);
        expect(controller.lastError, isNotNull);
        expect(
          controller.activities.any(
            (step) => step.status == ActivityStepStatus.failed,
          ),
          isTrue,
        );

        // Reconnect and succeed on a new request.
        shouldDrop = false;
        await controller.submitTextRequest({'name': 'Asha Rao'});
        expect(controller.lastError, isNull);
        expect(controller.confirmationId, 'conf-recover');

        // Dispose removes SessionService listener cleanly.
        controller.dispose();
        await service.disconnect();
        service.dispose();
        await mock.sub.cancel();
        await mock.server.close(force: true);
      },
    );
  }

  // ---------------------------------------------------------------------------
  // Stage 6A.1: Task 3 — Sensitive-data filtering & no raw UI echo
  // ---------------------------------------------------------------------------

  test('WorkflowController blocks all sensitive categories, JWT/Bearer/API-key patterns, and does not echo raw secrets', () async {
    final sensitiveKeys = <String>[
      'password',
      'user_password',
      'OTP',
      'pin',
      'mPin',
      'token',
      'access_token',
      'secret',
      'Aadhaar',
      'aadhar_number',
      'PAN',
      'IFSC',
      'passport',
      'uid',
      'bank_account',
      'account_no',
      'account_num',
      'acct_no',
      'acct_number',
      'bank_ac_no',
      'bank_account_no',
      'bank_account_number',
      'bank_details',
      'bank_detail',
      'bank_ifsc',
      'Bank Account',
      'account_number',
      'driving_licence',
      'driving_license',
      'voter_id',
      'ration_card',
      'captcha',
      'cookie',
    ];
    for (final key in sensitiveKeys) {
      expect(
        WorkflowController.isSensitiveKey(key),
        isTrue,
        reason: 'Expected key "$key" to be blocked',
      );
    }
    expect(WorkflowController.isSensitiveKey('name'), isFalse);
    expect(WorkflowController.isSensitiveKey('dob'), isFalse);

    expect(
      WorkflowController.containsSensitiveValue('Bearer abcdefgh123456'),
      isTrue,
    );
    expect(
      WorkflowController.containsSensitiveValue(
        'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c',
      ),
      isTrue,
    );
    expect(
      WorkflowController.containsSensitiveValue('sk-1234567890abcdef123456'),
      isTrue,
    );
    for (final providerKey in [
      'ghp_abcdefghijklmnopqrstuvwxyz1234',
      'gho_abcdefghijklmnopqrstuvwxyz1234',
      'github_pat_abcdefghijklmnopqrstuvwxyz1234',
      'xoxb-1234567890-abcdefghijklmnop',
      'AKIA1234567890ABCDEF',
    ]) {
      expect(
        WorkflowController.containsSensitiveValue(providerKey),
        isTrue,
        reason: 'Expected a supported provider-key pattern to be detected',
      );
    }
    expect(SensitiveInput.containsSensitiveInput('Asha Rao'), isFalse);
    expect(
      SensitiveInput.containsSensitiveInput(
        'Applicant details include Aadhaar number 123456789012',
      ),
      isTrue,
    );
    expect(
      SensitiveInput.containsSensitiveInput('Bank details: account_no 12345'),
      isTrue,
    );

    final sentEvents = <String>[];
    final mock = await _startMockWsServer((socket, message) {
      sentEvents.add(message['event'] as String);
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    const rawSensitive = 'aadhaar: 123456789012, otp: 987654';
    final parsed = WorkflowController.parseAndSanitizeText(rawSensitive);
    expect(parsed.hasSensitiveData, isTrue);
    expect(parsed.fields, isEmpty);

    await controller.submitTextRequest(
      parsed.fields,
      userDisplayText: rawSensitive,
      containsSensitiveInput: parsed.hasSensitiveData,
    );

    expect(sentEvents, isEmpty);
    expect(controller.lastError, isNotNull);
    for (final msg in controller.messages) {
      expect(msg.text.contains('123456789012'), isFalse);
      expect(msg.text.contains('987654'), isFalse);
    }
    expect(controller.lastError!.contains('123456789012'), isFalse);

    // Field correction must also reject sensitive keys/values.
    await controller.submitFieldCorrection('pan', 'ABCDE1234F');
    expect(sentEvents, isEmpty);
    expect(controller.lastError!.contains('ABCDE1234F'), isFalse);

    // Sensitive context embedded in an ordinary-looking value must not be sent.
    await controller.submitTextRequest({
      'name': 'Applicant Aadhaar number 123456789012',
    });
    await controller.submitFieldCorrection(
      'name',
      'Please update using Aadhaar number 123456789012',
    );
    expect(sentEvents, isEmpty);
    for (final msg in controller.messages) {
      expect(msg.text.contains('123456789012'), isFalse);
    }

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
  });

  // ---------------------------------------------------------------------------
  // Stage 6A.1: Task 4 — Session ID validation
  // ---------------------------------------------------------------------------

  test('SessionService and WorkflowController ignore messages with incorrect session_id', () async {
    final mock = await _startMockWsServer((socket, message) {
      final event = message['event'] as String;
      final reqId = message['request_id'];
      if (event == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'active-session',
            'request_id': reqId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (event == 'user.text.submit') {
        // Send stale/foreign session frame first, then valid active frame.
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'wrong-session',
            'request_id': reqId,
            'data': {'revision': 99, 'draft_revision': 99},
          }),
        );
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'active-session',
            'request_id': reqId,
            'data': {'revision': 1, 'draft_revision': 1},
          }),
        );
      } else if (event == 'form.navigate') {
        socket.add(
          jsonEncode({
            'event': 'form.navigate_result',
            'session_id': 'active-session',
            'request_id': reqId,
            'data': {'success': true, 'title': 'Demo Form'},
          }),
        );
      } else if (event == 'form.extract') {
        socket.add(
          jsonEncode({
            'event': 'form.extract_result',
            'session_id': 'active-session',
            'request_id': reqId,
            'data': {'fields': []},
          }),
        );
      } else if (event == 'form.fill') {
        socket.add(
          jsonEncode({
            'event': 'form.fill_result',
            'session_id': 'active-session',
            'request_id': reqId,
            'data': {
              'fill_success': true,
              'fill_results': [],
              'ai_status': 'ok',
              'ai_issues': [],
              'validation_summary': {
                'native_valid': true,
                'required_valid': true,
              },
              'ready_for_review': true,
              'confirmation_id': 'conf-active',
            },
          }),
        );
      }
    });

    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    await controller.submitTextRequest({'name': 'Asha Rao'});
    expect(controller.sessionRevision, 1);
    expect(controller.sessionRevision, isNot(99));
    expect(controller.confirmationId, 'conf-active');

    // Direct WorkflowController listener check with foreign session_id.
    final receivedByMessages = <WebSocketMessage>[];
    final sub = service.messages.listen(receivedByMessages.add);
    expect(
      receivedByMessages.any((m) => m.sessionId == 'wrong-session'),
      isFalse,
    );
    await sub.cancel();

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
  });

  // ---------------------------------------------------------------------------
  // Stage 6A.1: Task 5 — Home live mode & Review field correction
  // ---------------------------------------------------------------------------

  testWidgets(
    'ActionVaniHomeScreen live mode submits text, updates ActivityFeed, and shows Review button',
    (tester) async {
      late ({HttpServer server, StreamSubscription<HttpRequest> sub}) mock;
      late SessionService service;
      late WorkflowController controller;
      final receivedEvents = <String>[];

      await tester.runAsync(() async {
        mock = await _startMockWsServer((socket, message) {
          receivedEvents.add(message['event'] as String);
          _sendStandardBackendFlow(socket, message, readyForReview: true);
        });
        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        controller = WorkflowController(sessionService: service);
      });

      var reviewTapped = false;
      await tester.pumpWidget(
        MaterialApp(
          home: ActionVaniHomeScreen(
            demoMode: false,
            backendSessionService: service,
            workflowController: controller,
            onNewApplication: () => reviewTapped = true,
          ),
        ),
      );

      expect(find.text('DEMO PREVIEW · Sample data only'), findsNothing);
      await tester.scrollUntilVisible(
        find.text('Type your application details'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(find.text('Type your application details'), findsOneWidget);

      await tester.enterText(
        find.byType(TextField),
        'name: Asha Rao, dob: 2002-04-23',
      );
      await tester.scrollUntilVisible(
        find.text('Submit Details'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      final submitCallback = tester
          .widget<ElevatedButton>(
            find.widgetWithText(ElevatedButton, 'Submit Details'),
          )
          .onPressed!;
      await tester.runAsync(() async {
        // Invoke the actual button callback in a real async zone so its
        // WebSocket workflow can complete under Flutter's fake-async test.
        submitCallback();
        for (var attempt = 0; controller.isBusy && attempt < 250; attempt++) {
          await Future<void>.delayed(const Duration(milliseconds: 20));
        }
      });
      await tester.pump();

      expect(find.text('LIVE WORKFLOW ACTIVITY'), findsOneWidget);
      expect(
        controller.readyForReview,
        isTrue,
        reason:
            'events=$receivedEvents state=${service.state} error=${controller.lastError} steps=${controller.activities.map((s) => '${s.id}:${s.status}')}',
      );
      for (
        var attempt = 0;
        find.text('Review & Confirm Application').evaluate().isEmpty &&
            attempt < 5;
        attempt++
      ) {
        await tester.drag(find.byType(ListView).first, const Offset(0, -500));
        await tester.pump();
      }
      expect(find.text('Review & Confirm Application'), findsOneWidget);

      await tester.tap(find.text('Review & Confirm Application'));
      expect(reviewTapped, isTrue);

      controller.dispose();
      service.dispose();
      await tester.runAsync(() async {
        await mock.sub.cancel();
        await mock.server.close(force: true);
      });
    },
  );

  testWidgets(
    'ApplicationReviewScreen supports submitFieldCorrection and handles backend error responses',
    (tester) async {
      var failCorrection = false;
      final receivedEvents = <String>[];
      final receivedEnvelopes = <Map<String, dynamic>>[];
      final receivedResponses = <String>[];
      late final Completer<void> correctionResponseReceived;
      late final Completer<({WebSocket socket, Map<String, dynamic> envelope})>
      correctionFillSeen;
      late final Completer<void> correctionFillResultSeen;
      String? correctionRequestId;
      String? correctionFillRequestId;
      var submitCount = 0;
      var sessionRevision = 0;
      var draftRevision = 0;
      late ({HttpServer server, StreamSubscription<HttpRequest> sub}) mock;
      late SessionService service;
      late WorkflowController controller;

      await tester.runAsync(() async {
        // Allocate waiters in the real async zone used by the loopback server.
        correctionResponseReceived = Completer<void>();
        correctionFillSeen =
            Completer<({WebSocket socket, Map<String, dynamic> envelope})>();
        correctionFillResultSeen = Completer<void>();
        mock = await _startMockWsServer((socket, message) {
          final event = message['event'] as String;
          receivedEvents.add(event);
          receivedEnvelopes.add(Map<String, dynamic>.from(message));
          if (failCorrection && event == 'user.text.submit') {
            socket.add(
              jsonEncode({
                'event': 'error',
                'session_id': 'server-session-1',
                'request_id': message['request_id'],
                'data': {
                  'code': 'invalid_draft',
                  'message': 'Invalid correction',
                },
              }),
            );
            return;
          }
          if (event == 'user.text.submit') {
            submitCount++;
            sessionRevision++;
            draftRevision++;
            if (submitCount == 2) {
              correctionRequestId = message['request_id'] as String;
            }
            final data = message['data'] as Map<String, dynamic>;
            socket.add(
              jsonEncode({
                'event': 'user.text.submit_result',
                'session_id': 'server-session-1',
                'request_id': message['request_id'],
                'data': {
                  'revision': sessionRevision,
                  'draft_revision': draftRevision,
                  'draft_fields': data['patch'],
                  'message': 'Draft updated.',
                },
              }),
            );
            return;
          }
          if (event == 'form.fill' &&
              submitCount == 2 &&
              message['session_id'] == 'server-session-1') {
            correctionFillRequestId = message['request_id'] as String;
            correctionFillSeen.complete((socket: socket, envelope: message));
            return;
          }
          _sendStandardBackendFlow(socket, message, readyForReview: true);
        });
        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        controller = WorkflowController(sessionService: service);
        service.messages.listen((message) {
          receivedResponses.add(
            '${message.event}:${message.requestId}:${message.sessionId}',
          );
          if (message.event == 'user.text.submit_result' &&
              message.requestId == correctionRequestId &&
              !correctionResponseReceived.isCompleted) {
            correctionResponseReceived.complete();
          }
          if (message.event == 'form.fill_result' &&
              message.requestId == correctionFillRequestId) {
            if (!correctionFillResultSeen.isCompleted) {
              correctionFillResultSeen.complete();
            }
          }
        });
        await controller.submitTextRequest({'name': 'Asha Rao'});
      });

      await tester.pumpWidget(
        MaterialApp(
          home: ApplicationReviewScreen(workflowController: controller),
        ),
      );

      // Correct through the rendered edit dialog and Save control.
      await tester.tap(find.byTooltip('Edit name'));
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).last, 'Asha S Rao');
      await tester.tap(find.text('Save'));
      // Finish the dialog route transition so _editDetail resumes and emits
      // the correction request before waiting on loopback I/O.
      await tester.pumpAndSettle();

      await tester.runAsync(
        () => correctionResponseReceived.future.timeout(
          const Duration(seconds: 3),
        ),
      );
      // Deliver the socket response to the Flutter test zone. Its controller
      // listener completes the submit step and schedules the fill continuation.
      await tester.pumpAndSettle();

      final fillEvent = await tester.runAsync(() async {
        try {
          return await correctionFillSeen.future.timeout(
            const Duration(seconds: 3),
          );
        } on TimeoutException {
          return null;
        }
      });
      if (fillEvent == null) {
        final diagnostics =
            'events=$receivedEvents '
            'requestIds=${receivedEnvelopes.map((e) => e['request_id']).toList()} '
            'activity=${controller.activities.map((s) => '${s.id}:${s.status}').toList()} '
            'busy=${controller.isBusy} error=${controller.lastError} '
            'session=${service.sessionId} service=${service.state}';
        controller.dispose();
        service.dispose();
        await tester.runAsync(() async {
          await mock.sub.cancel();
          await mock.server.close(force: true);
        });
        fail(
          'Timed out waiting for correction form.fill after 3 seconds: $diagnostics',
        );
      }
      final fillEnvelope = fillEvent.envelope;
      expect(fillEnvelope['event'], 'form.fill');
      expect(fillEnvelope['session_id'], service.sessionId);
      expect(fillEnvelope['request_id'], isNotEmpty);
      expect(receivedEvents.last, 'form.fill');

      final correctionRequest = receivedEnvelopes.firstWhere(
        (envelope) => envelope['request_id'] == correctionRequestId,
      );
      expect(correctionRequest['event'], 'user.text.submit');
      expect((correctionRequest['data'] as Map<String, dynamic>)['patch'], {
        'name': 'Asha S Rao',
      });
      expect(
        (correctionRequest['data'] as Map<String, dynamic>)['revision'],
        1,
      );
      expect(controller.draftRevision, 2);
      expect(controller.draftFields['name'], 'Asha S Rao');
      expect(controller.confirmationId, isNull);
      expect(controller.readyForReview, isFalse);
      expect(
        controller.activities.firstWhere((step) => step.id == 'fill').status,
        ActivityStepStatus.inProgress,
      );
      await tester.scrollUntilVisible(
        find.text('Submitting...'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      expect(
        tester
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Submitting...'),
            )
            .onPressed,
        isNull,
      );

      fillEvent.socket.add(
        jsonEncode({
          'event': 'form.fill_result',
          'session_id': fillEnvelope['session_id'],
          'request_id': fillEnvelope['request_id'],
          'data': {
            'fill_success': true,
            'fill_results': [
              {
                'field': 'name',
                'status': 'filled',
                'verified': true,
                'message': 'Filled and verified',
              },
            ],
            'ai_status': 'complete',
            'ai_issues': <Map<String, dynamic>>[],
            'validation_summary': {
              'native_valid': true,
              'required_valid': true,
            },
            'ready_for_review': true,
            'confirmation_id': 'conf-after-correction',
            'draft_revision': 2,
          },
        }),
      );
      await tester.runAsync(
        () =>
            correctionFillResultSeen.future.timeout(const Duration(seconds: 3)),
      );
      await tester.pumpAndSettle();

      expect(find.text('Asha S Rao'), findsOneWidget);
      expect(controller.draftRevision, 2);
      expect(controller.confirmationId, 'conf-after-correction');
      expect(
        controller.activities.firstWhere((step) => step.id == 'fill').status,
        ActivityStepStatus.completed,
      );
      expect(
        controller.readyForReview,
        isTrue,
        reason:
            'events=$receivedEvents responses=$receivedResponses steps=${controller.activities.map((s) => '${s.id}:${s.status}')} state=${service.state} error=${controller.lastError} busy=${controller.isBusy}',
      );
      expect(
        tester
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Confirm Application'),
            )
            .onPressed,
        isNotNull,
      );

      // Failed correction via backend error event.
      failCorrection = true;
      await tester.runAsync(
        () => controller.submitFieldCorrection('name', 'Bad Value'),
      );
      await tester.pumpAndSettle();

      expect(controller.lastError, 'Invalid correction');
      expect(controller.readyForReview, isFalse);
      expect(controller.confirmationId, isNull);
      await controller.confirmSubmission();
      expect(
        receivedEvents.where((event) => event == 'user.confirm').length,
        0,
      );

      controller.dispose();
      service.dispose();
      await tester.runAsync(() async {
        await mock.sub.cancel();
        await mock.server.close(force: true);
      });
    },
  );

  test('WorkflowController ignores a late duplicate response with a stale request ID', () async {
    final fillSeen = Completer<void>();
    final mock = await _startMockWsServer((socket, message) {
      final event = message['event'] as String;
      final requestId = message['request_id'] as String;
      if (event == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'correlation-session',
            'request_id': requestId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (event == 'user.text.submit') {
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'correlation-session',
            'request_id': requestId,
            'data': {'revision': 1, 'draft_revision': 1},
          }),
        );
      } else if (event == 'form.navigate') {
        socket.add(
          jsonEncode({
            'event': 'form.navigate_result',
            'session_id': 'correlation-session',
            'request_id': requestId,
            'data': {'success': true},
          }),
        );
      } else if (event == 'form.extract') {
        socket.add(
          jsonEncode({
            'event': 'form.extract_result',
            'session_id': 'correlation-session',
            'request_id': requestId,
            'data': {'fields': []},
          }),
        );
      } else if (event == 'form.fill') {
        fillSeen.complete();
        socket.add(
          jsonEncode({
            'event': 'form.fill_result',
            'session_id': 'correlation-session',
            'request_id': 'old-fill-request',
            'data': {
              'fill_success': true,
              'ready_for_review': true,
              'confirmation_id': 'stale-confirmation',
            },
          }),
        );
        Timer(const Duration(milliseconds: 120), () {
          socket.add(
            jsonEncode({
              'event': 'form.fill_result',
              'session_id': 'correlation-session',
              'request_id': requestId,
              'data': {
                'fill_success': true,
                'ready_for_review': false,
                'confirmation_id': null,
                'fill_results': [],
                'ai_issues': [],
                'validation_summary': {
                  'native_valid': true,
                  'required_valid': false,
                },
              },
            }),
          );
        });
      }
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    final flow = controller.submitTextRequest({'name': 'Asha Rao'});
    await fillSeen.future.timeout(const Duration(seconds: 2));
    await Future<void>.delayed(const Duration(milliseconds: 40));
    expect(controller.confirmationId, isNull);
    expect(controller.readyForReview, isFalse);
    await flow;
    expect(controller.confirmationId, isNull);
    expect(controller.readyForReview, isFalse);

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
  });

  test('WorkflowController ignores duplicate and wrong-event responses for fill correlation', () async {
    final mock = await _startMockWsServer((socket, message) {
      final event = message['event'] as String;
      final requestId = message['request_id'];
      if (event == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (event == 'user.text.submit') {
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {'revision': 1, 'draft_revision': 1},
          }),
        );
      } else if (event == 'form.navigate') {
        socket.add(
          jsonEncode({
            'event': 'form.navigate_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {'success': true},
          }),
        );
      } else if (event == 'form.extract') {
        socket.add(
          jsonEncode({
            'event': 'form.extract_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {'fields': []},
          }),
        );
      } else if (event == 'form.fill') {
        socket.add(
          jsonEncode({
            'event': 'form.navigate_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {'success': false},
          }),
        );
        socket.add(
          jsonEncode({
            'event': 'form.fill_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {
              'fill_success': true,
              'ready_for_review': true,
              'confirmation_id': 'first-confirmation',
              'fill_results': [],
              'ai_issues': [],
              'validation_summary': {
                'native_valid': true,
                'required_valid': true,
              },
            },
          }),
        );
        socket.add(
          jsonEncode({
            'event': 'form.fill_result',
            'session_id': 'corr-session',
            'request_id': requestId,
            'data': {
              'fill_success': false,
              'ready_for_review': false,
              'confirmation_id': null,
            },
          }),
        );
      }
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
    try {
      await controller.submitTextRequest({'name': 'Asha Rao'});
      await Future<void>.delayed(const Duration(milliseconds: 40));
      expect(controller.readyForReview, isTrue);
      expect(controller.confirmationId, 'first-confirmation');
      expect(controller.lastError, isNull);
    } finally {
      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    }
  });

  testWidgets(
    'review UI redacts sensitive fill, AI, and portal text while preserving safe explanations',
    (tester) async {
      late final Completer<void> confirmResponseReceived;
      late final Completer<void> confirmRequestReceived;
      late ({HttpServer server, StreamSubscription<HttpRequest> sub}) mock;
      late SessionService service;
      late WorkflowController controller;
      final receivedEvents = <String>[];

      await tester.runAsync(() async {
        confirmResponseReceived = Completer<void>();
        confirmRequestReceived = Completer<void>();
        mock = await _startMockWsServer((socket, message) {
          final event = message['event'] as String;
          final requestId = message['request_id'];
          receivedEvents.add(event);
          switch (event) {
            case 'session.start':
              socket.add(
                jsonEncode({
                  'event': 'session.ready',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {'status': 'active', 'revision': 0},
                }),
              );
              break;
            case 'user.text.submit':
              socket.add(
                jsonEncode({
                  'event': 'user.text.submit_result',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {
                    'revision': 1,
                    'draft_revision': 1,
                    'draft_fields':
                        (message['data'] as Map<String, dynamic>)['patch'],
                  },
                }),
              );
              break;
            case 'form.navigate':
              socket.add(
                jsonEncode({
                  'event': 'form.navigate_result',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {'success': true},
                }),
              );
              break;
            case 'form.extract':
              socket.add(
                jsonEncode({
                  'event': 'form.extract_result',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {
                    'fields': [
                      {
                        'label': 'passport number: X1234567',
                        'type': 'text',
                        'required': true,
                        'tag': 'input',
                      },
                      {
                        'label': 'Applicant name',
                        'type': 'text',
                        'required': true,
                        'tag': 'input',
                      },
                    ],
                  },
                }),
              );
              break;
            case 'form.fill':
              socket.add(
                jsonEncode({
                  'event': 'form.fill_result',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {
                    'fill_success': true,
                    'fill_results': [
                      {
                        'field': 'name',
                        'status': 'filled',
                        'verified': true,
                        'message': 'Aadhaar number: 123456789012 was rejected.',
                      },
                      {
                        'field': 'address',
                        'status': 'filled',
                        'verified': true,
                        'message': 'Details were saved securely.',
                      },
                    ],
                    'ai_status': 'API key: ghp_abcdefghijklmnopqrstuvwxyz1234',
                    'ai_issues': [
                      {'message': 'Authorization: Bearer abcdefgh123456'},
                      {'message': 'Manual review is needed.'},
                    ],
                    'validation_summary': {
                      'native_valid': true,
                      'required_valid': true,
                    },
                    'ready_for_review': true,
                    'confirmation_id': 'redaction-confirmation',
                    'draft_revision': 1,
                  },
                }),
              );
              break;
            case 'user.confirm':
              confirmRequestReceived.complete();
              socket.add(
                jsonEncode({
                  'event': 'form.confirm_result',
                  'session_id': 'redaction-session',
                  'request_id': requestId,
                  'data': {
                    'outcome': 'submitted',
                    'portal_message': 'PAN number: ABCDE1234F was submitted.',
                    'note': 'Your application status is available.',
                    'reference': 'passport number: X1234567',
                  },
                }),
              );
              break;
          }
        });
        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        controller = WorkflowController(sessionService: service);
        service.messages.listen((message) {
          if (message.event == 'form.confirm_result' &&
              !confirmResponseReceived.isCompleted) {
            confirmResponseReceived.complete();
          }
        });
        await controller.submitTextRequest({'name': 'Asha Rao'});
      });

      await tester.pumpWidget(
        MaterialApp(
          home: ApplicationReviewScreen(workflowController: controller),
        ),
      );
      expect(
        controller.extractedFields.first.label,
        SensitiveInput.redactedDisplayText,
      );
      expect(controller.extractedFields.last.label, 'Applicant name');
      expect(
        controller.fillResults.first.message,
        SensitiveInput.redactedDisplayText,
      );
      expect(controller.aiIssues.first, SensitiveInput.redactedDisplayText);
      expect(controller.aiStatus, SensitiveInput.redactedDisplayText);
      expect(
        find.textContaining('Details were saved securely.'),
        findsOneWidget,
      );
      expect(find.textContaining('Manual review is needed.'), findsOneWidget);
      expect(find.textContaining('123456789012'), findsNothing);
      expect(find.textContaining('abcdefgh123456'), findsNothing);
      expect(find.textContaining('Bearer'), findsNothing);

      await tester.scrollUntilVisible(
        find.text('Confirm Application'),
        200,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.tap(find.text('Confirm Application'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Confirm'));
      await tester.pumpAndSettle();
      await tester.runAsync(
        () => confirmRequestReceived.future.timeout(const Duration(seconds: 3)),
      );
      await tester.runAsync(
        () =>
            confirmResponseReceived.future.timeout(const Duration(seconds: 3)),
      );
      await tester.pumpAndSettle();

      expect(receivedEvents, contains('user.confirm'));
      expect(
        controller.submissionOutcome?.portalMessage,
        SensitiveInput.redactedDisplayText,
      );
      expect(
        controller.submissionOutcome?.reference,
        SensitiveInput.redactedDisplayText,
      );
      expect(find.textContaining('PAN number'), findsNothing);
      expect(find.textContaining('ABCDE1234F'), findsNothing);
      expect(find.textContaining('passport number'), findsNothing);
      expect(find.textContaining('X1234567'), findsNothing);
      expect(
        find.textContaining('Your application status is available.'),
        findsOneWidget,
      );

      controller.dispose();
      service.dispose();
      await tester.runAsync(() async {
        await mock.sub.cancel();
        await mock.server.close(force: true);
      });
    },
  );

  test('WorkflowController removes sensitive backend error details and keeps safe messages', () async {
    final cases = <({String? message, bool includeMessage})>[
      (
        message: 'Aadhaar number 123456789012 was rejected',
        includeMessage: true,
      ),
      (message: 'Authorization token: local-test-secret', includeMessage: true),
      (message: 'Invalid correction', includeMessage: true),
      (message: '', includeMessage: true),
      (message: null, includeMessage: false),
    ];
    for (final testCase in cases) {
      final mock = await _startMockWsServer((socket, message) {
        final event = message['event'] as String;
        final requestId = message['request_id'];
        if (event == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'error-session',
              'request_id': requestId,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (event == 'user.text.submit') {
          socket.add(
            jsonEncode({
              'event': 'error',
              'session_id': 'error-session',
              'request_id': requestId,
              'data': {
                if (testCase.includeMessage) 'message': testCase.message,
              },
            }),
          );
        }
      });
      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      try {
        await controller.submitTextRequest({
          'name': 'Asha Rao',
        }, userDisplayText: 'Please correct my name');
        final safe = controller.lastError!;
        expect(safe, isNot(contains('123456789012')));
        expect(safe, isNot(contains('local-test-secret')));
        if (testCase.message == 'Invalid correction') {
          expect(safe, testCase.message);
        } else {
          expect(safe, contains('could not complete this step'));
        }
        final chatText = controller.messages.map((item) => item.text).join(' ');
        expect(chatText, isNot(contains('123456789012')));
        expect(chatText, isNot(contains('local-test-secret')));
        expect(
          controller.activities.map((step) => step.errorMessage).join(' '),
          isNot(contains('123456789012')),
        );
      } finally {
        controller.dispose();
        service.dispose();
        await mock.sub.cancel();
        await mock.server.close(force: true);
      }
    }
  });

  test('WorkflowController retains the request timeout while the connection stays active', () async {
    final mock = await _startMockWsServer((socket, message) {
      final event = message['event'] as String;
      final requestId = message['request_id'] as String;
      if (event == 'session.start') {
        socket.add(
          jsonEncode({
            'event': 'session.ready',
            'session_id': 'timeout-session',
            'request_id': requestId,
            'data': {'status': 'active', 'revision': 0},
          }),
        );
      } else if (event == 'user.text.submit') {
        socket.add(
          jsonEncode({
            'event': 'user.text.submit_result',
            'session_id': 'timeout-session',
            'request_id': requestId,
            'data': {'revision': 1, 'draft_revision': 1},
          }),
        );
      }
      // Keep the socket open and deliberately withhold form.navigate_result.
    });
    final service = SessionService(
      websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
    );
    final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

    final stopwatch = Stopwatch()..start();
    await controller.submitTextRequest({'name': 'Asha Rao'});
    stopwatch.stop();

    expect(
      stopwatch.elapsed,
      greaterThanOrEqualTo(const Duration(seconds: 14)),
    );
    expect(service.state, SessionConnectionState.connected);
    expect(controller.lastError, contains('timed out'));
    expect(
      controller.activities.firstWhere((step) => step.id == 'navigate').status,
      ActivityStepStatus.failed,
    );

    controller.dispose();
    service.dispose();
    await mock.sub.cancel();
    await mock.server.close(force: true);
  });

  test(
    'WorkflowController stops safely after NSSAP navigate when requires_login or stop_after_navigate is set',
    () async {
      final events = <String>[];
      final mock = await _startMockWsServer((socket, message) {
        final event = message['event'] as String;
        events.add(event);
        final rid = message['request_id'] as String;
        if (event == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'nssap-phase2a-sess',
              'request_id': rid,
              'data': {'revision': 0},
            }),
          );
          return;
        }
        if (event == 'intent.classify') {
          socket.add(
            jsonEncode({
              'event': 'intent.classify_result',
              'session_id': 'nssap-phase2a-sess',
              'request_id': rid,
              'data': {
                'status': 'success',
                'intent': 'scholarship_application',
                'target_scheme': 'ssp',
                'confidence': 0.96,
                'clarification_required': false,
                'target_portal': 'nssap',
              },
            }),
          );
          return;
        }
        if (event == 'profile.preload') {
          socket.add(
            jsonEncode({
              'event': 'profile.preload_result',
              'session_id': 'nssap-phase2a-sess',
              'request_id': rid,
              'data': {'preloaded_fields': <String>[], 'revision': 0},
            }),
          );
          return;
        }
        if (event == 'form.navigate') {
          expect(message['data']['auth_token'], 'tok-phase2a');
          socket.add(
            jsonEncode({
              'event': 'form.navigate_result',
              'session_id': 'nssap-phase2a-sess',
              'request_id': rid,
              'data': {
                'success': true,
                'title': 'NSSAP Login',
                'portal_state': 'login',
                'requires_login': true,
                'stop_after_navigate': true,
                'portal_message':
                    'The scholarship portal requires you to sign in.',
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-phase2a');

      await controller.classifyIntent('I want to apply for a scholarship');

      expect(events, [
        'session.start',
        'intent.classify',
        'profile.preload',
        'form.navigate',
      ]);
      expect(events, isNot(contains('form.extract')));
      expect(events, isNot(contains('form.fill')));
      expect(controller.portalState, 'login');
      expect(controller.requiresPortalLogin, isTrue);
      expect(
        controller.messages.any(
          (m) =>
              m.fromAssistant &&
              m.text == 'The scholarship portal requires you to sign in.',
        ),
        isTrue,
      );

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'WorkflowController.submitPortalLogin sends portal.login, populates Section A fields, and never stores credentials',
    () async {
      final events = <String>[];
      final mock = await _startMockWsServer((socket, message) {
        final event = message['event'] as String;
        events.add(event);
        final rid = message['request_id'] as String;
        if (event == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'nssap-phase2b-sess',
              'request_id': rid,
              'data': {'revision': 0},
            }),
          );
          return;
        }
        if (event == 'portal.login') {
          expect(message['data']['username'], 'rahul.demo');
          expect(message['data']['password'], 'Demo@1234');
          socket.add(
            jsonEncode({
              'event': 'portal.login_result',
              'session_id': 'nssap-phase2b-sess',
              'request_id': rid,
              'data': {
                'success': true,
                'portal_state': 'application_form',
                'requires_login': false,
                'portal_message':
                    'Signed in to the scholarship portal. Section A: Personal Information is ready (2 fields discovered).',
                'section_title': 'Section A: Personal Information',
                'fields': [
                  {
                    'label': 'Student Full Name',
                    'type': 'text',
                    'required': true,
                    'tag': 'input',
                  },
                  {
                    'label': 'Date of Birth',
                    'type': 'date',
                    'required': true,
                    'tag': 'input',
                  },
                ],
                'progress': {
                  'fields_discovered': 2,
                  'mappings_accepted': 0,
                  'fields_filled': 0,
                  'documents_uploaded': 0,
                },
                'stop_after_init': true,
              },
            }),
          );
          return;
        }
        if (event == 'section.execute') {
          socket.add(
            jsonEncode({
              'event': 'section.execute_result',
              'session_id': 'nssap-phase2b-sess',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
                'section_title': 'Section A: Personal Information',
                'portal_message':
                    'Section: Section A: Personal Information — Missing field: Date of Birth (Expected type: date)',
                'pending_question': {
                  'question_id': 'q_1_dateOfBirth',
                  'field_key': 'dateOfBirth',
                  'label': 'Date of Birth',
                  'type': 'date',
                },
                'fields': [
                  {
                    'label': 'Student Full Name',
                    'type': 'text',
                    'required': true,
                    'tag': 'input',
                  },
                  {
                    'label': 'Date of Birth',
                    'type': 'date',
                    'required': true,
                    'tag': 'input',
                  },
                ],
                'filled_fields': <String>[],
                'missing_fields': ['dateOfBirth'],
                'validation_errors': <Map<String, dynamic>>[],
                'advanced': false,
                'completed_sections': <String>[],
                'progress': {
                  'fields_discovered': 2,
                  'mappings_accepted': 0,
                  'fields_filled': 0,
                  'documents_uploaded': 0,
                  'missing_fields': ['dateOfBirth'],
                },
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-phase2b');

      final ok = await controller.submitPortalLogin(
        username: 'rahul.demo',
        password: 'Demo@1234',
      );

      expect(ok, isTrue);
      expect(events, ['session.start', 'portal.login', 'section.execute']);
      expect(controller.portalState, 'application_form');
      expect(controller.requiresPortalLogin, isFalse);
      expect(controller.extractedFields.length, 2);
      expect(controller.automationProgress?.fieldsDiscovered, 2);
      expect(
        controller.messages.any((m) => m.text.contains('Demo@1234')),
        isFalse,
      );
      expect(controller.draftFields.containsValue('Demo@1234'), isFalse);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'WorkflowController.executeActiveSection pauses on missing field and routes user reply to section.answer',
    () async {
      final events = <String>[];
      final mock = await _startMockWsServer((socket, message) {
        final event = message['event'] as String;
        events.add(event);
        final rid = message['request_id'] as String;
        if (event == 'session.start') {
          socket.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'nssap-phase2c-sess',
              'request_id': rid,
              'data': {'revision': 0},
            }),
          );
          return;
        }
        if (event == 'section.execute') {
          socket.add(
            jsonEncode({
              'event': 'section.execute_result',
              'session_id': 'nssap-phase2c-sess',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
                'section_title': 'Section C: Family and Income Details',
                'portal_message':
                    "Section: Section C: Family and Income Details — Missing field: Father's Occupation (Expected type: text)",
                'pending_question': {
                  'question_id': 'q_1_fatherOccupation',
                  'field_key': 'fatherOccupation',
                  'label': "Father's Occupation",
                  'type': 'text',
                },
                'fields': <Map<String, dynamic>>[],
                'filled_fields': ['familyFatherName'],
                'missing_fields': ['fatherOccupation'],
                'validation_errors': <Map<String, dynamic>>[],
                'advanced': false,
                'completed_sections': ['Section A: Personal Information'],
                'progress': {
                  'fields_discovered': 13,
                  'mappings_accepted': 1,
                  'fields_filled': 1,
                  'documents_uploaded': 0,
                  'missing_fields': ['fatherOccupation'],
                },
              },
            }),
          );
          return;
        }
        if (event == 'section.answer') {
          expect(message['data']['question_id'], 'q_1_fatherOccupation');
          expect(message['data']['value'], 'Farmer');
          socket.add(
            jsonEncode({
              'event': 'section.execute_result',
              'session_id': 'nssap-phase2c-sess',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'SECTION_ADVANCED',
                'section_title': 'Section D: 10th Standard Academic Details',
                'portal_message':
                    'Completed Section C: Family and Income Details. Moved to Section D: 10th Standard Academic Details.',
                'pending_question': null,
                'fields': <Map<String, dynamic>>[],
                'filled_fields': ['fatherOccupation'],
                'missing_fields': <String>[],
                'validation_errors': <Map<String, dynamic>>[],
                'advanced': true,
                'completed_sections': [
                  'Section A: Personal Information',
                  'Section C: Family and Income Details',
                ],
                'progress': {
                  'fields_discovered': 10,
                  'mappings_accepted': 1,
                  'fields_filled': 1,
                  'documents_uploaded': 0,
                  'missing_fields': <String>[],
                },
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-phase2c');

      await controller.executeActiveSection();
      expect(controller.pendingQuestionId, 'q_1_fatherOccupation');
      expect(
        controller.currentSectionTitle,
        'Section C: Family and Income Details',
      );
      expect(controller.automationProgress?.fieldsFilled, 1);

      await controller.submitNaturalOrStructuredInput('Farmer');
      expect(events, ['session.start', 'section.execute', 'section.answer']);
      expect(controller.pendingQuestionId, isNull);
      expect(
        controller.currentSectionTitle,
        'Section D: 10th Standard Academic Details',
      );
      expect(controller.completedSections.length, 2);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'Phase 2D.1: WorkflowController retains pendingQuestionId on VALIDATION_ERROR and parses quick_replies',
    () async {
      final mock = await _startMockWsServer((ws, msg) {
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-2d1-flutter',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'section.execute') {
          ws.add(
            jsonEncode({
              'event': 'section.execute_result',
              'session_id': 'sess-2d1-flutter',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
                'section_title': 'Section A: Personal Information',
                'portal_message':
                    'Could you please tell me your gender? You can choose from: Male, Female, Other.',
                'pending_question': {
                  'question_id': 'q_secA_gender',
                  'section_title': 'Section A: Personal Information',
                  'field_key': 'gender',
                  'label': 'Gender *',
                  'type': 'select',
                  'options': ['Male', 'Female', 'Other'],
                  'quick_replies': ['Male', 'Female', 'Other'],
                },
                'fields': <Map<String, dynamic>>[],
                'filled_fields': <dynamic>[],
                'missing_fields': ['gender'],
                'validation_errors': <Map<String, dynamic>>[],
                'advanced': false,
                'completed_sections': <String>[],
                'progress': {
                  'fields_discovered': 5,
                  'mappings_accepted': 0,
                  'fields_filled': 0,
                  'documents_uploaded': 0,
                  'missing_fields': ['gender'],
                },
              },
            }),
          );
        } else if (ev == 'section.answer') {
          final ansVal = (msg['data'] as Map<String, dynamic>)['value'];
          if (ansVal == 'invalid') {
            ws.add(
              jsonEncode({
                'event': 'section.execute_result',
                'session_id': 'sess-2d1-flutter',
                'request_id': rid,
                'data': {
                  'success': false,
                  'workflow_state': 'VALIDATION_ERROR',
                  'section_title': 'Section A: Personal Information',
                  'portal_message':
                      'Please choose one of the available options for Gender.',
                  'pending_question': null,
                  'fields': <Map<String, dynamic>>[],
                  'filled_fields': <dynamic>[],
                  'missing_fields': ['gender'],
                  'validation_errors': [
                    {'field': 'gender', 'message': 'Invalid gender'},
                  ],
                  'advanced': false,
                  'completed_sections': <String>[],
                },
              }),
            );
          } else {
            ws.add(
              jsonEncode({
                'event': 'section.execute_result',
                'session_id': 'sess-2d1-flutter',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'SECTION_ADVANCED',
                  'section_title': 'Section B: Contact Details',
                  'portal_message': 'Got it, I have set Gender to Female.',
                  'pending_question': null,
                  'fields': <Map<String, dynamic>>[],
                  'filled_fields': [
                    {'field': 'gender', 'value': 'Female'},
                  ],
                  'missing_fields': <String>[],
                  'validation_errors': <Map<String, dynamic>>[],
                  'advanced': true,
                  'completed_sections': ['Section A: Personal Information'],
                },
              }),
            );
          }
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-2d1');

      await controller.executeActiveSection();
      expect(
        controller.pendingQuestionId,
        'q_secA_gender',
        reason:
            'state=${controller.sectionWorkflowState} err=${controller.lastError} msgs=${controller.messages.map((m) => m.text).toList()}',
      );
      expect(controller.pendingQuickReplies, ['Male', 'Female', 'Other']);

      // Recoverable validation error must NOT clear pendingQuestionId or quickReplies.
      await controller.submitNaturalOrStructuredInput('invalid');
      expect(controller.sectionWorkflowState, 'VALIDATION_ERROR');
      expect(controller.pendingQuestionId, 'q_secA_gender');
      expect(controller.pendingQuickReplies, ['Male', 'Female', 'Other']);

      // Valid retry succeeds and clears pendingQuestionId.
      await controller.submitNaturalOrStructuredInput('Female');
      expect(controller.sectionWorkflowState, 'SECTION_ADVANCED');
      expect(controller.pendingQuestionId, isNull);
      expect(controller.pendingQuickReplies, isEmpty);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  testWidgets(
    'Phase 2D.1: ActionVaniHomeScreen live layout places Conversation above composer, Live Workflow Activity below composer, and taps quick replies',
    (tester) async {
      final sentEvents = <Map<String, dynamic>>[];
      late ({HttpServer server, StreamSubscription<HttpRequest> sub}) mock;
      late SessionService service;
      late WorkflowController controller;

      await tester.runAsync(() async {
        mock = await _startMockWsServer((ws, msg) {
          sentEvents.add(msg);
          final ev = msg['event'] as String?;
          final rid = msg['request_id'] as String?;
          if (ev == 'session.start') {
            ws.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': 'sess-2d1-ui',
                'request_id': rid,
                'data': {'status': 'active', 'revision': 0},
              }),
            );
          } else if (ev == 'section.execute') {
            ws.add(
              jsonEncode({
                'event': 'section.execute_result',
                'session_id': 'sess-2d1-ui',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
                  'section_title': 'Section A: Personal Information',
                  'portal_message': 'Could you please tell me your gender?',
                  'pending_question': {
                    'question_id': 'q_secA_gender',
                    'section_title': 'Section A: Personal Information',
                    'field_key': 'gender',
                    'label': 'Gender *',
                    'type': 'select',
                    'options': ['Male', 'Female', 'Other'],
                    'quick_replies': ['Male', 'Female', 'Other'],
                  },
                  'fields': <Map<String, dynamic>>[],
                  'filled_fields': <dynamic>[],
                  'missing_fields': ['gender'],
                  'validation_errors': <Map<String, dynamic>>[],
                  'advanced': false,
                  'completed_sections': <String>[],
                  'progress': {
                    'fields_discovered': 4,
                    'mappings_accepted': 0,
                    'fields_filled': 0,
                    'documents_uploaded': 0,
                    'missing_fields': ['gender'],
                  },
                },
              }),
            );
          } else if (ev == 'section.answer') {
            ws.add(
              jsonEncode({
                'event': 'section.execute_result',
                'session_id': 'sess-2d1-ui',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'SECTION_ADVANCED',
                  'section_title': 'Section B: Contact Details',
                  'portal_message': 'Got it, I have set Gender to Female.',
                  'pending_question': null,
                  'fields': <Map<String, dynamic>>[],
                  'filled_fields': [
                    {'field': 'gender', 'value': 'Female'},
                  ],
                  'missing_fields': <String>[],
                  'validation_errors': <Map<String, dynamic>>[],
                  'advanced': true,
                  'completed_sections': ['Section A: Personal Information'],
                },
              }),
            );
          }
        });

        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
        );
        controller = WorkflowController(sessionService: service);
        controller.setAuthToken('tok-2d1-ui');
      });

      await tester.pumpWidget(
        MaterialApp(
          home: ActionVaniHomeScreen(
            demoMode: false,
            backendSessionService: service,
            workflowController: controller,
            voiceState: VoiceUiState.idle,
            messages: const [],
            capturedFields: const [],
            onNewApplication: () {},
          ),
        ),
      );

      // Before workflow starts, original large voice-first interface is visible above Conversation.
      expect(find.text('YOUR VOICE ASSISTANT'), findsOneWidget);
      final voiceCardY = tester.getTopLeft(find.text('YOUR VOICE ASSISTANT')).dy;
      final initialConvY = tester.getTopLeft(find.text('Conversation')).dy;
      expect(voiceCardY < initialConvY, isTrue);

      await tester.runAsync(() => controller.executeActiveSection());
      await tester.pumpAndSettle();

      final activeMsgFinder = find.text('Could you please tell me your gender?');
      if (activeMsgFinder.evaluate().isEmpty) {
        await tester.drag(find.byType(ListView).first, const Offset(0, -250));
        await tester.pumpAndSettle();
      }
      final composerFinder = find.text('Type your application details');
      final activityFinder = find.text('LIVE WORKFLOW ACTIVITY');
      final femaleChipFinder = find.widgetWithText(ActionChip, 'Female');

      expect(activeMsgFinder, findsOneWidget);
      expect(composerFinder, findsOneWidget);
      expect(activityFinder, findsOneWidget);
      expect(femaleChipFinder, findsOneWidget);

      final msgY = tester.getTopLeft(activeMsgFinder).dy;
      final composerY = tester.getTopLeft(composerFinder).dy;
      final activityY = tester.getTopLeft(activityFinder).dy;

      expect(msgY < composerY, isTrue);
      expect(composerY < activityY, isTrue);

      await tester.tap(femaleChipFinder);
      await tester.runAsync(
        () => Future<void>.delayed(const Duration(milliseconds: 100)),
      );
      await tester.pumpAndSettle();

      final answerEvents = sentEvents
          .where((e) => e['event'] == 'section.answer')
          .toList();
      expect(answerEvents.length, 1);
      expect(
        (answerEvents.first['data'] as Map<String, dynamic>)['value'],
        'Female',
      );
      expect(find.text('Got it, I have set Gender to Female.'), findsOneWidget);

      await tester.runAsync(() async {
        controller.dispose();
        service.dispose();
        await mock.sub.cancel();
        await mock.server.close(force: true);
      });
    },
  );

  test(
    'Part A: intent clarification reply ("Yes, NSP.") routes to intent.classify rather than user.text.submit or section.answer',
    () async {
      final events = <Map<String, dynamic>>[];
      var classifyCount = 0;
      final mock = await _startMockWsServer((ws, msg) {
        events.add(msg);
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-clarify-nsp',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'intent.classify') {
          classifyCount++;
          if (classifyCount == 1) {
            ws.add(
              jsonEncode({
                'event': 'intent.classify_result',
                'session_id': 'sess-clarify-nsp',
                'request_id': rid,
                'data': {
                  'status': 'success',
                  'intent': 'unknown',
                  'clarification_required': true,
                  'is_mock': false,
                },
              }),
            );
          } else {
            ws.add(
              jsonEncode({
                'event': 'intent.classify_result',
                'session_id': 'sess-clarify-nsp',
                'request_id': rid,
                'data': {
                  'status': 'success',
                  'intent': 'scholarship_application',
                  'target_scheme': 'nsp',
                  'target_portal': 'nssap',
                  'demo_portal_enabled': true,
                  'clarification_required': false,
                  'is_mock': false,
                },
              }),
            );
          }
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );

      await controller.submitNaturalOrStructuredInput('I need help');
      expect(controller.clarificationRequired, isTrue);
      expect(controller.isWorkflowActive, isFalse);

      await controller.submitNaturalOrStructuredInput('Yes, NSP.');
      expect(controller.clarificationRequired, isFalse);
      expect(controller.detectedIntent, 'scholarship_application');
      expect(controller.isWorkflowActive, isTrue);

      final sentEventNames = events.map((e) => e['event']).toList();
      expect(sentEventNames, ['session.start', 'intent.classify', 'intent.classify']);
      expect(sentEventNames.contains('user.text.submit'), isFalse);
      expect(sentEventNames.contains('section.answer'), isFalse);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'Phase 2E: WorkflowController.executeDocumentUploads handles WAIT_FOR_MISSING_DOCUMENT and resumes to DOCUMENTS_READY',
    () async {
      var docCalls = 0;
      final mock = await _startMockWsServer((ws, msg) {
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-2e-docs',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'documents.execute') {
          docCalls++;
          if (docCalls == 1) {
            ws.add(
              jsonEncode({
                'event': 'documents.execute_result',
                'session_id': 'sess-2e-docs',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'WAIT_FOR_MISSING_DOCUMENT',
                  'portal_message':
                      'Please upload your 12th Marksheet so I can attach it to your application.',
                  'pending_document': {
                    'slot_key': 'twelfthMarksheet',
                    'label': '4. 12th Marksheet',
                  },
                  'documents_uploaded': 2,
                },
              }),
            );
          } else {
            ws.add(
              jsonEncode({
                'event': 'documents.execute_result',
                'session_id': 'sess-2e-docs',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'DOCUMENTS_READY',
                  'portal_message':
                      'All 3 required document(s) have been attached and verified on the portal.',
                  'pending_document': null,
                  'documents_uploaded': 3,
                },
              }),
            );
          }
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-2e');

      final firstOk = await controller.executeDocumentUploads();
      expect(firstOk, isFalse);
      expect(controller.pendingDocumentSlot, 'twelfthMarksheet');
      expect(controller.sectionWorkflowState, 'WAIT_FOR_MISSING_DOCUMENT');

      final secondOk = await controller.executeDocumentUploads();
      expect(secondOk, isTrue);
      expect(controller.pendingDocumentSlot, isNull);
      expect(controller.sectionWorkflowState, 'DOCUMENTS_READY');

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'Phase 2F: WorkflowController runs manual bank fallback -> preview -> review confirm -> manual CAPTCHA stop',
    () async {
      final events = <String>[];
      final mock = await _startMockWsServer((ws, msg) {
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev != null) events.add(ev);
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-2f-flow',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'bank.manual_check') {
          ws.add(
            jsonEncode({
              'event': 'bank.submit_result',
              'session_id': 'sess-2f-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'DOCUMENTS_READY',
                'section_title': 'Section I: Document Upload',
                'portal_message': 'All 9 required documents attached.',
                'documents_uploaded': 9,
              },
            }),
          );
        } else if (ev == 'preview.fetch') {
          ws.add(
            jsonEncode({
              'event': 'preview.result',
              'session_id': 'sess-2f-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_REVIEW_CONFIRMATION',
                'section_title': 'Application Preview & Verification',
                'preview_blocks': [
                  {
                    'title': 'Section H: Bank Account Details',
                    'rows': [
                      {'label': 'Masked Account', 'value': '********7890'},
                    ],
                  },
                ],
                'portal_message': 'Preview loaded.',
              },
            }),
          );
        } else if (ev == 'preview.confirm_review') {
          ws.add(
            jsonEncode({
              'event': 'preview.confirm_result',
              'session_id': 'sess-2f-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_MANUAL_CAPTCHA',
                'portal_message': 'Enter CAPTCHA from browser.',
              },
            }),
          );
        } else if (ev == 'captcha.verify') {
          ws.add(
            jsonEncode({
              'event': 'captcha.verify_result',
              'session_id': 'sess-2f-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'READY_FOR_FINAL_SUBMISSION',
                'captcha_verified': true,
                'declaration_accepted': false,
                'final_submission_disabled': true,
                'portal_message':
                    'CAPTCHA verified. Final submission remains disabled.',
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-2f');

      expect(await controller.checkManualBankCompletion(), isTrue);
      expect(controller.sectionWorkflowState, 'DOCUMENTS_READY');

      expect(await controller.fetchApplicationPreview(), isTrue);
      expect(controller.previewBlocks.length, 1);

      expect(await controller.confirmApplicationReview(confirmed: true), isTrue);
      expect(controller.sectionWorkflowState, 'WAIT_FOR_MANUAL_CAPTCHA');

      expect(await controller.verifyManualCaptcha('ABC234'), isTrue);
      expect(controller.captchaVerified, isTrue);
      expect(controller.readyForFinalSubmission, isTrue);
      expect(events, [
        'session.start',
        'bank.manual_check',
        'preview.fetch',
        'preview.confirm_review',
        'captcha.verify',
      ]);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'Phase 2G: WorkflowController runs declaration.accept -> submission.execute -> receipt creation and retry download',
    () async {
      final events = <String>[];
      final mock = await _startMockWsServer((ws, msg) {
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev != null) events.add(ev);
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-2g-flow',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'declaration.accept') {
          ws.add(
            jsonEncode({
              'event': 'declaration.accept_result',
              'session_id': 'sess-2g-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'WAIT_FOR_FINAL_SUBMISSION_CONSENT',
                'declaration_accepted': true,
                'confirmation_id': 'conf-2g-once',
                'portal_message':
                    'Your application is ready. Are you sure you want to submit it?',
              },
            }),
          );
        } else if (ev == 'submission.execute') {
          ws.add(
            jsonEncode({
              'event': 'submission.result',
              'session_id': 'sess-2g-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'SUBMISSION_SUCCESS',
                'reference_number': 'AVSCH-2026-884422',
                'portal_status': 'Submitted',
                'receipt_id': 'AVSCH-2026-884422',
                'acknowledgement_available': false,
                'portal_message':
                    'Your application was submitted successfully, but I could not download the acknowledgement.',
              },
            }),
          );
        } else if (ev == 'receipt.retry_download') {
          ws.add(
            jsonEncode({
              'event': 'receipt.download_result',
              'session_id': 'sess-2g-flow',
              'request_id': rid,
              'data': {
                'success': true,
                'workflow_state': 'SUBMISSION_SUCCESS',
                'reference_number': 'AVSCH-2026-884422',
                'receipt_id': 'AVSCH-2026-884422',
                'acknowledgement_available': true,
                'portal_message': 'Acknowledgement PDF downloaded.',
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-2g');

      expect(await controller.acceptFinalDeclaration(accepted: true), isTrue);
      expect(controller.declarationAccepted, isTrue);
      expect(controller.submissionConfirmationId, 'conf-2g-once');

      expect(await controller.executeFinalSubmission(confirmed: true), isTrue);
      expect(controller.submittedReferenceNumber, 'AVSCH-2026-884422');
      expect(controller.receipts.length, 1);
      expect(controller.acknowledgementAvailable, isFalse);

      expect(await controller.retryAcknowledgementDownload(), isTrue);
      expect(controller.acknowledgementAvailable, isTrue);
      expect(events, [
        'session.start',
        'declaration.accept',
        'submission.execute',
        'receipt.retry_download',
      ]);

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );

  test(
    'WorkflowController parses natural workflow commands before pending answers and executes pause/resume/restart',
    () async {
      expect(
        WorkflowController.parseWorkflowControlCommand("Let's start again"),
        'restart_application',
      );
      expect(
        WorkflowController.parseWorkflowControlCommand('new conversation'),
        'new_conversation',
      );
      expect(
        WorkflowController.parseWorkflowControlCommand('pause'),
        'pause_workflow',
      );
      expect(
        WorkflowController.parseWorkflowControlCommand('resume'),
        'resume_workflow',
      );
      expect(
        WorkflowController.parseWorkflowControlCommand('cancel application'),
        'cancel_application',
      );
      expect(
        WorkflowController.parseWorkflowControlCommand('My name is Priya Sharma'),
        isNull,
      );

      final events = <String>[];
      final mock = await _startMockWsServer((ws, msg) {
        final ev = msg['event'] as String?;
        final rid = msg['request_id'] as String?;
        if (ev != null) events.add(ev);
        if (ev == 'session.start') {
          ws.add(
            jsonEncode({
              'event': 'session.ready',
              'session_id': 'sess-ctrl-1',
              'request_id': rid,
              'data': {'status': 'active', 'revision': 0},
            }),
          );
        } else if (ev == 'workflow.control') {
          final d = (msg['data'] as Map<String, dynamic>?) ?? {};
          ws.add(
            jsonEncode({
              'event': 'workflow.control_result',
              'session_id': 'sess-ctrl-1',
              'request_id': rid,
              'data': {
                'success': true,
                'action': d['action'],
                'confirmation_required': false,
                'portal_message': 'Control ${d['action']} applied.',
              },
            }),
          );
        }
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${mock.server.port}',
      );
      final controller = WorkflowController(
      sessionService: service,
      requestTimeout: const Duration(seconds: 15),
    );
      controller.setAuthToken('tok-ctrl');
      await service.connect();

      await controller.executeWorkflowControl('pause_workflow');
      expect(controller.isWorkflowPaused, isTrue);

      await controller.executeWorkflowControl('resume_workflow');
      expect(controller.isWorkflowPaused, isFalse);

      await controller.submitNaturalOrStructuredInput("Let's start again");
      expect(
        controller.pendingControlConfirmationAction,
        'restart_application',
      );
      expect(controller.pendingQuickReplies, ['Confirm', 'Keep current']);

      await controller.submitNaturalOrStructuredInput('Confirm');
      expect(controller.pendingControlConfirmationAction, isNull);
      expect(events, contains('workflow.control'));

      controller.dispose();
      service.dispose();
      await mock.sub.cancel();
      await mock.server.close(force: true);
    },
  );
}

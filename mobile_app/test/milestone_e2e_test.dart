import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/media_services.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/screens/home_screen.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets(
    'HomeScreen hides premature preview on partial info, supports voice playback & consent flow',
    (tester) async {
      final playedPaths = <String>[];
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(const MethodChannel('actionvani/audio'), (
        call,
      ) async {
        if (call.method == 'playAudio') {
          final args = call.arguments as Map<dynamic, dynamic>;
          playedPaths.add(args['path'] as String);
          return true;
        }
        return true;
      });

      late HttpServer wsServer;
      late SessionService service;
      late WorkflowController controller;
      final draft = <String, String>{};
      var rev = 0;

      await tester.runAsync(() async {
        wsServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
        wsServer.listen((req) async {
          final socket = await WebSocketTransformer.upgrade(req);
          socket.listen((raw) {
            final msg = jsonDecode(raw as String) as Map<String, dynamic>;
            final event = msg['event'] as String;
            final rid = msg['request_id'];
            final data = (msg['data'] as Map<String, dynamic>?) ?? const {};

            if (event == 'session.start') {
              socket.add(
                jsonEncode({
                  'event': 'session.ready',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {'revision': 0, 'draft_revision': 0},
                }),
              );
            } else if (event == 'user.text.submit') {
              rev++;
              if (data['patch'] is Map<String, dynamic>) {
                (data['patch'] as Map<String, dynamic>).forEach((k, v) {
                  draft[k] = v.toString();
                });
              } else if (data['text'] == 'Priyanka') {
                draft['name'] = 'Priyanka';
              }
              socket.add(
                jsonEncode({
                  'event': 'user.text.submit_result',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {
                    'revision': rev,
                    'draft_revision': rev,
                    'draft_fields': Map<String, dynamic>.from(draft),
                    'clarification_required': false,
                  },
                }),
              );
            } else if (event == 'form.navigate') {
              socket.add(
                jsonEncode({
                  'event': 'form.navigate_result',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {'success': true, 'title': 'Demo'},
                }),
              );
            } else if (event == 'form.extract') {
              socket.add(
                jsonEncode({
                  'event': 'form.extract_result',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {
                    'fields': [
                      {'label': 'Full Name', 'type': 'text', 'required': true},
                    ],
                  },
                }),
              );
            } else if (event == 'form.fill') {
              final missing = <String>[
                if (!draft.containsKey('name')) 'name',
                if (!draft.containsKey('dob')) 'dob',
                if (!draft.containsKey('gender')) 'gender',
              ];
              socket.add(
                jsonEncode({
                  'event': 'form.fill_result',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {
                    'fill_success': true,
                    'fill_results': [],
                    'ai_status': 'partial',
                    'ai_issues': [],
                    'validation_summary': {
                      'native_valid': true,
                      'required_valid': true,
                    },
                    'missing_fields': missing,
                    'manual_review_fields': missing.isEmpty
                        ? ['consent_or_manual_control']
                        : <String>[],
                    'pending_field': missing.isNotEmpty ? missing.first : null,
                    'next_question': missing.isNotEmpty
                        ? 'Your full name is saved. What is your date of birth?'
                        : 'Manual consent required.',
                    'ready_for_review': false,
                  },
                }),
              );
            } else if (event == 'user.consent') {
              rev++;
              socket.add(
                jsonEncode({
                  'event': 'user.consent_result',
                  'session_id': 'sid-m2',
                  'request_id': rid,
                  'data': {
                    'consent_confirmed': true,
                    'ready_for_review': true,
                    'confirmation_id': 'conf-m2',
                    'revision': rev,
                    'draft_revision': rev,
                  },
                }),
              );
            }
          });
        });

        service = SessionService(
          websocketUrl: 'ws://127.0.0.1:${wsServer.port}',
        );
        controller = WorkflowController(sessionService: service);

        // Partial info with audioPath (no premature preview!)
        await controller.submitTextRequest(
          {'name': 'Priyanka'},
          userDisplayText: 'Priyanka',
          audioPath: '/tmp/voice_1.m4a',
        );
      });

      final voiceService = VoiceInputService();
      final docService = DocumentOcrService();

      await tester.pumpWidget(
        MaterialApp(
          home: ActionVaniHomeScreen(
            demoMode: false,
            backendSessionService: service,
            workflowController: controller,
            voiceInputService: voiceService,
            documentOcrService: docService,
          ),
        ),
      );

      // Unified composer icons are present (scroll into view first).
      await tester.scrollUntilVisible(
        find.byTooltip('Attach PDF or Image'),
        200,
        scrollable: find.descendant(
          of: find.byType(ListView),
          matching: find.byType(Scrollable),
        ).first,
      );
      expect(find.byTooltip('Attach PDF or Image'), findsOneWidget);
      expect(find.byTooltip('Scan Document with Camera'), findsOneWidget);
      expect(find.byTooltip('Record voice message'), findsOneWidget);

      // Premature preview must NOT appear when dob & gender are missing.
      expect(controller.showApplicationPreview, isFalse);
      expect(find.text('Review Application Details'), findsNothing);

      // Voice note playback button works.
      await tester.scrollUntilVisible(
        find.text('Play Voice Note'),
        200,
        scrollable: find.descendant(
          of: find.byType(ListView),
          matching: find.byType(Scrollable),
        ).first,
      );
      await tester.tap(find.text('Play Voice Note'));
      await tester.pump();
      expect(playedPaths, ['/tmp/voice_1.m4a']);

      // Complete remaining required fields -> preview + consent card appears.
      await tester.runAsync(() async {
        await controller.submitTextRequest({'dob': '2002-04-23', 'gender': 'female'});
      });
      await tester.pumpAndSettle();
      expect(controller.showApplicationPreview, isTrue);

      await tester.scrollUntilVisible(
        find.text('Manual Consent Required'),
        200,
        scrollable: find.descendant(
          of: find.byType(ListView),
          matching: find.byType(Scrollable),
        ).first,
      );
      expect(find.text('Manual Consent Required'), findsOneWidget);

      // Consent flow enables readyForReview.
      await tester.runAsync(() async {
        final ok = await controller.submitConsent(confirmed: true);
        expect(ok, isTrue);
      });
      await tester.pumpAndSettle();
      expect(controller.readyForReview, isTrue);
      expect(controller.confirmationId, 'conf-m2');

      controller.dispose();
      service.dispose();
      await tester.runAsync(() async {
        await wsServer.close(force: true);
      });
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(const MethodChannel('actionvani/audio'), null);
    },
  );
}

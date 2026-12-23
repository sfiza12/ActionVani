import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';

void main() {
  test(
    'WorkflowController routes initial request to intent.classify and multi-turn NL answers to user.text.submit',
    () async {
      final events = <String>[];
      final submittedPayloads = <Map<String, dynamic>>[];
      var revision = 0;
      final draft = <String, String>{};

      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final sub = server.listen((req) async {
        final socket = await WebSocketTransformer.upgrade(req);
        socket.listen((raw) {
          final msg = jsonDecode(raw as String) as Map<String, dynamic>;
          final event = msg['event'] as String;
          final rid = msg['request_id'];
          final data = (msg['data'] as Map<String, dynamic>?) ?? const {};
          events.add(event);

          if (event == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': 'sid-s1',
                'request_id': rid,
                'data': {'revision': 0, 'draft_revision': 0},
              }),
            );
          } else if (event == 'intent.classify') {
            socket.add(
              jsonEncode({
                'event': 'intent.classify_result',
                'session_id': 'sid-s1',
                'request_id': rid,
                'data': {
                  'intent': 'scholarship_application',
                  'target_scheme': 'ssp',
                  'is_mock': true,
                  'clarification_required': false,
                },
              }),
            );
          } else if (event == 'user.text.submit') {
            submittedPayloads.add(data);
            revision++;
            if (data['patch'] is Map<String, dynamic>) {
              (data['patch'] as Map<String, dynamic>).forEach((k, v) {
                draft[k] = v.toString();
              });
            } else if (data['text'] is String) {
              final text = (data['text'] as String).toLowerCase();
              if (text.contains('asha r. rao')) {
                draft['name'] = 'Asha R. Rao';
              } else if (text.contains('asha rao')) {
                draft['name'] = 'Asha Rao';
              } else if (text.contains('23 april 2002')) {
                draft['dob'] = '2002-04-23';
              } else if (text.contains('female')) {
                draft['gender'] = 'female';
              }
            }
            socket.add(
              jsonEncode({
                'event': 'user.text.submit_result',
                'session_id': 'sid-s1',
                'request_id': rid,
                'data': {
                  'revision': revision,
                  'draft_revision': revision,
                  'draft_fields': Map<String, dynamic>.from(draft),
                  'clarification_required': false,
                },
              }),
            );
          } else if (event == 'form.navigate') {
            socket.add(
              jsonEncode({
                'event': 'form.navigate_result',
                'session_id': 'sid-s1',
                'request_id': rid,
                'data': {'success': true, 'title': 'Demo Form'},
              }),
            );
          } else if (event == 'form.extract') {
            socket.add(
              jsonEncode({
                'event': 'form.extract_result',
                'session_id': 'sid-s1',
                'request_id': rid,
                'data': {
                  'fields': [
                    {'label': 'Full Name', 'type': 'text', 'required': true},
                    {'label': 'Date of Birth', 'type': 'date', 'required': true},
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
            final pending = missing.isNotEmpty ? missing.first : null;
            final nextQ = switch (pending) {
              'dob' => 'Your full name is saved. What is your date of birth?',
              'gender' =>
                'Your full name and date of birth are saved. What is your gender?',
              _ =>
                'Your full name, date of birth, and gender are saved. Manual consent review is required before submission.',
            };
            socket.add(
              jsonEncode({
                'event': 'form.fill_result',
                'session_id': 'sid-s1',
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
                  'pending_field': pending,
                  'next_question': nextQ,
                  'ready_for_review': false,
                },
              }),
            );
          }
        });
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${server.port}',
      );
      final controller = WorkflowController(sessionService: service);

      // 1. Initial service request -> intent.classify
      await controller.submitNaturalOrStructuredInput(
        'I want to apply for an SSP scholarship',
      );
      expect(events, ['session.start', 'intent.classify']);
      expect(controller.isWorkflowActive, isTrue);
      expect(controller.pendingField, 'name');
      expect(
        controller.messages.last.text,
        contains('What is your full name?'),
      );

      // 2. Natural-language name answer -> user.text.submit (NOT intent.classify)
      await controller.submitNaturalOrStructuredInput('My name is Asha Rao.');
      expect(controller.draftFields['name'], 'Asha Rao');
      expect(controller.pendingField, 'dob');
      expect(
        controller.messages.last.text,
        'Your full name is saved. What is your date of birth?',
      );

      // 3. Natural-language DOB answer
      await controller.submitNaturalOrStructuredInput(
        'I was born on 23 April 2002.',
      );
      expect(controller.draftFields['dob'], '2002-04-23');
      expect(controller.pendingField, 'gender');
      expect(
        controller.messages.last.text,
        'Your full name and date of birth are saved. What is your gender?',
      );

      // 4. Structured key: value correction still works & sensitive text blocked
      await controller.submitNaturalOrStructuredInput(
        'Correction: my name is Asha R. Rao.',
      );
      expect(controller.draftFields['name'], 'Asha R. Rao');
      expect(controller.draftFields['dob'], '2002-04-23');

      // intent.classify must have been called ONLY ONCE across all turns.
      expect(events.where((e) => e == 'intent.classify').length, 1);
      // form.extract & form.navigate must NOT be re-run unnecessarily.
      expect(events.where((e) => e == 'form.navigate').length, 1);
      expect(events.where((e) => e == 'form.extract').length, 1);

      // Sensitive input is still blocked and never echoed.
      await controller.submitNaturalOrStructuredInput('My Aadhaar is 1234 5678 9012');
      for (final m in controller.messages) {
        expect(m.text.contains('1234 5678 9012'), isFalse);
      }

      // Explicit service switch still triggers intent.classify.
      await controller.submitNaturalOrStructuredInput('change service to eshram');
      expect(events.where((e) => e == 'intent.classify').length, 2);

      controller.dispose();
      service.dispose();
      await sub.cancel();
      await server.close(force: true);
    },
  );
}

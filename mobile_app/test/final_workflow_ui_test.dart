import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/overlays/captcha_dialog.dart';

void main() {
  testWidgets('CaptchaDialog renders live base64 PNG image and Refresh button', (
    tester,
  ) async {
    final pngB64 =
        'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=';

    await tester.runAsync(() async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => server.close(force: true));

      server.transform(WebSocketTransformer()).listen((WebSocket socket) {
        socket.listen((dynamic raw) {
          final msg = jsonDecode(raw as String) as Map<String, dynamic>;
          final ev = msg['event'] as String?;
          final rid = msg['request_id'] as String? ?? 'r1';
          if (ev == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.started',
                'session_id': 'sess-ui',
                'request_id': rid,
                'data': {
                  'session_id': 'sess-ui',
                  'status': 'active',
                  'workflow_step': 'idle',
                },
              }),
            );
          } else if (ev == 'preview.confirm_review') {
            socket.add(
              jsonEncode({
                'event': 'preview.confirm_result',
                'session_id': 'sess-ui',
                'request_id': rid,
                'data': {
                  'success': true,
                  'workflow_state': 'WAIT_FOR_MANUAL_CAPTCHA',
                  'captcha_challenge_id': 'cap-123',
                  'captcha_image_base64': pngB64,
                  'portal_message': 'Enter CAPTCHA',
                },
              }),
            );
          }
        });
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${server.port}',
      );
      final controller = WorkflowController(
        sessionService: service,
        requestTimeout: const Duration(seconds: 5),
      );
      controller.setAuthToken('tok-ui');

      await controller.confirmApplicationReview(confirmed: true);

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: CaptchaDialog(controller: controller),
          ),
        ),
      );
      await tester.pump();

      expect(find.text('Refresh CAPTCHA'), findsOneWidget);
      expect(find.text('CAPTCHA image will appear here'), findsNothing);
      controller.dispose();
    });
  });
}

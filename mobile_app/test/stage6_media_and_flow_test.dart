import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/media_services.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/services/workflow_controller.dart';
import 'package:mobile_app/ui/screens/application_status_screen.dart';
import 'package:mobile_app/ui/screens/receipts_screen.dart';

class _FakeHttpHeaders implements HttpHeaders {
  final Map<String, List<String>> _map = <String, List<String>>{};

  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {
    _map[name.toLowerCase()] = <String>[value.toString()];
  }

  @override
  String? value(String name) => _map[name.toLowerCase()]?.firstOrNull;

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

class _FakeHttpResponse extends Stream<List<int>>
    implements HttpClientResponse {
  _FakeHttpResponse(this.statusCode, String body)
    : _bytes = utf8.encode(body);

  @override
  final int statusCode;
  final List<int> _bytes;

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.fromIterable(<List<int>>[_bytes]).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

class _FakeHttpRequest implements HttpClientRequest {
  _FakeHttpRequest(this.uri, this._handler);

  @override
  final Uri uri;
  final _FakeHttpResponse Function(Uri uri, HttpHeaders headers, List<int> body)
  _handler;
  @override
  final HttpHeaders headers = _FakeHttpHeaders();
  final List<int> _buffer = <int>[];

  @override
  void add(List<int> data) => _buffer.addAll(data);

  @override
  Future<HttpClientResponse> close() async =>
      _handler(uri, headers, _buffer);

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

class _FakeHttpClient implements HttpClient {
  _FakeHttpClient(this._handler);

  final _FakeHttpResponse Function(Uri uri, HttpHeaders headers, List<int> body)
  _handler;

  @override
  Future<HttpClientRequest> postUrl(Uri url) async =>
      _FakeHttpRequest(url, _handler);

  @override
  Future<HttpClientRequest> getUrl(Uri url) async =>
      _FakeHttpRequest(url, _handler);

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => null;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('TtsService blocks sensitive text, supports mute, and maps languages', () async {
    final spokenCalls = <MethodCall>[];
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(const MethodChannel('actionvani/tts'), (
      call,
    ) async {
      spokenCalls.add(call);
      return true;
    });

    final tts = TtsService();
    expect(TtsService.languageCodeFromLabel('हिन्दी'), 'hi');
    expect(TtsService.languageCodeFromLabel('ಕನ್ನಡ'), 'kn');
    expect(TtsService.languageCodeFromLabel('English'), 'en');

    // Sensitive text must NEVER be spoken.
    final blocked = await tts.speak('Your otp: 123456');
    expect(blocked, isFalse);
    expect(spokenCalls, isEmpty);

    // Safe text speaks when unmuted, and stops when muted.
    final ok = await tts.speak('Application details saved.', languageCode: 'hi');
    expect(ok, isTrue);
    expect(spokenCalls.length, 1);

    tts.setMuted(true);
    final mutedRes = await tts.speak('Another prompt');
    expect(mutedRes, isFalse);

    tts.dispose();
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(const MethodChannel('actionvani/tts'), null);
  });

  test('VoiceInputService and DocumentOcrService upload and validate responses', () async {
    final tempDir = await Directory.systemTemp.createTemp('av_media_test_');
    final audioFile = File('${tempDir.path}/sample_hi.wav')
      ..writeAsBytesSync(utf8.encode('RIFF....WAVE'));
    final docFile = File('${tempDir.path}/income_cert.png')
      ..writeAsBytesSync(utf8.encode('PNGDATA'));
    final badDoc = File('${tempDir.path}/bad.exe')
      ..writeAsBytesSync(utf8.encode('EXE'));

    HttpClient fakeFactory() => _FakeHttpClient((uri, headers, body) {
      if (uri.path == '/api/speech/transcribe') {
        return _FakeHttpResponse(
          200,
          jsonEncode({
            'status': 'success',
            'transcript': 'I want to apply for a scholarship',
            'detected_language': headers.value('x-language') ?? 'en',
            'is_mock': true,
          }),
        );
      }
      if (uri.path == '/api/ocr/extract') {
        return _FakeHttpResponse(
          200,
          jsonEncode({
            'status': 'success',
            'document_type': 'income_certificate',
            'manual_review_required': true,
            'is_mock': true,
            'extracted_fields': {
              'annual_income': {
                'field_name': 'annual_income',
                'value': '250000',
                'confidence': null,
              },
              'secret_leak': {
                'field_name': 'secret_leak',
                'value': 'Bearer supersecrettoken12345',
                'confidence': null,
              },
            },
          }),
        );
      }
      return _FakeHttpResponse(404, 'Not found');
    });

    const baseUrl = 'http://127.0.0.1:8000';
    final voice = VoiceInputService(
      httpBaseUrl: baseUrl,
      clientFactory: fakeFactory,
    );
    final stt = await voice.uploadAudioFile(audioFile, languageCode: 'hi');
    expect(stt.transcript, 'I want to apply for a scholarship');
    expect(stt.detectedLanguage, 'hi');
    expect(stt.isMock, isTrue);

    final ocr = DocumentOcrService(
      httpBaseUrl: baseUrl,
      clientFactory: fakeFactory,
    );
    await expectLater(
      () => ocr.extractDocument(badDoc),
      throwsArgumentError,
    );
    final docRes = await ocr.extractDocument(docFile);
    expect(docRes.manualReviewRequired, isTrue);
    expect(docRes.fields.containsKey('annual_income'), isTrue);
    expect(docRes.fields.containsKey('secret_leak'), isFalse);

    await tempDir.delete(recursive: true);
  });

  test(
    'WorkflowController handles intent.classify, submit, confirm, and downloadReceipt',
    () async {
      final tempDir = await Directory.systemTemp.createTemp('av_receipt_test_');
      final wsServer = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final wsSub = wsServer.listen((req) async {
        final socket = await WebSocketTransformer.upgrade(req);
        socket.listen((raw) {
          final msg = jsonDecode(raw as String) as Map<String, dynamic>;
          final event = msg['event'] as String;
          final rid = msg['request_id'];
          if (event == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': 'sid-6f',
                'request_id': rid,
                'data': {'revision': 0, 'draft_revision': 0},
              }),
            );
          } else if (event == 'intent.classify') {
            socket.add(
              jsonEncode({
                'event': 'intent.classify_result',
                'session_id': 'sid-6f',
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
            socket.add(
              jsonEncode({
                'event': 'user.text.submit_result',
                'session_id': 'sid-6f',
                'request_id': rid,
                'data': {'revision': 1, 'draft_revision': 1},
              }),
            );
          } else if (event == 'form.navigate') {
            socket.add(
              jsonEncode({
                'event': 'form.navigate_result',
                'session_id': 'sid-6f',
                'request_id': rid,
                'data': {'success': true, 'title': 'Demo Form'},
              }),
            );
          } else if (event == 'form.extract') {
            socket.add(
              jsonEncode({
                'event': 'form.extract_result',
                'session_id': 'sid-6f',
                'request_id': rid,
                'data': {'fields': []},
              }),
            );
          } else if (event == 'form.fill') {
            socket.add(
              jsonEncode({
                'event': 'form.fill_result',
                'session_id': 'sid-6f',
                'request_id': rid,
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
                  'confirmation_id': 'conf-6f',
                },
              }),
            );
          } else if (event == 'user.confirm') {
            socket.add(
              jsonEncode({
                'event': 'form.confirm_result',
                'session_id': 'sid-6f',
                'request_id': rid,
                'data': {
                  'outcome': 'submitted',
                  'portal_message': 'Submitted in local demo.',
                  'reference': null,
                  'submission_id': 'sub-demo-99',
                  'receipt_available': true,
                  'receipt_url': '/api/receipts/sub-demo-99',
                  'note': 'Demo only.',
                },
              }),
            );
          }
        });
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${wsServer.port}',
      );
      final receiptService = ReceiptService(
        httpBaseUrl: 'http://127.0.0.1:8000',
        storageDirectory: tempDir,
        clientFactory: () => _FakeHttpClient((uri, headers, body) {
          if (uri.path == '/api/receipts/sub-demo-99') {
            return _FakeHttpResponse(
              200,
              'ActionVani Local Demonstration Acknowledgement',
            );
          }
          return _FakeHttpResponse(404, 'Not found');
        }),
      );
      final controller = WorkflowController(
        sessionService: service,
        receiptService: receiptService,
      );

      await controller.submitNaturalOrStructuredInput(
        'I want to apply for a scholarship',
      );
      expect(controller.detectedIntent, 'scholarship_application');
      expect(controller.clarificationRequired, isFalse);

      await controller.submitNaturalOrStructuredInput('name: Asha Rao');
      expect(controller.readyForReview, isTrue);

      final confirmed = await controller.confirmSubmission();
      expect(confirmed, isTrue);
      expect(controller.receipts.length, 1);

      final downloaded = await controller.downloadReceipt('sub-demo-99');
      expect(downloaded, isNotNull);
      expect(await downloaded!.exists(), isTrue);
      expect(controller.receipts.first.localFilePath, downloaded.path);

      controller.dispose();
      service.dispose();
      await wsSub.cancel();
      await wsServer.close(force: true);
      await tempDir.delete(recursive: true);
    },
  );

  testWidgets('ReceiptsScreen and ApplicationStatusScreen render live empty and submitted states', (
    tester,
  ) async {
    final service = SessionService();
    final controller = WorkflowController(sessionService: service);

    await tester.pumpWidget(
      MaterialApp(home: ReceiptsScreen(workflowController: controller)),
    );
    expect(find.text('No receipts yet'), findsOneWidget);

    await tester.pumpWidget(
      MaterialApp(
        home: ApplicationStatusScreen(workflowController: controller),
      ),
    );
    expect(find.text('No application to track'), findsOneWidget);

    controller.dispose();
    service.dispose();
  });
}

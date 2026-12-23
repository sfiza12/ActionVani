import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/websocket/websocket_message.dart';

void main() {
  group('WebSocketMessage Tests', () {
    test('Valid message should encode into JSON correctly', () {
      final message = WebSocketMessage(
        event: 'session.start',
        sessionId: 'session_001',
        requestId: 'request_001',
        data: {'message': 'Hello ActionVani'},
      );

      expect(message.toJson(), {
        'event': 'session.start',
        'session_id': 'session_001',
        'request_id': 'request_001',
        'data': {'message': 'Hello ActionVani'},
      });
    });

    test('Valid JSON should decode correctly', () {
      const jsonMessage = '''
      {
        "event": "assistant.prompt",
        "session_id": "session_001",
        "request_id": "request_002",
        "data": {
          "message": "Please enter your district"
        }
      }
      ''';

      final message = WebSocketMessage.decode(jsonMessage);

      expect(message.event, 'assistant.prompt');
      expect(message.sessionId, 'session_001');
      expect(message.requestId, 'request_002');
      expect(
        message.data['message'],
        'Please enter your district',
      );
    });

    test('Malformed JSON should be rejected', () {
      expect(
        () => WebSocketMessage.decode(
          '{"event": "session.start", "session_id": ',
        ),
        throwsA(isA<FormatException>()),
      );
    });

    test('Non-object JSON values should be rejected', () {
      for (final raw in ['[]', '"hello"', '123', 'null', 'true']) {
        expect(
          () => WebSocketMessage.decode(raw),
          throwsA(isA<FormatException>()),
          reason: 'Expected rejection for JSON value: $raw',
        );
      }
    });

    test('Missing fields should be rejected', () {
      expect(
        () => WebSocketMessage.fromJson({
          'event': 'session.start',
          'session_id': 'session_001',
        }),
        throwsA(isA<FormatException>()),
      );
    });

    test('Additional fields should be rejected', () {
      expect(
        () => WebSocketMessage.fromJson({
          'event': 'session.start',
          'session_id': 'session_001',
          'request_id': 'request_001',
          'data': {},
          'extra_field': 'unexpected',
        }),
        throwsA(isA<FormatException>()),
      );
    });

    test('Incorrect identifier field types should be rejected', () {
      final invalidMessages = <Map<String, dynamic>>[
        {
          'event': 123,
          'session_id': 'session_001',
          'request_id': 'request_001',
          'data': {},
        },
        {
          'event': 'session.start',
          'session_id': 123,
          'request_id': 'request_001',
          'data': {},
        },
        {
          'event': 'session.start',
          'session_id': 'session_001',
          'request_id': false,
          'data': {},
        },
      ];

      for (final json in invalidMessages) {
        expect(
          () => WebSocketMessage.fromJson(json),
          throwsA(isA<FormatException>()),
        );
      }
    });

    test('Empty event, session ID, and request ID should be rejected',
        () {
      for (final key in ['event', 'session_id', 'request_id']) {
        final json = <String, dynamic>{
          'event': 'session.start',
          'session_id': 'session_001',
          'request_id': 'request_001',
          'data': {},
        };
        json[key] = '   ';

        expect(
          () => WebSocketMessage.fromJson(json),
          throwsA(isA<FormatException>()),
          reason: '$key must not be blank',
        );
      }
    });

    test('Unknown event names are preserved for caller handling', () {
      final message = WebSocketMessage.decode('''
        {
          "event": "future.event",
          "session_id": "session_001",
          "request_id": "request_001",
          "data": {}
        }
      ''');

      expect(message.event, 'future.event');
    });

    test('Data may be null when the envelope includes the data field', () {
      final message = WebSocketMessage.decode('''
        {
          "event": "error",
          "session_id": "session_001",
          "request_id": "request_001",
          "data": null
        }
      ''');

      expect(message.data, isNull);
    });
  });
}


import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/config/app_config.dart';

void main() {
  group('AppConfig', () {
    test('uses the configured backend host', () {
      expect(AppConfig.backendHost, '10.0.2.2');
    });

    test('uses the configured backend port', () {
      expect(AppConfig.backendPort, 8000);
    });

    test('uses the correct WebSocket endpoint path', () {
      expect(AppConfig.websocketPath, '/ws/session');
    });

    test('generates the correct WebSocket URL', () {
      expect(
        AppConfig.websocketUrl,
        'ws://10.0.2.2:8000/ws/session',
      );
    });

    test('generates a valid WebSocket URI', () {
      final uri = Uri.parse(AppConfig.websocketUrl);

      expect(uri.scheme, 'ws');
      expect(uri.host, AppConfig.backendHost);
      expect(uri.port, AppConfig.backendPort);
      expect(uri.path, AppConfig.websocketPath);
    });
  });
}

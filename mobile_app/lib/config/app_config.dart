
class AppConfig {
  AppConfig._();

  // Backend configuration
  static const String backendHost = '10.0.2.2';
  static const int backendPort = 8000;

  // WebSocket endpoint
  static const String websocketPath = '/ws/session';

  static const String websocketUrl =
      'ws://$backendHost:$backendPort$websocketPath';
}

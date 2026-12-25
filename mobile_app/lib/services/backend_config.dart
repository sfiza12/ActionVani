import 'package:flutter/foundation.dart';

import 'security/credential_vault.dart';

const String kBackendUrlVaultKey = 'actionvani.backend_websocket_url';

/// Runtime-configurable connection target for the ActionVani backend.
///
/// Uses `--dart-define=ACTIONVANI_BACKEND_URL=...` as the development default
/// and persists non-sensitive user overrides via [CredentialVault].
class BackendConfig {
  const BackendConfig._();

  static const String defaultWebsocketUrl = String.fromEnvironment(
    'ACTIONVANI_BACKEND_URL',
    defaultValue: 'ws://10.0.2.2:8000/ws/session',
  );

  static const bool _explicitPlaintextEnv = bool.fromEnvironment(
    'ACTIONVANI_ALLOW_PLAINTEXT_DEV',
    defaultValue: false,
  );

  static String? _overrideWebsocketUrl;

  static final ValueNotifier<String> notifier = ValueNotifier<String>(
    defaultWebsocketUrl,
  );

  /// Plaintext ws:// and http:// are allowed only in debug builds or when
  /// explicitly enabled via ACTIONVANI_ALLOW_PLAINTEXT_DEV=true.
  static bool get allowPlaintextLocalDev => kDebugMode || _explicitPlaintextEnv;

  static String get websocketUrl => _overrideWebsocketUrl ?? defaultWebsocketUrl;

  /// Derives the HTTP base URL (e.g. `http://10.36.227.245:8000`) from [websocketUrl].
  static String get httpBaseUrl {
    final uri = Uri.parse(websocketUrl);
    final scheme = uri.scheme == 'wss' ? 'https' : 'http';
    final portPart = uri.hasPort ? ':${uri.port}' : '';
    return '$scheme://${uri.host}$portPart';
  }

  static String get currentHost {
    final uri = Uri.tryParse(websocketUrl);
    return uri?.host ?? '';
  }

  static int get currentPort {
    final uri = Uri.tryParse(websocketUrl);
    if (uri != null && uri.hasPort) return uri.port;
    return uri?.scheme == 'wss' ? 443 : 8000;
  }

  static String get currentOrigin {
    final uri = Uri.parse(websocketUrl);
    final portPart = uri.hasPort ? ':${uri.port}' : '';
    return '${uri.scheme}://${uri.host}$portPart';
  }

  /// Validates and normalizes a user-supplied IP/hostname or full URL into a
  /// WebSocket `/ws/session` URI. Throws [FormatException] on invalid input.
  static Uri buildEndpointUri({
    required String hostOrUrl,
    int port = 8000,
  }) {
    final raw = hostOrUrl.trim();
    if (raw.isEmpty) {
      throw const FormatException('Please enter a backend IP address or URL.');
    }
    if (raw.contains('@')) {
      throw const FormatException('Backend address must not contain credentials.');
    }
    if (port < 1 || port > 65535) {
      throw const FormatException('Port must be between 1 and 65535.');
    }

    final hasScheme = raw.contains('://');
    final parsed = Uri.tryParse(hasScheme ? raw : 'ws://$raw:$port/ws/session');
    if (parsed == null || parsed.host.isEmpty) {
      throw const FormatException('Enter a valid IP address, hostname, or URL.');
    }

    String wsScheme;
    switch (parsed.scheme.toLowerCase()) {
      case 'ws':
      case 'http':
        wsScheme = 'ws';
        break;
      case 'wss':
      case 'https':
        wsScheme = 'wss';
        break;
      default:
        throw const FormatException(
          'Unsupported scheme. Use ws://, wss://, http://, or https://.',
        );
    }

    if (wsScheme == 'ws' && !allowPlaintextLocalDev) {
      throw const FormatException(
        'Plaintext ws:// connections are disabled outside local development.',
      );
    }

    if (parsed.userInfo.isNotEmpty) {
      throw const FormatException('Backend address must not contain credentials.');
    }

    final effectivePort = parsed.hasPort ? parsed.port : port;
    if (effectivePort < 1 || effectivePort > 65535) {
      throw const FormatException('Port must be between 1 and 65535.');
    }

    final cleanPath = parsed.path.trim();
    final wsPath = (cleanPath.isEmpty || cleanPath == '/') ? '/ws/session' : cleanPath;

    return Uri(
      scheme: wsScheme,
      host: parsed.host,
      port: effectivePort,
      path: wsPath,
    );
  }

  /// Loads any previously saved backend URL from [vault].
  static Future<void> loadSavedUrl(CredentialVault? vault) async {
    if (vault == null) return;
    try {
      final saved = await vault.readCredential(key: kBackendUrlVaultKey);
      if (saved == null || saved.trim().isEmpty) return;
      final normalized = buildEndpointUri(hostOrUrl: saved).toString();
      _overrideWebsocketUrl = normalized;
      notifier.value = normalized;
    } catch (_) {
      // Fall back safely to defaultWebsocketUrl if stored value is invalid.
    }
  }

  /// Validates, applies in memory, and persists [hostOrUrl] (with [port]).
  static Future<String> saveEndpoint(
    CredentialVault? vault, {
    required String hostOrUrl,
    int port = 8000,
  }) async {
    final uri = buildEndpointUri(hostOrUrl: hostOrUrl, port: port);
    final normalized = uri.toString();
    _overrideWebsocketUrl = normalized;
    notifier.value = normalized;
    if (vault != null) {
      await vault.saveCredential(key: kBackendUrlVaultKey, value: normalized);
    }
    return normalized;
  }

  /// Clears any runtime override in memory (and optionally in [vault]).
  static Future<void> resetToDefault([CredentialVault? vault]) async {
    _overrideWebsocketUrl = null;
    notifier.value = defaultWebsocketUrl;
    if (vault != null) {
      await vault.deleteCredential(key: kBackendUrlVaultKey);
    }
  }
}

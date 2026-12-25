import 'package:flutter/material.dart';

import '../../main.dart';
import '../../services/backend_config.dart';
import '../../services/security/credential_vault.dart';
import '../../services/session_service.dart';

/// Reusable Backend Connection card for configuring the runtime server host/port,
/// testing HTTP `/health`, and reconnecting the WebSocket session.
class BackendConnectionCard extends StatefulWidget {
  const BackendConnectionCard({
    super.key,
    this.sessionService,
    this.credentialVault,
    this.isAuthenticated = false,
    this.onOriginChangedRequireReauth,
  });

  final SessionService? sessionService;
  final CredentialVault? credentialVault;
  final bool isAuthenticated;
  final Future<void> Function()? onOriginChangedRequireReauth;

  @override
  State<BackendConnectionCard> createState() => _BackendConnectionCardState();
}

class _BackendConnectionCardState extends State<BackendConnectionCard> {
  static const Color _navy = Color(0xFF34495E);
  static const Color _ink = Color(0xFF1F2A37);
  static const Color _muted = Color(0xFF6B7280);
  static const Color _border = Color(0xFFD5DEE4);

  late final TextEditingController _hostController;
  late final TextEditingController _portController;

  bool _busy = false;
  String? _statusMessage;
  bool _statusIsError = false;
  BackendConnectionPhase? _probePhase;

  @override
  void initState() {
    super.initState();
    _hostController = TextEditingController(text: BackendConfig.currentHost);
    _portController = TextEditingController(
      text: BackendConfig.currentPort.toString(),
    );
    widget.sessionService?.addListener(_onServiceChanged);
  }

  @override
  void didUpdateWidget(covariant BackendConnectionCard oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.sessionService != widget.sessionService) {
      oldWidget.sessionService?.removeListener(_onServiceChanged);
      widget.sessionService?.addListener(_onServiceChanged);
    }
  }

  @override
  void dispose() {
    widget.sessionService?.removeListener(_onServiceChanged);
    _hostController.dispose();
    _portController.dispose();
    super.dispose();
  }

  void _onServiceChanged() {
    if (mounted) {
      setState(() {});
    }
  }

  Uri? _parseDraftUri() {
    try {
      final portText = _portController.text.trim();
      final port = portText.isEmpty ? 8000 : int.parse(portText);
      return BackendConfig.buildEndpointUri(
        hostOrUrl: _hostController.text,
        port: port,
      );
    } on FormatException catch (exc) {
      setState(() {
        _statusIsError = true;
        _statusMessage = exc.message;
      });
      return null;
    } catch (_) {
      setState(() {
        _statusIsError = true;
        _statusMessage = 'Enter a valid host/IP and numeric port (1-65535).';
      });
      return null;
    }
  }

  Future<void> _testConnection() async {
    final uri = _parseDraftUri();
    if (uri == null || _busy) return;

    setState(() {
      _busy = true;
      _statusMessage = null;
      _statusIsError = false;
    });

    final httpScheme = uri.scheme == 'wss' ? 'https' : 'http';
    final httpBase = '$httpScheme://${uri.host}:${uri.port}';
    final probe = await SessionService.testHttpConnection(httpBaseUrl: httpBase);

    if (!mounted) return;
    setState(() {
      _busy = false;
      _probePhase = probe.phase;
      _statusIsError = !probe.ok;
      _statusMessage = probe.message;
    });
  }

  Future<void> _saveAndConnect() async {
    final uri = _parseDraftUri();
    if (uri == null || _busy) return;

    final newOrigin = '${uri.scheme}://${uri.host}:${uri.port}';
    final originChanged = newOrigin != BackendConfig.currentOrigin;

    if (originChanged && widget.isAuthenticated) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('Switch backend server?'),
          content: Text(
            'Switching to $newOrigin will close your active session and require signing in again on the new backend.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(ctx, false),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () => Navigator.pop(ctx, true),
              child: const Text('Switch & Sign In'),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
    }

    setState(() {
      _busy = true;
      _statusMessage = null;
      _statusIsError = false;
    });

    try {
      final vault =
          widget.credentialVault ?? ActionVaniSessionScope.maybeCredentialVaultOf(context);
      final savedUrl = await BackendConfig.saveEndpoint(
        vault,
        hostOrUrl: uri.toString(),
        port: uri.port,
      );

      if (originChanged &&
          widget.isAuthenticated &&
          widget.onOriginChangedRequireReauth != null) {
        await widget.sessionService?.disconnect();
        await widget.onOriginChangedRequireReauth!();
        return;
      }

      if (widget.sessionService != null) {
        final ok = await widget.sessionService!.updateBackendUrlAndReconnect(
          savedUrl,
        );
        if (!mounted) return;
        setState(() {
          _busy = false;
          _probePhase = widget.sessionService!.connectionPhase;
          _statusIsError = !ok;
          _statusMessage = ok
              ? 'Session established with ${uri.host}:${uri.port}.'
              : (widget.sessionService!.error ??
                    'Backend unreachable at ${uri.host}:${uri.port}.');
        });
      } else {
        final httpScheme = uri.scheme == 'wss' ? 'https' : 'http';
        final probe = await SessionService.testHttpConnection(
          httpBaseUrl: '$httpScheme://${uri.host}:${uri.port}',
        );
        if (!mounted) return;
        setState(() {
          _busy = false;
          _probePhase = probe.phase;
          _statusIsError = !probe.ok;
          _statusMessage = probe.ok
              ? 'Saved ${uri.host}:${uri.port}. ${probe.message}'
              : 'Saved ${uri.host}:${uri.port}, but ${probe.message}';
        });
      }
    } on FormatException catch (exc) {
      if (!mounted) return;
      setState(() {
        _busy = false;
        _statusIsError = true;
        _statusMessage = exc.message;
      });
    }
  }

  Future<void> _reconnect() async {
    final service = widget.sessionService;
    if (service == null || _busy) return;
    setState(() {
      _busy = true;
      _statusMessage = null;
      _statusIsError = false;
    });
    final ok = await service.reconnect();
    if (!mounted) return;
    setState(() {
      _busy = false;
      _probePhase = service.connectionPhase;
      _statusIsError = !ok;
      _statusMessage = ok
          ? 'Session established.'
          : (service.error ?? service.connectionStatusLabel);
    });
  }

  @override
  Widget build(BuildContext context) {
    final service = widget.sessionService;
    final phase = service != null &&
            service.connectionPhase != BackendConnectionPhase.disconnected
        ? service.connectionPhase
        : (_probePhase ?? BackendConnectionPhase.disconnected);

    final statusLabel = switch (phase) {
      BackendConnectionPhase.disconnected => 'Disconnected',
      BackendConnectionPhase.unreachable => 'Backend unreachable',
      BackendConnectionPhase.httpReachable => 'HTTP connection successful',
      BackendConnectionPhase.wsConnecting => 'WebSocket connecting',
      BackendConnectionPhase.wsConnected => 'WebSocket connected',
      BackendConnectionPhase.sessionEstablished => 'Session established',
      BackendConnectionPhase.authFailed => 'Authentication failed',
      BackendConnectionPhase.connectionLost => 'Connection lost',
    };

    final isHealthy = phase == BackendConnectionPhase.sessionEstablished ||
        phase == BackendConnectionPhase.httpReachable ||
        phase == BackendConnectionPhase.wsConnected;

    return Card(
      color: Colors.white,
      elevation: 0,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(18),
        side: const BorderSide(color: _border),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Icon(Icons.dns_outlined, color: _navy, size: 20),
                const SizedBox(width: 8),
                const Expanded(
                  child: Text(
                    'Backend Connection',
                    style: TextStyle(
                      color: _ink,
                      fontSize: 15,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 4,
                  ),
                  decoration: BoxDecoration(
                    color: isHealthy
                        ? const Color(0xFFEAF6EE)
                        : const Color(0xFFF3F6F8),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(
                    statusLabel,
                    key: const Key('backend-connection-status'),
                    style: TextStyle(
                      color: isHealthy ? const Color(0xFF1E7E34) : _navy,
                      fontSize: 11,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 12),
            Row(
              children: [
                Expanded(
                  flex: 3,
                  child: TextField(
                    key: const Key('backend-host-input'),
                    controller: _hostController,
                    enabled: !_busy,
                    decoration: const InputDecoration(
                      labelText: 'Backend IP or URL',
                      hintText: '10.36.227.245',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  flex: 1,
                  child: TextField(
                    key: const Key('backend-port-input'),
                    controller: _portController,
                    enabled: !_busy,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(
                      labelText: 'Port',
                      hintText: '8000',
                      border: OutlineInputBorder(),
                      isDense: true,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              'Active: ${BackendConfig.websocketUrl}',
              style: const TextStyle(color: _muted, fontSize: 12),
            ),
            if (_statusMessage != null) ...[
              const SizedBox(height: 8),
              Text(
                _statusMessage!,
                key: const Key('backend-connection-message'),
                style: TextStyle(
                  color: _statusIsError
                      ? const Color(0xFFB42318)
                      : const Color(0xFF1E7E34),
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ],
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton(
                  key: const Key('backend-test-btn'),
                  onPressed: _busy ? null : _testConnection,
                  child: const Text('Test Connection'),
                ),
                ElevatedButton(
                  key: const Key('backend-save-connect-btn'),
                  onPressed: _busy ? null : _saveAndConnect,
                  child: const Text('Save and Connect'),
                ),
                if (service != null)
                  TextButton(
                    key: const Key('backend-reconnect-btn'),
                    onPressed: _busy ? null : _reconnect,
                    child: const Text('Reconnect'),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

import 'package:flutter/material.dart';

import '../../services/session_service.dart';

class BackendTestPanel extends StatefulWidget {
  const BackendTestPanel({super.key, required this.service});

  final SessionService service;

  @override
  State<BackendTestPanel> createState() => _BackendTestPanelState();
}

class _BackendTestPanelState extends State<BackendTestPanel> {
  final _controller = TextEditingController();
  String? _reply;
  String? _error;
  bool _sending = false;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _send() async {
    final submittedText = _controller.text.trim();
    setState(() {
      _sending = true;
      _error = null;
      _reply = null;
    });
    try {
      final result = await widget.service.sendTestMessage(submittedText);
      if (mounted) {
        setState(() {
          _controller.clear();
          _reply = result.message;
        });
      }
    } catch (error) {
      if (mounted) {
        setState(() {
          final message = error.toString();
          if (message.contains('Sensitive information cannot be sent')) {
            _controller.clear();
          }
          _error = message.replaceFirst('Bad state: ', '');
        });
      }
    } finally {
      if (mounted) {
        setState(() => _sending = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return AnimatedBuilder(
      animation: widget.service,
      builder: (context, _) {
        final state = widget.service.state;
        final connected =
            state == SessionConnectionState.connected ||
            state == SessionConnectionState.sending;
        final status = switch (state) {
          SessionConnectionState.disconnected => 'Disconnected',
          SessionConnectionState.connecting => 'Connecting…',
          SessionConnectionState.connected => 'Connected',
          SessionConnectionState.sending => 'Waiting for backend…',
          SessionConnectionState.error => 'Connection failed',
        };
        return Container(
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: const Color(0xFFD8DEE3)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'BACKEND CONNECTIVITY TEST',
                style: TextStyle(
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 1.1,
                  color: Color(0xFF34495E),
                ),
              ),
              const SizedBox(height: 8),
              Text('Status: $status', key: const Key('backend-status')),
              if (widget.service.error case final error?)
                Text(error, style: const TextStyle(color: Colors.red)),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton(
                      onPressed:
                          state == SessionConnectionState.connecting ||
                              connected
                          ? null
                          : () async {
                              try {
                                await widget.service.connect();
                              } catch (_) {
                                /* Shown in status. */
                              }
                            },
                      child: Text(
                        connected ? 'Connected' : 'Connect / reconnect',
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  if (connected)
                    IconButton(
                      tooltip: 'Disconnect',
                      onPressed: widget.service.disconnect,
                      icon: const Icon(Icons.link_off),
                    ),
                ],
              ),
              TextField(
                key: const Key('backend-test-input'),
                controller: _controller,
                enabled: connected && !_sending,
                onChanged: (_) => setState(() {}),
                decoration: const InputDecoration(
                  labelText: 'Non-sensitive test message',
                ),
              ),
              const SizedBox(height: 8),
              SizedBox(
                width: double.infinity,
                child: FilledButton(
                  key: const Key('backend-send'),
                  onPressed:
                      connected &&
                          !_sending &&
                          _controller.text.trim().isNotEmpty
                      ? _send
                      : null,
                  child: Text(_sending ? 'Sending…' : 'Send test message'),
                ),
              ),
              if (_reply != null) ...[
                const SizedBox(height: 8),
                Text(
                  'Backend acknowledgment: $_reply',
                  key: const Key('backend-reply'),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 8),
                Text(
                  _error!,
                  style: const TextStyle(color: Colors.red),
                  key: const Key('backend-send-error'),
                ),
              ],
              const SizedBox(height: 6),
              const Text(
                'Connectivity check only. No AI, OCR, or portal action is performed.',
                style: TextStyle(fontSize: 12, color: Color(0xFF5F6B7A)),
              ),
            ],
          ),
        );
      },
    );
  }
}

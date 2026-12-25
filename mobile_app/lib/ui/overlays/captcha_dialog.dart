import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../../services/workflow_controller.dart';

Future<String?> showActionVaniCaptchaDialog(
  BuildContext context, {
  WorkflowController? controller,
}) {
  return showDialog<String>(
    context: context,
    barrierDismissible: false,
    builder: (context) => CaptchaDialog(controller: controller),
  );
}

class CaptchaDialog extends StatefulWidget {
  const CaptchaDialog({super.key, this.controller});

  final WorkflowController? controller;

  @override
  State<CaptchaDialog> createState() => _CaptchaDialogState();
}

class _CaptchaDialogState extends State<CaptchaDialog> {
  final TextEditingController _captchaController = TextEditingController();
  bool _submitting = false;

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);

  Uint8List? _decodeCaptchaBytes(String? rawB64) {
    if (rawB64 == null || rawB64.trim().isEmpty) return null;
    try {
      return base64Decode(rawB64.trim());
    } catch (_) {
      return null;
    }
  }

  Future<void> _confirmCaptcha() async {
    final answer = _captchaController.text.trim();
    if (answer.isEmpty) return;

    final ctrl = widget.controller;
    if (ctrl == null) {
      _captchaController.clear();
      Navigator.of(context).pop(answer);
      return;
    }

    setState(() => _submitting = true);
    final ok = await ctrl.verifyManualCaptcha(answer);
    if (!mounted) return;
    setState(() => _submitting = false);
    if (ok) {
      _captchaController.clear();
      Navigator.of(context).pop(answer);
    } else {
      _captchaController.clear();
    }
  }

  Future<void> _refreshCaptcha() async {
    final ctrl = widget.controller;
    if (ctrl == null || _submitting) return;
    _captchaController.clear();
    setState(() => _submitting = true);
    await ctrl.refreshCaptcha();
    if (mounted) {
      setState(() => _submitting = false);
    }
  }

  void _cancelCaptcha() {
    _captchaController.clear();
    Navigator.of(context).pop();
  }

  @override
  void dispose() {
    _captchaController.clear();
    _captchaController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ctrl = widget.controller;
    if (ctrl == null) {
      return _buildDialog(context, null, null, false);
    }
    return AnimatedBuilder(
      animation: ctrl,
      builder: (context, _) => _buildDialog(
        context,
        _decodeCaptchaBytes(ctrl.captchaImageBase64),
        ctrl.captchaError,
        ctrl.isBusy || _submitting,
      ),
    );
  }

  Widget _buildDialog(
    BuildContext context,
    Uint8List? imageBytes,
    String? errorMsg,
    bool busy,
  ) {
    return AlertDialog(
      backgroundColor: Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
      title: const Row(
        children: [
          Icon(Icons.verified_user_outlined, color: navy),
          SizedBox(width: 10),
          Expanded(
            child: Text(
              'CAPTCHA Verification',
              style: TextStyle(
                color: navy,
                fontSize: 19,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Enter the verification code shown below from the portal.',
              style: TextStyle(
                color: Color(0xFF5F6B7A),
                fontSize: 14,
                height: 1.5,
              ),
            ),
            const SizedBox(height: 16),
            Container(
              width: double.infinity,
              height: 96,
              decoration: BoxDecoration(
                color: const Color(0xFFEFF2F2),
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: const Color(0xFFD8DEE3)),
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(14),
                child: imageBytes != null
                    ? Center(
                        child: Image.memory(
                          imageBytes,
                          fit: BoxFit.contain,
                          gaplessPlayback: true,
                        ),
                      )
                    : const Center(
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(Icons.image_outlined, size: 30, color: dustyBlue),
                            SizedBox(height: 6),
                            Text(
                              'Loading portal CAPTCHA...',
                              style: TextStyle(color: Color(0xFF5F6B7A), fontSize: 12),
                            ),
                          ],
                        ),
                      ),
              ),
            ),
            if (widget.controller != null) ...[
              const SizedBox(height: 8),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  onPressed: busy ? null : _refreshCaptcha,
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  label: const Text('Refresh CAPTCHA'),
                ),
              ),
            ],
            if (errorMsg != null && errorMsg.isNotEmpty) ...[
              const SizedBox(height: 6),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: const Color(0xFFFCECEC),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: const Color(0xFFE5A9A9)),
                ),
                child: Text(
                  errorMsg,
                  style: const TextStyle(color: Color(0xFF8C2D2D), fontSize: 12),
                ),
              ),
            ],
            const SizedBox(height: 12),
            const Text(
              'Enter the characters shown in the image',
              style: TextStyle(
                color: navy,
                fontWeight: FontWeight.w600,
                fontSize: 14,
              ),
            ),
            const SizedBox(height: 10),
            TextField(
              controller: _captchaController,
              enabled: !busy,
              textCapitalization: TextCapitalization.characters,
              decoration: InputDecoration(
                hintText: 'Type CAPTCHA code',
                filled: true,
                fillColor: const Color(0xFFF6F7F7),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
              onSubmitted: (_) => busy ? null : _confirmCaptcha(),
            ),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: busy ? null : _cancelCaptcha,
          child: const Text('Cancel', style: TextStyle(color: dustyBlue)),
        ),
        ElevatedButton(
          onPressed: busy ? null : _confirmCaptcha,
          style: ElevatedButton.styleFrom(
            backgroundColor: navy,
            foregroundColor: Colors.white,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
            ),
          ),
          child: busy
              ? const SizedBox(
                  width: 16,
                  height: 16,
                  child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                )
              : const Text('Verify'),
        ),
      ],
    );
  }
}

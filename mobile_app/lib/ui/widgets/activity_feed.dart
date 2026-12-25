import 'package:flutter/material.dart';

import '../../services/workflow_controller.dart';

/// Displays real-time backend operation progress without exposing Playwright
/// internals or fabricating completion states.
class ActivityFeed extends StatelessWidget {
  const ActivityFeed({
    super.key,
    required this.steps,
    this.progress,
  });

  final List<ActivityStep> steps;
  final AutomationProgress? progress;

  static const Color _navy = Color(0xFF34495E);
  static const Color _muted = Color(0xFF5F6B7A);
  static const Color _border = Color(0xFFD8DEE3);

  @override
  Widget build(BuildContext context) {
    if (steps.isEmpty) {
      return const SizedBox.shrink();
    }

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: _border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.sync_alt_rounded, color: _navy, size: 18),
              SizedBox(width: 8),
              Text(
                'LIVE WORKFLOW ACTIVITY',
                style: TextStyle(
                  color: _navy,
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 1.0,
                ),
              ),
            ],
          ),
          const SizedBox(height: 12),
          if (progress != null) ...[
            Wrap(
              spacing: 8,
              runSpacing: 6,
              children: [
                _countChip('Discovered', progress!.fieldsDiscovered),
                _countChip('Mapped', progress!.mappingsAccepted),
                _countChip('Filled', progress!.fieldsFilled),
                _countChip('Docs', progress!.documentsUploaded),
              ],
            ),
            const SizedBox(height: 10),
          ],
          ...steps.map(_buildRow),
        ],
      ),
    );
  }

  Widget _countChip(String label, int count) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: const Color(0xFFEFF2F2),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Text(
        '$label: $count',
        style: const TextStyle(
          fontSize: 11,
          fontWeight: FontWeight.w600,
          color: _navy,
        ),
      ),
    );
  }

  Widget _buildRow(ActivityStep step) {
    final Widget leading = switch (step.status) {
      ActivityStepStatus.pending => const Icon(
        Icons.radio_button_unchecked_rounded,
        size: 18,
        color: Color(0xFF9AA5B1),
      ),
      ActivityStepStatus.inProgress => const SizedBox(
        width: 18,
        height: 18,
        child: CircularProgressIndicator(strokeWidth: 2),
      ),
      ActivityStepStatus.completed => const Icon(
        Icons.check_circle_rounded,
        size: 18,
        color: Color(0xFF2E7D32),
      ),
      ActivityStepStatus.failed => const Icon(
        Icons.error_rounded,
        size: 18,
        color: Color(0xFFD94B3D),
      ),
    };

    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Padding(padding: const EdgeInsets.only(top: 1), child: leading),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  step.description,
                  style: TextStyle(
                    color: step.status == ActivityStepStatus.pending
                        ? _muted
                        : _navy,
                    fontSize: 14,
                    fontWeight: step.status == ActivityStepStatus.inProgress
                        ? FontWeight.w700
                        : FontWeight.w500,
                  ),
                ),
                if (step.errorMessage case final err?) ...[
                  const SizedBox(height: 3),
                  Text(
                    err,
                    style: const TextStyle(
                      color: Color(0xFFD94B3D),
                      fontSize: 12,
                    ),
                  ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

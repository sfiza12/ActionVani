import 'package:flutter/material.dart';

import '../../services/workflow_controller.dart';
import '../state/application_draft.dart';

class ApplicationReviewScreen extends StatefulWidget {
  const ApplicationReviewScreen({super.key, this.workflowController});

  final WorkflowController? workflowController;

  @override
  State<ApplicationReviewScreen> createState() =>
      _ApplicationReviewScreenState();
}

class _ApplicationReviewScreenState extends State<ApplicationReviewScreen> {
  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);
  static const Color secondaryText = Color(0xFF5F6B7A);

  final ApplicationDraft draft = ApplicationDraft.instance;

  Map<String, String> get applicationDetails =>
      widget.workflowController?.draftFields ?? draft.details;

  void _showMessage(String message) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), behavior: SnackBarBehavior.floating),
    );
  }

  Future<void> _editDetail(String label, String currentValue) async {
    final updatedValue = await showDialog<String>(
      context: context,
      builder: (_) => _EditDetailDialog(
        label: label,
        initialValue: currentValue,
      ),
    );

    if (updatedValue != null && mounted) {
      final controller = widget.workflowController;
      if (controller != null) {
        await controller.submitFieldCorrection(label, updatedValue);
        if (mounted) {
          _showMessage('$label updated and re-checked.');
        }
      } else {
        setState(() {
          draft.updateDetail(label, updatedValue);
        });
        _showMessage('$label updated successfully.');
      }
    }
  }

  Future<void> _confirmApplication() async {
    final wf = widget.workflowController;
    if (wf != null && (!wf.readyForReview || wf.confirmationId == null)) {
      _showMessage(
        'Please complete any remaining required fields before confirming.',
      );
      return;
    }

    final approved = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Confirm Application?'),
        content: const Text(
          'Please make sure all the information is correct. '
          'Do you want to proceed?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Go Back'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: navy,
              foregroundColor: Colors.white,
            ),
            child: const Text('Confirm'),
          ),
        ],
      ),
    );

    if (approved != true || !mounted) {
      return;
    }

    if (wf != null) {
      await wf.confirmSubmission();
      if (!mounted) return;
      final outcome = wf.submissionOutcome;
      if (outcome != null) {
        _showMessage(outcome.portalMessage);
      } else if (wf.lastError != null) {
        _showMessage(wf.lastError!);
      }
    } else {
      _showMessage(
        'Confirmation received. '
        'Submission will be connected later.',
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final wf = widget.workflowController;
    if (wf == null) {
      return _buildScaffold(context);
    }
    return AnimatedBuilder(
      animation: wf,
      builder: (context, _) => _buildScaffold(context),
    );
  }

  Widget _buildScaffold(BuildContext context) {
    final wf = widget.workflowController;
    final canConfirm = wf == null ||
        (!wf.isBusy && wf.readyForReview && wf.confirmationId != null);

    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        title: const Text(
          'Review Application',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        backgroundColor: Colors.white,
        foregroundColor: navy,
        elevation: 0,
      ),
      body: ListView(
        padding: const EdgeInsets.all(20),
        children: [
          const Text(
            'Review your details',
            style: TextStyle(
              color: navy,
              fontSize: 22,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 8),
          const Text(
            'Check the information below before confirming '
            'your application.',
            style: TextStyle(color: secondaryText, fontSize: 14, height: 1.5),
          ),
          const SizedBox(height: 22),

          if (applicationDetails.isEmpty)
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: Colors.white,
                borderRadius: BorderRadius.circular(14),
              ),
              child: const Text(
                'No application details have been captured yet.',
                style: TextStyle(color: secondaryText, fontSize: 14),
              ),
            )
          else
            ...applicationDetails.entries.map(
              (entry) => _buildDetailCard(entry.key, entry.value),
            ),

          if (wf != null) ..._buildBackendReviewSections(wf),

          const SizedBox(height: 12),

          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFFE4EDF1),
              borderRadius: BorderRadius.circular(14),
            ),
            child: const Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline, color: navy),
                SizedBox(width: 10),
                Expanded(
                  child: Text(
                    'Please verify every detail carefully. '
                    'Your application should only be confirmed '
                    'when all information is correct.',
                    style: TextStyle(color: navy, fontSize: 13, height: 1.5),
                  ),
                ),
              ],
            ),
          ),

          const SizedBox(height: 24),

          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              onPressed: canConfirm ? _confirmApplication : null,
              icon: const Icon(Icons.check_circle_outline),
              label: Text(
                wf != null && wf.isBusy
                    ? 'Submitting...'
                    : 'Confirm Application',
              ),
              style: ElevatedButton.styleFrom(
                backgroundColor: navy,
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(vertical: 16),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
            ),
          ),

          const SizedBox(height: 10),

          SizedBox(
            width: double.infinity,
            child: OutlinedButton(
              onPressed: () {
                Navigator.pop(context);
              },
              style: OutlinedButton.styleFrom(
                foregroundColor: navy,
                padding: const EdgeInsets.symmetric(vertical: 15),
                side: const BorderSide(color: dustyBlue),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
              child: const Text('Cancel'),
            ),
          ),
        ],
      ),
    );
  }

  List<Widget> _buildBackendReviewSections(WorkflowController wf) {
    final widgets = <Widget>[];

    if (wf.fillResults.isNotEmpty) {
      widgets.add(const SizedBox(height: 16));
      widgets.add(
        const Text(
          'Form Fill Status',
          style: TextStyle(
            color: navy,
            fontSize: 16,
            fontWeight: FontWeight.w700,
          ),
        ),
      );
      widgets.add(const SizedBox(height: 8));
      for (final item in wf.fillResults) {
        widgets.add(
          Container(
            margin: const EdgeInsets.only(bottom: 8),
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              children: [
                Icon(
                  item.verified
                      ? Icons.check_circle_outline
                      : Icons.info_outline,
                  color: item.verified ? const Color(0xFF1F7A4C) : navy,
                  size: 18,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    '${item.field}: ${item.status} (${item.message})',
                    style: const TextStyle(color: navy, fontSize: 13),
                  ),
                ),
              ],
            ),
          ),
        );
      }
    }

    if (wf.aiIssues.isNotEmpty) {
      widgets.add(const SizedBox(height: 12));
      widgets.add(
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFFFFF4E5),
            borderRadius: BorderRadius.circular(12),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Attention Needed',
                style: TextStyle(
                  color: navy,
                  fontWeight: FontWeight.w700,
                  fontSize: 13,
                ),
              ),
              const SizedBox(height: 6),
              ...wf.aiIssues.map(
                (issue) => Text(
                  '• $issue',
                  style: const TextStyle(color: navy, fontSize: 13),
                ),
              ),
            ],
          ),
        ),
      );
    }

    if (wf.manualReviewFields.isNotEmpty && !wf.readyForReview) {
      widgets.add(const SizedBox(height: 14));
      widgets.add(
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: Colors.white,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: dustyBlue),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Manual Consent Required',
                style: TextStyle(
                  color: navy,
                  fontWeight: FontWeight.w700,
                  fontSize: 14,
                ),
              ),
              const SizedBox(height: 6),
              const Text(
                'I confirm that the above application details are accurate and I want to proceed.',
                style: TextStyle(color: secondaryText, fontSize: 13),
              ),
              const SizedBox(height: 10),
              SizedBox(
                width: double.infinity,
                child: ElevatedButton.icon(
                  onPressed: wf.isBusy
                      ? null
                      : () async {
                          final ok = await wf.submitConsent(confirmed: true);
                          if (!mounted) return;
                          _showMessage(
                            ok
                                ? 'Consent confirmed. You can now submit your application.'
                                : (wf.lastError ?? 'Could not confirm consent.'),
                          );
                        },
                  icon: const Icon(Icons.verified_user_outlined, size: 18),
                  label: const Text('I Agree & Confirm Consent'),
                ),
              ),
            ],
          ),
        ),
      );
    }

    final validation = wf.validationSummary;
    if (validation != null) {
      widgets.add(const SizedBox(height: 12));
      widgets.add(
        Text(
          'Validation: native=${validation.nativeValid ? "valid" : "incomplete"}, '
          'required=${validation.requiredValid ? "complete" : "incomplete"}',
          style: const TextStyle(color: secondaryText, fontSize: 12),
        ),
      );
    }

    final outcome = wf.submissionOutcome;
    if (outcome != null) {
      widgets.add(const SizedBox(height: 16));
      widgets.add(
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: const Color(0xFFE7F5ED),
            borderRadius: BorderRadius.circular(14),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Outcome: ${outcome.outcome}',
                style: const TextStyle(
                  color: Color(0xFF1F7A4C),
                  fontWeight: FontWeight.w700,
                  fontSize: 14,
                ),
              ),
              const SizedBox(height: 6),
              Text(
                outcome.portalMessage,
                style: const TextStyle(color: navy, fontSize: 13),
              ),
              if (outcome.note.isNotEmpty) ...[
                const SizedBox(height: 4),
                Text(
                  outcome.note,
                  style: const TextStyle(color: secondaryText, fontSize: 12),
                ),
              ],
              const SizedBox(height: 4),
              Text(
                'Reference: ${outcome.reference ?? "Not provided"}',
                style: const TextStyle(color: secondaryText, fontSize: 12),
              ),
            ],
          ),
        ),
      );
    }

    return widgets;
  }

  Widget _buildDetailCard(String label, String value) {
    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFD8DEE3)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  label,
                  style: const TextStyle(color: secondaryText, fontSize: 13),
                ),
                const SizedBox(height: 6),
                Text(
                  value,
                  style: const TextStyle(
                    color: navy,
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
          IconButton(
            tooltip: 'Edit $label',
            onPressed: () => _editDetail(label, value),
            icon: const Icon(Icons.edit_outlined, color: dustyBlue),
          ),
        ],
      ),
    );
  }
}

class _EditDetailDialog extends StatefulWidget {
  const _EditDetailDialog({
    required this.label,
    required this.initialValue,
  });

  final String label;
  final String initialValue;

  @override
  State<_EditDetailDialog> createState() => _EditDetailDialogState();
}

class _EditDetailDialogState extends State<_EditDetailDialog> {
  static const Color navy = Color(0xFF34495E);
  late final TextEditingController _controller = TextEditingController(
    text: widget.initialValue,
  );

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Edit ${widget.label}'),
      content: TextField(
        controller: _controller,
        autofocus: true,
        decoration: InputDecoration(
          labelText: widget.label,
          hintText: 'Enter ${widget.label}',
          border: OutlineInputBorder(
            borderRadius: BorderRadius.circular(12),
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Cancel'),
        ),
        ElevatedButton(
          onPressed: () {
            final value = _controller.text.trim();
            if (value.isEmpty) return;
            Navigator.pop(context, value);
          },
          style: ElevatedButton.styleFrom(
            backgroundColor: navy,
            foregroundColor: Colors.white,
          ),
          child: const Text('Save'),
        ),
      ],
    );
  }
}

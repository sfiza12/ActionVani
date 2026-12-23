import 'package:flutter/material.dart';

import '../../services/workflow_controller.dart';

enum ApplicationStage { submitted, processing, verification, completed }

class ApplicationStatusScreen extends StatelessWidget {
  const ApplicationStatusScreen({
    super.key,
    this.referenceNumber = 'AV-DEMO-2026-001',
    this.currentStage = ApplicationStage.processing,
    this.statusMessage = 'Your application is being processed.',
    this.isLoading = false,
    this.errorMessage,
    this.workflowController,
  });

  final String? referenceNumber;
  final ApplicationStage currentStage;
  final String statusMessage;
  final bool isLoading;
  final String? errorMessage;
  final WorkflowController? workflowController;

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);
  static const Color secondaryText = Color(0xFF5F6B7A);
  static const Color success = Color(0xFF2E7D32);
  static const Color border = Color(0xFFD8DEE3);

  static const List<String> stages = [
    'Application Submitted',
    'Processing',
    'Verification',
    'Completed',
  ];

  static const List<String> descriptions = [
    'Your application has been received.',
    'Your application is currently being processed.',
    'Your submitted details are being verified.',
    'The application process is complete.',
  ];

  @override
  Widget build(BuildContext context) {
    final wf = workflowController;
    if (wf == null) {
      return _buildScaffold(
        context,
        effectiveStage: currentStage,
        effectiveRef: referenceNumber,
        effectiveError: errorMessage,
        isLive: false,
      );
    }
    return AnimatedBuilder(
      animation: wf,
      builder: (context, _) {
        final outcome = wf.submissionOutcome;
        final stage = outcome?.outcome == 'submitted'
            ? ApplicationStage.completed
            : (wf.readyForReview
                ? ApplicationStage.verification
                : (wf.isBusy || wf.activities.isNotEmpty
                    ? ApplicationStage.processing
                    : ApplicationStage.submitted));
        final refText = outcome == null
            ? (wf.activities.isEmpty ? null : 'In progress (local demo)')
            : (outcome.reference ?? 'Not issued (local demonstration only)');
        return _buildScaffold(
          context,
          effectiveStage: stage,
          effectiveRef: refText,
          effectiveError: wf.lastError,
          isLive: true,
        );
      },
    );
  }

  Widget _buildScaffold(
    BuildContext context, {
    required ApplicationStage effectiveStage,
    required String? effectiveRef,
    required String? effectiveError,
    required bool isLive,
  }) {
    final currentIndex = effectiveStage.index;

    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        title: const Text(
          'Application Status',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        backgroundColor: Colors.white,
        foregroundColor: navy,
        elevation: 0,
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Track your application',
              style: TextStyle(
                color: navy,
                fontSize: 23,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            const Text(
              'Check the progress of your application journey.',
              style: TextStyle(color: secondaryText, fontSize: 14),
            ),
            const SizedBox(height: 18),

            // Demo notice
            if (!isLive)
              Container(
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF4DF),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: const Color(0xFFFFE0A3)),
                ),
                child: const Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Icon(Icons.info_outline, color: Color(0xFF9A6700)),
                    SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Demo mode: This is sample application data. '
                        'Live government status tracking is not connected.',
                        style: TextStyle(
                          color: Color(0xFF795400),
                          fontSize: 13,
                          height: 1.5,
                        ),
                      ),
                    ),
                  ],
                ),
              ),

            const SizedBox(height: 20),

            if (isLoading)
              _buildLoading()
            else if (effectiveError != null)
              _buildError(effectiveError)
            else if (effectiveRef == null)
              _buildEmptyState()
            else ...[
              _buildReferenceCard(effectiveRef),
              const SizedBox(height: 18),
              _buildStatusCard(),
              const SizedBox(height: 22),
              _buildProgressCard(currentIndex),
              const SizedBox(height: 24),
              const Text(
                'Application Timeline',
                style: TextStyle(
                  color: navy,
                  fontSize: 19,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 18),
              ...List.generate(
                stages.length,
                (index) => _buildStageItem(index, currentIndex),
              ),
            ],
          ],
        ),
      ),
    );
  }

  Widget _buildReferenceCard(String? refText) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(
                Icons.confirmation_number_outlined,
                color: dustyBlue,
                size: 18,
              ),
              SizedBox(width: 8),
              Text(
                'DEMO REFERENCE',
                style: TextStyle(
                  color: secondaryText,
                  fontSize: 12,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0.6,
                ),
              ),
            ],
          ),
          const SizedBox(height: 10),
          Text(
            refText ?? 'Not available',
            style: const TextStyle(
              color: navy,
              fontSize: 18,
              fontWeight: FontWeight.w700,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildStatusCard() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: const Color(0xFFE4EDF1),
        borderRadius: BorderRadius.circular(18),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Icon(Icons.info_outline, color: navy, size: 25),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Current status',
                  style: TextStyle(
                    color: navy,
                    fontWeight: FontWeight.w700,
                    fontSize: 14,
                  ),
                ),
                const SizedBox(height: 5),
                Text(
                  statusMessage,
                  style: const TextStyle(
                    color: navy,
                    fontSize: 14,
                    height: 1.5,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildProgressCard(int currentIndex) {
    final progress = (currentIndex + 1) / stages.length;

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Overall progress',
                  style: TextStyle(
                    color: navy,
                    fontWeight: FontWeight.w700,
                    fontSize: 16,
                  ),
                ),
              ),
              Text(
                '${((progress) * 100).round()}%',
                style: const TextStyle(
                  color: dustyBlue,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 14),
          ClipRRect(
            borderRadius: BorderRadius.circular(20),
            child: LinearProgressIndicator(
              value: progress,
              minHeight: 9,
              backgroundColor: const Color(0xFFE5E9EC),
              valueColor: const AlwaysStoppedAnimation<Color>(dustyBlue),
            ),
          ),
          const SizedBox(height: 12),
          Text(
            'Stage ${currentIndex + 1} of ${stages.length}',
            style: const TextStyle(color: secondaryText, fontSize: 13),
          ),
        ],
      ),
    );
  }

  Widget _buildStageItem(int index, int currentIndex) {
    final isCompleted = index < currentIndex;
    final isCurrent = index == currentIndex;

    final Color stageColor = isCompleted
        ? success
        : isCurrent
        ? dustyBlue
        : const Color(0xFFB0BAC2);

    return IntrinsicHeight(
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            width: 36,
            child: Column(
              children: [
                CircleAvatar(
                  radius: 16,
                  backgroundColor: stageColor,
                  child: Icon(
                    isCompleted
                        ? Icons.check
                        : isCurrent
                        ? Icons.more_horiz
                        : Icons.circle_outlined,
                    color: Colors.white,
                    size: 18,
                  ),
                ),
                if (index != stages.length - 1)
                  Expanded(
                    child: Container(
                      width: 2,
                      color: isCompleted ? success : const Color(0xFFD8DEE3),
                    ),
                  ),
              ],
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Container(
              margin: const EdgeInsets.only(bottom: 22),
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: isCurrent ? const Color(0xFFE4EDF1) : Colors.white,
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: isCurrent ? dustyBlue : border),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    stages[index],
                    style: TextStyle(
                      color: stageColor,
                      fontSize: 15,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    isCompleted
                        ? 'Stage completed'
                        : isCurrent
                        ? 'Current stage'
                        : 'Upcoming stage',
                    style: const TextStyle(
                      color: secondaryText,
                      fontSize: 12,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: 5),
                  Text(
                    descriptions[index],
                    style: const TextStyle(
                      color: secondaryText,
                      fontSize: 13,
                      height: 1.4,
                    ),
                  ),
                ],
              ),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildLoading() {
    return const Center(
      child: Padding(
        padding: EdgeInsets.all(35),
        child: Column(
          children: [
            CircularProgressIndicator(color: dustyBlue),
            SizedBox(height: 16),
            Text(
              'Loading application status...',
              style: TextStyle(color: secondaryText),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildError(String message) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(20),
      decoration: BoxDecoration(
        color: const Color(0xFFFFEEEE),
        borderRadius: BorderRadius.circular(16),
      ),
      child: Column(
        children: [
          const Icon(Icons.error_outline, color: Color(0xFFD94B3D), size: 35),
          const SizedBox(height: 10),
          const Text(
            'Unable to load status',
            style: TextStyle(
              color: navy,
              fontWeight: FontWeight.w700,
              fontSize: 16,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            message,
            textAlign: TextAlign.center,
            style: const TextStyle(color: secondaryText, fontSize: 14),
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: border),
      ),
      child: const Column(
        children: [
          Icon(Icons.assignment_outlined, size: 48, color: dustyBlue),
          SizedBox(height: 14),
          Text(
            'No application to track',
            style: TextStyle(
              color: navy,
              fontSize: 17,
              fontWeight: FontWeight.w700,
            ),
          ),
          SizedBox(height: 8),
          Text(
            'Start a new application to see its progress here.',
            textAlign: TextAlign.center,
            style: TextStyle(color: secondaryText, fontSize: 14, height: 1.5),
          ),
        ],
      ),
    );
  }
}

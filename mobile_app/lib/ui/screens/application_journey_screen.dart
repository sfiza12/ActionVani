import 'package:flutter/material.dart';
import 'application_review_screen.dart';

class ApplicationJourneyScreen extends StatelessWidget {
  const ApplicationJourneyScreen({super.key});

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);
  static const Color success = Color(0xFF2E7D32);
  static const Color secondaryText = Color(0xFF5F6B7A);

  final List<Map<String, dynamic>> steps = const [
    {
      'title': 'Understanding your request',
      'subtitle': 'Your request is identified',
      'icon': Icons.mic_rounded,
    },
    {
      'title': 'Collecting details',
      'subtitle': 'Required information is collected',
      'icon': Icons.list_alt_rounded,
    },
    {
      'title': 'Filling application',
      'subtitle': 'Details are prepared for the form',
      'icon': Icons.description_outlined,
    },
    {
      'title': 'Review & confirmation',
      'subtitle': 'You can verify and edit your details',
      'icon': Icons.fact_check_outlined,
    },
    {
      'title': 'Submission',
      'subtitle': 'Real submission requires backend integration',
      'icon': Icons.cloud_upload_outlined,
    },
  ];

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        title: const Text(
          'Application Journey',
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
            'Your application journey',
            style: TextStyle(
              fontSize: 23,
              fontWeight: FontWeight.w700,
              color: navy,
            ),
          ),
          const SizedBox(height: 8),
          const Text(
            'Follow the steps to understand how ActionVani '
                'helps you complete your application.',
            style: TextStyle(
              fontSize: 14,
              color: secondaryText,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 24),

          ...List.generate(steps.length, (index) {
            final step = steps[index];
            final isLast = index == steps.length - 1;

            return _buildStep(
              context,
              step,
              index,
              isLast,
            );
          }),

          const SizedBox(height: 16),

          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFFE4EDF1),
              borderRadius: BorderRadius.circular(16),
            ),
            child: const Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(Icons.info_outline_rounded, color: navy),
                SizedBox(width: 12),
                Expanded(
                  child: Text(
                    'Demo workflow: Voice processing and actual '
                        'government application submission are not '
                        'connected yet.',
                    style: TextStyle(
                      color: navy,
                      height: 1.5,
                      fontSize: 13,
                    ),
                  ),
                ),
              ],
            ),
          ),

          const SizedBox(height: 24),

          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              onPressed: () {
                Navigator.push(
                  context,
                  MaterialPageRoute(
                    builder: (context) =>
                    const ApplicationReviewScreen(),
                  ),
                );
              },
              icon: const Icon(Icons.arrow_forward_rounded),
              label: const Text('Continue to Review'),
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
        ],
      ),
    );
  }

  Widget _buildStep(
      BuildContext context,
      Map<String, dynamic> step,
      int index,
      bool isLast,
      ) {
    final isCompleted = index < 3;
    final iconColor = isCompleted ? success : dustyBlue;

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 44,
          child: Column(
            children: [
              Container(
                width: 42,
                height: 42,
                decoration: BoxDecoration(
                  color: isCompleted
                      ? const Color(0xFFE4F2E5)
                      : const Color(0xFFE4EDF1),
                  shape: BoxShape.circle,
                ),
                child: Icon(
                  isCompleted
                      ? Icons.check_rounded
                      : step['icon'] as IconData,
                  color: iconColor,
                  size: 22,
                ),
              ),
              if (!isLast)
                Container(
                  width: 2,
                  height: 48,
                  color: const Color(0xFFD8DEE3),
                ),
            ],
          ),
        ),
        const SizedBox(width: 12),
        Expanded(
          child: Container(
            margin: const EdgeInsets.only(bottom: 12),
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(
                color: isCompleted
                    ? const Color(0xFFC8DCCB)
                    : const Color(0xFFD8DEE3),
              ),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Step ${index + 1}',
                  style: TextStyle(
                    color: iconColor,
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  step['title'] as String,
                  style: const TextStyle(
                    color: navy,
                    fontWeight: FontWeight.w700,
                    fontSize: 15,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  step['subtitle'] as String,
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
    );
  }
}
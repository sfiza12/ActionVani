import 'package:flutter/material.dart';

import '../theme/app_theme.dart';

/// Human-readable labels for common internal profile/document field keys.
class AppHumanLabel {
  AppHumanLabel._();

  static const Map<String, String> _knownLabels = <String, String>{
    'full_name': 'Full Name',
    'studentname': 'Applicant Name',
    'dob': 'Date of Birth',
    'date_of_birth': 'Date of Birth',
    'gender': 'Gender',
    'father_name': "Father's Name",
    'mother_name': "Mother's Name",
    'mobile': 'Mobile Number',
    'contactmobile': 'Mobile Number',
    'email': 'Email Address',
    'contactemail': 'Email Address',
    'address': 'Residential Address',
    'commhousenumber': 'House / Door Number',
    'commstreet': 'Street / Locality',
    'commvillagecity': 'City / Village / Town',
    'commtaluk': 'Taluk / Tehsil',
    'commdistrict': 'District',
    'commstate': 'State',
    'commpincode': 'PIN Code',
    'sameascommunication': 'Permanent Address Same as Communication',
    'category': 'Social Category',
    'caste': 'Caste / Community',
    'caste_community': 'Caste / Community',
    'annual_income': 'Annual Family Income',
    'totalannualfamilyincome': 'Total Annual Family Income',
    'incomecertificatenumber': 'Income Certificate Number',
    'certificate_number': 'Certificate Number',
    'issuing_authority': 'Issuing Authority',
    'date_of_issue': 'Certificate Issue Date',
    'disability_status': 'Disability Status',
    'disability_percentage': 'Disability Percentage',
    'domicile_state': 'Domicile State',
    'class_10_board_university': 'Class 10 Board / University',
    'class_10_school_name': 'Class 10 School Name',
    'class_10_year_of_passing': 'Class 10 Passing Year',
    'class_10_marks_obtained': 'Class 10 Marks Obtained',
    'class_10_maximum_marks': 'Class 10 Maximum Marks',
    'class_10_percentage': 'Class 10 Percentage',
    'class_12_board_university': 'Class 12 Board / University',
    'class_12_school_name': 'Class 12 School / College Name',
    'class_12_year_of_passing': 'Class 12 Passing Year',
    'class_12_marks_obtained': 'Class 12 Marks Obtained',
    'class_12_maximum_marks': 'Class 12 Maximum Marks',
    'class_12_percentage': 'Class 12 Percentage',
    'college_name': 'Institution / College Name',
    'course': 'Course / Programme',
    'course_year': 'Course Year',
    'academic_year': 'Academic Year',
    'current_semester': 'Current Semester',
    'admission_year': 'Admission Year',
    'roll_number': 'Roll / Registration Number',
    'bank_name': 'Bank Name',
    'bank_branch': 'Bank Branch',
    'ifsc_code': 'IFSC Code',
  };

  static String formatFieldKey(String rawKey) {
    final trimmed = rawKey.trim();
    if (trimmed.isEmpty) return 'Field';
    final normalized = trimmed.toLowerCase();
    if (_knownLabels.containsKey(normalized)) {
      return _knownLabels[normalized]!;
    }
    final withoutCamel = trimmed.replaceAllMapped(
      RegExp(r'([a-z0-9])([A-Z])'),
      (m) => '${m.group(1)} ${m.group(2)}',
    );
    final parts = withoutCamel
        .replaceAll('_', ' ')
        .split(RegExp(r'\s+'))
        .where((p) => p.isNotEmpty)
        .map((p) => p[0].toUpperCase() + p.substring(1).toLowerCase())
        .toList();
    return parts.isEmpty ? trimmed : parts.join(' ');
  }

  static String formatDocType(String rawType) {
    switch (rawType.trim().toLowerCase()) {
      case 'aadhaar':
        return 'Aadhaar Card';
      case 'income_certificate':
      case 'income_caste_certificate':
        return 'Income & Caste Certificate';
      case 'caste_certificate':
        return 'Caste Certificate';
      case 'class_10_marksheet':
        return 'Class 10 Marksheet';
      case 'class_12_marksheet':
        return 'Class 12 Marksheet';
      case 'bonafide_certificate':
        return 'Bonafide Certificate';
      case 'fee_receipt':
        return 'Fee Receipt';
      case 'bank_passbook':
        return 'Bank Passbook';
      case 'disability_certificate':
        return 'Disability Certificate';
      case 'domicile_certificate':
        return 'Domicile Certificate';
      case 'passport_photo':
      case 'photo':
        return 'Applicant Photograph';
      default:
        return formatFieldKey(rawType);
    }
  }
}

/// Accessible status pill that pairs an icon and text label (never color-only).
class AppStatusBadge extends StatelessWidget {
  final String label;
  final IconData icon;
  final Color foregroundColor;
  final Color backgroundColor;

  const AppStatusBadge({
    super.key,
    required this.label,
    required this.icon,
    this.foregroundColor = AppColors.info,
    this.backgroundColor = AppColors.infoBg,
  });

  factory AppStatusBadge.success(String label, {IconData icon = Icons.check_circle_outline}) =>
      AppStatusBadge(
        label: label,
        icon: icon,
        foregroundColor: AppColors.success,
        backgroundColor: AppColors.successBg,
      );

  factory AppStatusBadge.warning(String label, {IconData icon = Icons.info_outline}) =>
      AppStatusBadge(
        label: label,
        icon: icon,
        foregroundColor: AppColors.warning,
        backgroundColor: AppColors.warningBg,
      );

  factory AppStatusBadge.error(String label, {IconData icon = Icons.error_outline}) =>
      AppStatusBadge(
        label: label,
        icon: icon,
        foregroundColor: AppColors.error,
        backgroundColor: AppColors.errorBg,
      );

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: backgroundColor,
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: foregroundColor.withValues(alpha: 0.28)),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 14, color: foregroundColor),
          const SizedBox(width: 5),
          Flexible(
            child: Text(
              label,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(
                fontSize: 12,
                fontWeight: FontWeight.w600,
                color: foregroundColor,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class AppSectionHeader extends StatelessWidget {
  final String title;
  final String? subtitle;
  final Widget? trailing;

  const AppSectionHeader({
    super.key,
    required this.title,
    this.subtitle,
    this.trailing,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                title,
                style: Theme.of(context).textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w700,
                      color: AppColors.textPrimary,
                    ),
              ),
              if (subtitle != null && subtitle!.isNotEmpty) ...[
                const SizedBox(height: 2),
                Text(
                  subtitle!,
                  style: Theme.of(context).textTheme.bodySmall?.copyWith(
                        color: AppColors.textSecondary,
                      ),
                ),
              ],
            ],
          ),
        ),
        if (trailing != null) trailing!,
      ],
    );
  }
}

/// Unified empty / error state card with optional recovery CTA.
class AppStatePanel extends StatelessWidget {
  final IconData icon;
  final String title;
  final String message;
  final String? actionLabel;
  final VoidCallback? onAction;
  final bool isError;

  const AppStatePanel({
    super.key,
    required this.icon,
    required this.title,
    required this.message,
    this.actionLabel,
    this.onAction,
    this.isError = false,
  });

  @override
  Widget build(BuildContext context) {
    final accent = isError ? AppColors.error : AppColors.primary;
    return Card(
      color: isError ? AppColors.errorBg : AppColors.surface,
      child: Padding(
        padding: const EdgeInsets.all(AppSpacing.xl),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            CircleAvatar(
              radius: 26,
              backgroundColor: accent.withValues(alpha: 0.12),
              child: Icon(icon, size: 28, color: accent),
            ),
            const SizedBox(height: AppSpacing.md),
            Text(
              title,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    color: AppColors.textPrimary,
                  ),
            ),
            const SizedBox(height: AppSpacing.xs),
            Text(
              message,
              textAlign: TextAlign.center,
              style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                    color: AppColors.textSecondary,
                  ),
            ),
            if (actionLabel != null && onAction != null) ...[
              const SizedBox(height: AppSpacing.lg),
              ElevatedButton.icon(
                onPressed: onAction,
                icon: Icon(isError ? Icons.refresh : Icons.arrow_forward),
                label: Text(actionLabel!),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

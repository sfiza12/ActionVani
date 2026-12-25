import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/sensitive_input.dart';

void main() {
  group('Section H SensitiveInput filtering', () {
    test('banking-related questions and instructions remain visible', () {
      const safeMessages = <String>[
        'What is your bank name?',
        'Please tell me your branch name.',
        'Please upload your demonstration bank passbook.',
        'Please enter your fictional account number using the secure input.',
        'Please review your bank details.',
        'I completed the bank details.',
        'Enter fictional demonstration bank details securely.',
      ];
      for (final msg in safeMessages) {
        expect(
          SensitiveInput.containsSensitiveInput(msg),
          isFalse,
          reason: 'Safe message should not be blocked: $msg',
        );
        expect(
          SensitiveInput.sanitizeDisplayText(msg),
          msg,
          reason: 'Safe message should not be redacted: $msg',
        );
      }
    });

    test('legitimate academic values and scholarship explanations remain visible', () {
      const safeAcademic = <String>[
        'Your Class 12 percentage is 87.5% with 437 out of 500 marks.',
        'The NSSAP post-matric scholarship covers tuition and maintenance.',
        'Your father annual income is 96000 and total family income is 96000.',
      ];
      for (final msg in safeAcademic) {
        expect(SensitiveInput.containsSensitiveInput(msg), isFalse);
        expect(SensitiveInput.sanitizeDisplayText(msg), msg);
      }
    });

    test('real sensitive values remain protected and redacted', () {
      const sensitiveMessages = <String>[
        'My account number is 123456789012',
        'Bank details: account_no 12345',
        'IFSC: SBIN0004128',
        'Aadhaar number 123456789012',
        'PAN number: ABCDE1234F',
        'password: mysecretpassword',
        'Authorization: Bearer abcdefgh123456',
      ];
      for (final msg in sensitiveMessages) {
        expect(
          SensitiveInput.containsSensitiveInput(msg),
          isTrue,
          reason: 'Sensitive message must be blocked: $msg',
        );
        expect(
          SensitiveInput.sanitizeDisplayText(msg),
          SensitiveInput.redactedDisplayText,
          reason: 'Sensitive message must be redacted: $msg',
        );
      }
    });
  });
}

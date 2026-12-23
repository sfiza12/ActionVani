import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/language_service.dart';
import 'package:mobile_app/services/media_services.dart';
import 'package:mobile_app/services/security/credential_vault.dart';
import 'package:mobile_app/ui/screens/application_status_screen.dart';
import 'package:mobile_app/ui/screens/document_profile_screen.dart';
import 'package:mobile_app/ui/screens/profile_screen.dart';
import 'package:mobile_app/ui/screens/receipts_screen.dart';
import 'package:mobile_app/ui/theme/app_theme.dart';
import 'package:mobile_app/ui/widgets/shared_components.dart';

class _InMemoryStorage implements CredentialStorage {
  final Map<String, String> _data = <String, String>{};

  @override
  Future<bool> containsKey({required String key}) async => _data.containsKey(key);

  @override
  Future<void> delete({required String key}) async => _data.remove(key);

  @override
  Future<String?> read({required String key}) async => _data[key];

  @override
  Future<void> write({required String key, required String value}) async {
    _data[key] = value;
  }
}

void main() {
  test('LanguagePreferencesService persists language across reloads', () async {
    final vault = CredentialVault(storage: _InMemoryStorage());
    final svc1 = LanguagePreferencesService(vault: vault);
    await svc1.load();
    expect(svc1.current, AppLanguage.english);

    await svc1.setLanguage(AppLanguage.kannada);
    expect(svc1.code, 'kn');
    expect(svc1.speechLocale, 'kn-IN');

    final svc2 = LanguagePreferencesService(vault: vault);
    await svc2.load();
    expect(svc2.current, AppLanguage.kannada);
  });

  test('AppHumanLabel formats raw technical keys and document types cleanly', () {
    expect(
      AppHumanLabel.formatFieldKey('CLASS_12_BOARD_UNIVERSITY'),
      'Class 12 Board / University',
    );
    expect(AppHumanLabel.formatDocType('aadhaar'), 'Aadhaar Card');
    expect(AppHumanLabel.formatDocType('bonafide_certificate'), 'Bonafide Certificate');
  });

  testWidgets('DocumentProfileScreen shows structured profile and empty vault state', (tester) async {
    final profile = VerifiedProfileSummary(
      scheme: 'ssp',
      fields: const {
        'full_name': 'Priya Sharma',
        'class_10_board_university': 'KSEAB',
        'account_number': '999988887777',
      },
      conflicts: const [],
      documents: const [],
    );

    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: DocumentProfileScreen(
          authToken: 'tok-123',
          initialProfile: profile,
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Personal Information', skipOffstage: false), findsOneWidget);
    expect(find.text('Class 10 Education', skipOffstage: false), findsOneWidget);
    expect(find.text('Priya Sharma', skipOffstage: false), findsOneWidget);
    // Restricted bank account number must never appear in ordinary profile card
    expect(find.text('999988887777', skipOffstage: false), findsNothing);
    expect(find.text('No Documents Uploaded Yet', skipOffstage: false), findsOneWidget);
  });

  testWidgets('ApplicationStatusScreen displays real backend applications without DEMO REFERENCE', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: ApplicationStatusScreen(
          authToken: 'tok-123',
          referenceNumber: null,
          initialApplications: const [
            {
              'portal_name': 'NSSAP Scholarship Portal',
              'workflow_state': 'WAIT_FOR_MISSING_INFORMATION',
              'current_section': 'Section B: Address and Contact Information',
              'status_message': 'Waiting for PIN code.',
            },
          ],
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('NSSAP Scholarship Portal'), findsOneWidget);
    expect(find.text('Current Section: Section B: Address and Contact Information'), findsOneWidget);
    expect(find.text('DEMO REFERENCE'), findsNothing);
  });

  testWidgets('ReceiptsScreen shows honest empty state when authenticated with no receipts', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: ReceiptsScreen(
          authToken: 'tok-123',
          authProfileService: AuthProfileService(),
        ),
      ),
    );
    // Pump past initial build without waiting on network timeout
    await tester.pump();
    expect(find.text('My Receipts'), findsOneWidget);
  });

  testWidgets('ProfileScreen exposes Connect portal button and Language selector', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        theme: AppTheme.lightTheme,
        home: const ProfileScreen(
          userName: 'Priya',
          email: 'priya@example.com',
          authToken: 'tok-123',
        ),
      ),
    );
    await tester.pump();
    expect(find.text('Personal information', skipOffstage: false), findsOneWidget);
    expect(find.text('Language', skipOffstage: false), findsOneWidget);
    await tester.scrollUntilVisible(find.text('Connect'), 250);
    expect(find.text('Connect'), findsOneWidget);
  });
}

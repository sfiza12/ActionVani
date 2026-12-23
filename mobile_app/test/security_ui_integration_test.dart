import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:local_auth/local_auth.dart';
import 'package:mobile_app/main.dart';
import 'package:mobile_app/services/media_services.dart';
import 'package:mobile_app/services/security/biometric_service.dart';
import 'package:mobile_app/services/security/credential_vault.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/ui/screens/auth_screen.dart';
import 'package:mobile_app/ui/screens/main_navigation_screen.dart';
import 'package:mobile_app/ui/screens/profile_screen.dart';
import 'package:mobile_app/ui/state/application_draft.dart';

class _InMemoryCredentialStorage implements CredentialStorage {
  final Map<String, String> data = <String, String>{};

  @override
  Future<bool> containsKey({required String key}) async => data.containsKey(key);

  @override
  Future<void> delete({required String key}) async => data.remove(key);

  @override
  Future<String?> read({required String key}) async => data[key];

  @override
  Future<void> write({required String key, required String value}) async {
    data[key] = value;
  }
}

class _FakeBiometricAuthenticator implements BiometricAuthenticator {
  bool hardwareAvailable = true;
  List<BiometricType> available = <BiometricType>[BiometricType.fingerprint];
  bool authResult = true;
  bool throwOnAuth = false;

  @override
  Future<bool> get canCheckBiometrics async => hardwareAvailable;

  @override
  Future<List<BiometricType>> getAvailableBiometrics() async => available;

  @override
  Future<bool> authenticate({
    required String localizedReason,
    required bool biometricOnly,
    required bool persistAcrossBackgrounding,
  }) async {
    if (throwOnAuth) {
      throw StateError('Simulated biometric platform error');
    }
    return authResult;
  }
}

class _SpySessionService extends SessionService {
  int disconnectCalls = 0;

  @override
  Future<void> disconnect() async {
    disconnectCalls++;
    await super.disconnect();
  }
}

void main() {
  group('LoginScreen security integration', () {
    testWidgets('hides biometric button when hardware is unavailable', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      storage.data[kBiometricEnabledVaultKey] = 'true';
      final vault = CredentialVault(storage: storage);
      final auth = _FakeBiometricAuthenticator()..hardwareAvailable = false;
      final bio = BiometricService(authenticator: auth);

      await tester.pumpWidget(
        MaterialApp(
          home: LoginScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Unlock with Biometrics'), findsNothing);
    });

    testWidgets('hides biometric button when setting is disabled', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      final vault = CredentialVault(storage: storage);
      final bio = BiometricService(authenticator: _FakeBiometricAuthenticator());

      await tester.pumpWidget(
        MaterialApp(
          home: LoginScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Unlock with Biometrics'), findsNothing);
    });

    testWidgets('shows biometric button and unlocks app on success', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      storage.data[kBiometricEnabledVaultKey] = 'true';
      storage.data[kAuthTokenVaultKey] = 'valid-token-123';
      final vault = CredentialVault(storage: storage);
      final bio = BiometricService(authenticator: _FakeBiometricAuthenticator());
      final fakeAuth = _FakeValidateAuthProfileService();

      await tester.pumpWidget(
        ActionVaniSessionScope(
          sessionServiceResolver: _SpySessionService.new,
          credentialVaultResolver: () => vault,
          biometricServiceResolver: () => bio,
          child: MaterialApp(
            home: LoginScreen(
              biometricService: bio,
              credentialVault: vault,
              authProfileService: fakeAuth,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Unlock with Biometrics'), findsOneWidget);
      await tester.ensureVisible(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();

      expect(find.byType(MainNavigationScreen), findsOneWidget);
    });

    testWidgets('stays on LoginScreen when biometric auth fails or cancels', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      storage.data[kBiometricEnabledVaultKey] = 'true';
      final vault = CredentialVault(storage: storage);
      final auth = _FakeBiometricAuthenticator()..authResult = false;
      final bio = BiometricService(authenticator: auth);

      await tester.pumpWidget(
        MaterialApp(
          home: LoginScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      await tester.ensureVisible(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(MainNavigationScreen), findsNothing);
      expect(
        find.text('Biometric unlock was cancelled or not recognized.'),
        findsOneWidget,
      );
    });

    testWidgets('stays on LoginScreen when biometric auth throws exception', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      storage.data[kBiometricEnabledVaultKey] = 'true';
      final vault = CredentialVault(storage: storage);
      final auth = _FakeBiometricAuthenticator()..throwOnAuth = true;
      final bio = BiometricService(authenticator: auth);

      await tester.pumpWidget(
        MaterialApp(
          home: LoginScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      await tester.ensureVisible(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Unlock with Biometrics'));
      await tester.pumpAndSettle();

      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(MainNavigationScreen), findsNothing);
      expect(
        find.text('Biometric unlock could not be completed.'),
        findsOneWidget,
      );
    });

    testWidgets('clears password controller immediately after demo login', (
      tester,
    ) async {
      await tester.pumpWidget(
        ActionVaniSessionScope(
          sessionServiceResolver: _SpySessionService.new,
          child: const MaterialApp(home: LoginScreen()),
        ),
      );

      final fields = find.byType(TextFormField);
      await tester.enterText(fields.at(0), 'demo@example.com');
      await tester.enterText(fields.at(1), 'secret123');
      final passwordField = tester.widget<TextFormField>(fields.at(1));
      expect(passwordField.controller!.text, 'secret123');

      await tester.ensureVisible(find.widgetWithText(ElevatedButton, 'Login'));
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(ElevatedButton, 'Login'));
      await tester.pumpAndSettle();

      expect(passwordField.controller!.text, isEmpty);
      expect(find.byType(MainNavigationScreen), findsOneWidget);
    });
  });

  group('ProfileScreen security settings', () {
    testWidgets('displays availability and requires auth to enable toggle', (
      tester,
    ) async {
      final storage = _InMemoryCredentialStorage();
      final vault = CredentialVault(storage: storage);
      final auth = _FakeBiometricAuthenticator()..authResult = false;
      final bio = BiometricService(authenticator: auth);

      await tester.pumpWidget(
        MaterialApp(
          home: ProfileScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(
        find.text('Available on this device'),
        200,
      );
      expect(find.text('Available on this device'), findsOneWidget);

      // Failed auth must not enable biometric unlock.
      await tester.scrollUntilVisible(find.byType(Switch), 200);
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(storage.data[kBiometricEnabledVaultKey], isNull);

      // Successful auth enables biometric unlock.
      auth.authResult = true;
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(storage.data[kBiometricEnabledVaultKey], 'true');

      // Disabling updates stored flag.
      await tester.tap(find.byType(Switch));
      await tester.pumpAndSettle();
      expect(storage.data[kBiometricEnabledVaultKey], 'false');
    });

    testWidgets('test biometric authentication shows feedback', (tester) async {
      final storage = _InMemoryCredentialStorage();
      final vault = CredentialVault(storage: storage);
      final auth = _FakeBiometricAuthenticator()..authResult = true;
      final bio = BiometricService(authenticator: auth);

      await tester.pumpWidget(
        MaterialApp(
          home: ProfileScreen(biometricService: bio, credentialVault: vault),
        ),
      );
      await tester.pumpAndSettle();

      await tester.scrollUntilVisible(
        find.text('Test biometric authentication'),
        200,
      );
      await tester.tap(find.text('Test biometric authentication'));
      await tester.pumpAndSettle();

      expect(find.text('Biometric authentication succeeded.'), findsOneWidget);
    });

    testWidgets(
      'clear saved credentials requires confirmation and preserves biometric preference and drafts',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        storage.data[kBiometricEnabledVaultKey] = 'true';
        storage.data['actionvani.local_portal_credential'] = 'temp_pw';
        storage.data['actionvani.local_user_email'] = 'demo@example.com';
        storage.data['unrelated.preference'] = 'keep_me';
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(
          authenticator: _FakeBiometricAuthenticator(),
        );

        ApplicationDraft.instance.updateDetail('Applicant Name', 'Asha Rao');

        await tester.pumpWidget(
          MaterialApp(
            home: ProfileScreen(biometricService: bio, credentialVault: vault),
          ),
        );
        await tester.pumpAndSettle();

        await tester.scrollUntilVisible(
          find.text('Clear saved credentials'),
          200,
        );
        await tester.tap(find.text('Clear saved credentials'));
        await tester.pumpAndSettle();

        expect(find.text('Clear saved credentials?'), findsOneWidget);
        await tester.tap(find.widgetWithText(ElevatedButton, 'Clear Credentials'));
        await tester.pumpAndSettle();

        expect(
          storage.data.containsKey('actionvani.local_portal_credential'),
          isFalse,
        );
        expect(
          storage.data.containsKey('actionvani.local_user_email'),
          isFalse,
        );
        expect(storage.data[kBiometricEnabledVaultKey], 'true');
        expect(storage.data['unrelated.preference'], 'keep_me');
        expect(ApplicationDraft.instance.hasActiveDraft, isTrue);
        expect(ApplicationDraft.instance.details['Applicant Name'], 'Asha Rao');

        ApplicationDraft.instance.clearDraft();
      },
    );

    testWidgets(
      'cancelling clear saved credentials leaves all credentials and preferences intact',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        storage.data[kBiometricEnabledVaultKey] = 'true';
        storage.data['actionvani.local_portal_credential'] = 'temp_pw';
        storage.data['unrelated.preference'] = 'keep_me';
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(
          authenticator: _FakeBiometricAuthenticator(),
        );

        await tester.pumpWidget(
          MaterialApp(
            home: ProfileScreen(biometricService: bio, credentialVault: vault),
          ),
        );
        await tester.pumpAndSettle();

        await tester.scrollUntilVisible(
          find.text('Clear saved credentials'),
          200,
        );
        await tester.tap(find.text('Clear saved credentials'));
        await tester.pumpAndSettle();

        await tester.tap(find.widgetWithText(TextButton, 'Cancel'));
        await tester.pumpAndSettle();

        expect(
          storage.data['actionvani.local_portal_credential'],
          'temp_pw',
        );
        expect(storage.data[kBiometricEnabledVaultKey], 'true');
        expect(storage.data['unrelated.preference'], 'keep_me');
      },
    );

    testWidgets(
      'displays unavailable status and disables biometric toggle when hardware is unavailable',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        storage.data['unrelated.preference'] = 'keep_me';
        final vault = CredentialVault(storage: storage);
        final auth = _FakeBiometricAuthenticator()..hardwareAvailable = false;
        final bio = BiometricService(authenticator: auth);

        await tester.pumpWidget(
          MaterialApp(
            home: ProfileScreen(biometricService: bio, credentialVault: vault),
          ),
        );
        await tester.pumpAndSettle();

        await tester.scrollUntilVisible(
          find.text('Test biometric authentication'),
          200,
        );
        expect(find.text('Unavailable on this device'), findsOneWidget);

        final toggle = tester.widget<Switch>(find.byType(Switch));
        expect(toggle.onChanged, isNull);
        expect(toggle.value, isFalse);

        await tester.ensureVisible(find.text('Test biometric authentication'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Test biometric authentication'));
        await tester.pumpAndSettle();

        expect(find.text('Biometric authentication succeeded.'), findsNothing);
        expect(
          find.text('Biometric authentication failed or was cancelled.'),
          findsOneWidget,
        );
        expect(storage.data['unrelated.preference'], 'keep_me');
      },
    );
  });

  group('Logout and app-level service reuse', () {
    testWidgets(
      'logout disconnects SessionService, returns to LoginScreen, and preserves draft & credentials',
      (tester) async {
        final spySession = _SpySessionService();
        final storage = _InMemoryCredentialStorage();
        storage.data[kBiometricEnabledVaultKey] = 'true';
        storage.data['actionvani.local_portal_credential'] = 'keep_on_logout';
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(
          authenticator: _FakeBiometricAuthenticator(),
        );

        ApplicationDraft.instance.updateDetail('Applicant Name', 'Asha Rao');

        await tester.pumpWidget(
          ActionVaniSessionScope(
            sessionServiceResolver: () => spySession,
            credentialVaultResolver: () => vault,
            biometricServiceResolver: () => bio,
            child: MaterialApp(
              home: MainNavigationScreen(sessionService: spySession),
            ),
          ),
        );

        await tester.tap(find.text('Profile'));
        await tester.pumpAndSettle();

        await tester.scrollUntilVisible(
          find.text('Logout'),
          200,
          scrollable: find.byType(Scrollable).first,
        );
        await tester.tap(find.text('Logout'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(ElevatedButton, 'Logout'));
        await tester.pumpAndSettle();

        expect(spySession.disconnectCalls, 1);
        expect(find.byType(LoginScreen), findsOneWidget);
        expect(ApplicationDraft.instance.hasActiveDraft, isTrue);
        expect(
          ApplicationDraft.instance.details['Applicant Name'],
          'Asha Rao',
        );
        expect(
          storage.data['actionvani.local_portal_credential'],
          'keep_on_logout',
        );

        ApplicationDraft.instance.clearDraft();
        spySession.dispose();
      },
    );

    testWidgets(
      'ActionVaniApp reuses single CredentialVault and BiometricService across rebuilds',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(
          authenticator: _FakeBiometricAuthenticator(),
        );

        await tester.pumpWidget(
          ActionVaniApp(credentialVault: vault, biometricService: bio),
        );
        final scope1 = tester.widget<ActionVaniSessionScope>(
          find.byType(ActionVaniSessionScope),
        );
        final v1 = scope1.credentialVault;
        final b1 = scope1.biometricService;

        await tester.pumpWidget(
          ActionVaniApp(credentialVault: vault, biometricService: bio),
        );
        final scope2 = tester.widget<ActionVaniSessionScope>(
          find.byType(ActionVaniSessionScope),
        );
        expect(identical(v1, scope2.credentialVault), isTrue);
        expect(identical(b1, scope2.biometricService), isTrue);
      },
    );
  });

  group('Phase 3C.1 authentication & demo-mode isolation', () {
    testWidgets(
      'biometric unlock rejects missing token and expired/revoked token without demo mode',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        storage.data[kBiometricEnabledVaultKey] = 'true';
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(authenticator: _FakeBiometricAuthenticator());
        final fakeAuth = _FakeValidateAuthProfileService();

        await tester.pumpWidget(
          MaterialApp(
            home: LoginScreen(
              biometricService: bio,
              credentialVault: vault,
              authProfileService: fakeAuth,
            ),
          ),
        );
        await tester.pumpAndSettle();

        // Missing token -> stays on LoginScreen
        await tester.ensureVisible(find.text('Unlock with Biometrics'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('Unlock with Biometrics'));
        await tester.pumpAndSettle();
        expect(find.byType(MainNavigationScreen), findsNothing);
        expect(find.byType(LoginScreen), findsOneWidget);

        // Expired/revoked token -> clears token and stays on LoginScreen
        storage.data[kAuthTokenVaultKey] = 'revoked-tok';
        fakeAuth.shouldFail401 = true;
        await tester.tap(find.text('Unlock with Biometrics'));
        await tester.pumpAndSettle();
        expect(find.byType(MainNavigationScreen), findsNothing);
        expect(storage.data.containsKey(kAuthTokenVaultKey), isFalse);
      },
    );

    testWidgets(
      'logout revokes token, clears local token, and returns to genuine LoginScreen (not demo mode)',
      (tester) async {
        final storage = _InMemoryCredentialStorage();
        storage.data[kAuthTokenVaultKey] = 'live-tok-999';
        final vault = CredentialVault(storage: storage);
        final bio = BiometricService(authenticator: _FakeBiometricAuthenticator());
        final spySession = _SpySessionService();
        final fakeAuth = _FakeValidateAuthProfileService();

        await tester.pumpWidget(
          ActionVaniSessionScope(
            sessionServiceResolver: () => spySession,
            credentialVaultResolver: () => vault,
            biometricServiceResolver: () => bio,
            child: MaterialApp(
              home: MainNavigationScreen(
                sessionService: spySession,
                authToken: 'live-tok-999',
                userName: 'Asha Rao',
                userEmail: 'asha@example.com',
                authProfileService: fakeAuth,
              ),
            ),
          ),
        );
        await tester.pumpAndSettle();

        await tester.tap(find.text('Profile'));
        await tester.pumpAndSettle();
        await tester.scrollUntilVisible(
          find.text('Logout'),
          300,
          scrollable: find.byType(Scrollable).last,
        );
        await tester.pumpAndSettle();
        await tester.tap(find.text('Logout'));
        await tester.pumpAndSettle();
        await tester.tap(find.widgetWithText(ElevatedButton, 'Logout'));
        await tester.pumpAndSettle();

        expect(fakeAuth.revokedTokens, contains('live-tok-999'));
        expect(storage.data.containsKey(kAuthTokenVaultKey), isFalse);
        expect(find.byType(LoginScreen), findsOneWidget);
        expect(find.textContaining('DEMO MODE'), findsNothing);
        spySession.dispose();
      },
    );

    testWidgets(
      'SignupScreen and ProfileScreen display accurate authenticated notices when connected',
      (tester) async {
        final fakeAuth = _FakeValidateAuthProfileService();
        await tester.pumpWidget(
          MaterialApp(
            home: SignupScreen(authProfileService: fakeAuth),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.textContaining('DEMO MODE'),
          findsNothing,
        );
        expect(
          find.textContaining('securely created and stored'),
          findsOneWidget,
        );

        await tester.pumpWidget(
          MaterialApp(
            home: ProfileScreen(
              userName: 'Asha Rao',
              email: 'asha@example.com',
              authToken: 'tok-123',
              authProfileService: fakeAuth,
            ),
          ),
        );
        await tester.pumpAndSettle();
        expect(
          find.textContaining('Demo Mode: Account details'),
          findsNothing,
        );
        await tester.scrollUntilVisible(
          find.textContaining('Authenticated Account:'),
          300,
          scrollable: find.byType(Scrollable).first,
        );
        expect(
          find.textContaining('Authenticated Account:'),
          findsOneWidget,
        );
      },
    );
  });
}

class _FakeValidateAuthProfileService extends AuthProfileService {
  _FakeValidateAuthProfileService() : super(httpBaseUrl: 'http://localhost:8000');

  bool shouldFail401 = false;
  final List<String> revokedTokens = <String>[];

  @override
  Future<AuthUserSession> validateToken({required String authToken}) async {
    if (shouldFail401) {
      throw StateError('Authentication failed (401): Invalid or expired session token.');
    }
    return AuthUserSession(
      userId: 'u_test',
      email: 'asha@example.com',
      fullName: 'Asha Rao',
      token: authToken,
    );
  }

  @override
  Future<void> logout({required String authToken}) async {
    revokedTokens.add(authToken);
  }

  @override
  Future<VerifiedProfileSummary> getProfile({
    required String authToken,
    String scheme = 'ssp',
  }) async {
    return VerifiedProfileSummary(
      scheme: scheme,
      fields: const <String, String>{},
      documents: const <UploadedDocumentRecord>[],
      conflicts: const <ProfileConflictItem>[],
    );
  }
}

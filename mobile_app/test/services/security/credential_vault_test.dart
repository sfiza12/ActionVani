
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/services/security/credential_vault.dart';

class FakeCredentialStorage implements CredentialStorage {
  final Map<String, String> _credentials = {};

  @override
  Future<void> write({
    required String key,
    required String value,
  }) async {
    _credentials[key] = value;
  }

  @override
  Future<String?> read({
    required String key,
  }) async {
    return _credentials[key];
  }

  @override
  Future<void> delete({
    required String key,
  }) async {
    _credentials.remove(key);
  }

  @override
  Future<bool> containsKey({
    required String key,
  }) async {
    return _credentials.containsKey(key);
  }
}

void main() {
  group('CredentialVault Tests', () {
    late FakeCredentialStorage fakeStorage;
    late CredentialVault credentialVault;

    setUp(() {
      fakeStorage = FakeCredentialStorage();

      credentialVault = CredentialVault(
        storage: fakeStorage,
      );
    });

    test('Saves a credential', () async {
      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'test_token_123',
      );

      expect(
        await credentialVault.readCredential(
          key: 'auth_token',
        ),
        'test_token_123',
      );
    });

    test('Reads an existing credential', () async {
      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'sample_token',
      );

      final result = await credentialVault.readCredential(
        key: 'auth_token',
      );

      expect(result, 'sample_token');
    });

    test('Returns null for a missing credential', () async {
      final result = await credentialVault.readCredential(
        key: 'missing_token',
      );

      expect(result, isNull);
    });

    test('Deletes a credential', () async {
      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'sample_token',
      );

      await credentialVault.deleteCredential(
        key: 'auth_token',
      );

      expect(
        await credentialVault.readCredential(
          key: 'auth_token',
        ),
        isNull,
      );
    });

    test('Checks whether a credential exists', () async {
      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'sample_token',
      );

      expect(
        await credentialVault.hasCredential(
          key: 'auth_token',
        ),
        isTrue,
      );

      expect(
        await credentialVault.hasCredential(
          key: 'missing_token',
        ),
        isFalse,
      );
    });

    test('Rejects an empty credential key', () {
      expect(
        () => credentialVault.readCredential(key: '  '),
        throwsArgumentError,
      );
    });

    test('Overwrites an existing credential', () async {
      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'old_token',
      );

      await credentialVault.saveCredential(
        key: 'auth_token',
        value: 'new_token',
      );

      expect(
        await credentialVault.readCredential(
          key: 'auth_token',
        ),
        'new_token',
      );
    });

    test('Rejects an empty credential value without writing to storage', () async {
      await expectLater(
        () => credentialVault.saveCredential(key: 'auth_token', value: '   '),
        throwsArgumentError,
      );
      expect(await credentialVault.hasCredential(key: 'auth_token'), isFalse);
    });

    test('Propagates storage errors without exposing credential values', () async {
      final failingStorage = _FailingCredentialStorage();
      final vault = CredentialVault(storage: failingStorage);
      const testSecret = 'synthetic_secret_not_for_logs';

      Object? caught;
      try {
        await vault.saveCredential(key: 'portal_key', value: testSecret);
      } catch (error) {
        caught = error;
      }

      expect(caught, isA<StateError>());
      expect(caught.toString(), isNot(contains(testSecret)));
    });
  });
}

class _FailingCredentialStorage implements CredentialStorage {
  @override
  Future<bool> containsKey({required String key}) async =>
      throw StateError('Storage read failure');

  @override
  Future<void> delete({required String key}) async =>
      throw StateError('Storage delete failure');

  @override
  Future<String?> read({required String key}) async =>
      throw StateError('Storage read failure');

  @override
  Future<void> write({required String key, required String value}) async =>
      throw StateError('Storage write failure');
}

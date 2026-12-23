
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// Defines the operations required from secure credential storage.
abstract class CredentialStorage {
  Future<void> write({
    required String key,
    required String value,
  });

  Future<String?> read({
    required String key,
  });

  Future<void> delete({
    required String key,
  });

  Future<bool> containsKey({
    required String key,
  });
}

/// Production implementation backed by flutter_secure_storage.
class FlutterCredentialStorage implements CredentialStorage {
  FlutterCredentialStorage({
    FlutterSecureStorage? storage,
  }) : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;

  @override
  Future<void> write({
    required String key,
    required String value,
  }) {
    return _storage.write(key: key, value: value);
  }

  @override
  Future<String?> read({
    required String key,
  }) {
    return _storage.read(key: key);
  }

  @override
  Future<void> delete({
    required String key,
  }) {
    return _storage.delete(key: key);
  }

  @override
  Future<bool> containsKey({
    required String key,
  }) {
    return _storage.containsKey(key: key);
  }
}

/// Central service for securely managing application credentials.
class CredentialVault {
  CredentialVault({
    CredentialStorage? storage,
  }) : _storage = storage ?? FlutterCredentialStorage();

  final CredentialStorage _storage;

  void _validateKey(String key) {
    if (key.trim().isEmpty) {
      throw ArgumentError('Credential key cannot be empty.');
    }
  }

  void _validateValue(String value) {
    if (value.trim().isEmpty) {
      throw ArgumentError('Credential value cannot be empty.');
    }
  }

  /// Saves a credential securely.
  Future<void> saveCredential({
    required String key,
    required String value,
  }) async {
    _validateKey(key);
    _validateValue(value);

    await _storage.write(
      key: key,
      value: value,
    );
  }

  /// Retrieves a saved credential.
  Future<String?> readCredential({
    required String key,
  }) async {
    _validateKey(key);

    return _storage.read(key: key);
  }

  /// Deletes a saved credential.
  Future<void> deleteCredential({
    required String key,
  }) async {
    _validateKey(key);

    await _storage.delete(key: key);
  }

  /// Checks whether a credential exists.
  Future<bool> hasCredential({
    required String key,
  }) async {
    _validateKey(key);

    return _storage.containsKey(key: key);
  }
}

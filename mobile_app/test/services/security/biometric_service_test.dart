
import 'package:flutter_test/flutter_test.dart';
import 'package:local_auth/local_auth.dart';
import 'package:mobile_app/services/security/biometric_service.dart';

class FakeBiometricAuthenticator implements BiometricAuthenticator {
  bool hardwareAvailable = true;
  List<BiometricType> availableBiometrics = [BiometricType.fingerprint];
  bool authenticationResult = true;

  String? lastLocalizedReason;
  bool? lastBiometricOnly;
  bool? lastPersistAcrossBackgrounding;

  @override
  Future<bool> get canCheckBiometrics async => hardwareAvailable;

  @override
  Future<List<BiometricType>> getAvailableBiometrics() async =>
      availableBiometrics;

  @override
  Future<bool> authenticate({
    required String localizedReason,
    required bool biometricOnly,
    required bool persistAcrossBackgrounding,
  }) async {
    lastLocalizedReason = localizedReason;
    lastBiometricOnly = biometricOnly;
    lastPersistAcrossBackgrounding = persistAcrossBackgrounding;

    return authenticationResult;
  }
}

void main() {
  group('BiometricService', () {
    late FakeBiometricAuthenticator fakeAuthenticator;
    late BiometricService service;

    setUp(() {
      fakeAuthenticator = FakeBiometricAuthenticator();
      service = BiometricService(authenticator: fakeAuthenticator);
    });

    test('reports biometric available when hardware and enrollment exist',
        () async {
      expect(await service.isBiometricAvailable(), isTrue);
    });

    test('reports unavailable when hardware is not available', () async {
      fakeAuthenticator.hardwareAvailable = false;

      expect(await service.isBiometricAvailable(), isFalse);
    });

    test('reports unavailable when no biometrics are enrolled', () async {
      fakeAuthenticator.availableBiometrics = [];

      expect(await service.isBiometricAvailable(), isFalse);
    });

    test('returns available biometric types', () async {
      fakeAuthenticator.availableBiometrics = [
        BiometricType.fingerprint,
        BiometricType.face,
      ];

      final result = await service.getAvailableBiometrics();

      expect(result, [
        BiometricType.fingerprint,
        BiometricType.face,
      ]);
    });

    test('returns empty list when biometric hardware is unavailable',
        () async {
      fakeAuthenticator.hardwareAvailable = false;

      expect(await service.getAvailableBiometrics(), isEmpty);
    });

    test('successfully authenticates using biometrics', () async {
      final result = await service.authenticate(
        localizedReason: 'Authenticate to access ActionVani',
      );

      expect(result, isTrue);
      expect(fakeAuthenticator.lastBiometricOnly, isTrue);
      expect(fakeAuthenticator.lastPersistAcrossBackgrounding, isTrue);
      expect(
        fakeAuthenticator.lastLocalizedReason,
        'Authenticate to access ActionVani',
      );
    });

    test('returns false when authentication is rejected', () async {
      fakeAuthenticator.authenticationResult = false;

      final result = await service.authenticate(
        localizedReason: 'Authenticate to access ActionVani',
      );

      expect(result, isFalse);
    });

    test('does not request authentication when biometrics are unavailable',
        () async {
      fakeAuthenticator.hardwareAvailable = false;

      final result = await service.authenticate(
        localizedReason: 'Authenticate to access ActionVani',
      );

      expect(result, isFalse);
      expect(fakeAuthenticator.lastLocalizedReason, isNull);
    });

    test('rejects an empty authentication reason', () async {
      expect(
        () => service.authenticate(localizedReason: '   '),
        throwsArgumentError,
      );
    });

    test('does not authenticate when no biometrics are enrolled', () async {
      fakeAuthenticator.availableBiometrics = [];

      final result = await service.authenticate(
        localizedReason: 'Authenticate to access ActionVani',
      );

      expect(result, isFalse);
      expect(fakeAuthenticator.lastLocalizedReason, isNull);
    });

    test('propagates platform/plugin exceptions without returning true', () async {
      final failingAuth = _ThrowingBiometricAuthenticator();
      final failingService = BiometricService(authenticator: failingAuth);

      await expectLater(
        () => failingService.authenticate(
          localizedReason: 'Authenticate to access ActionVani',
        ),
        throwsStateError,
      );
    });
  });
}

class _ThrowingBiometricAuthenticator extends FakeBiometricAuthenticator {
  @override
  Future<bool> authenticate({
    required String localizedReason,
    required bool biometricOnly,
    required bool persistAcrossBackgrounding,
  }) async {
    throw StateError('Biometric hardware error');
  }
}

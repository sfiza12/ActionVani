
import 'package:local_auth/local_auth.dart';

/// Abstraction around the local_auth plugin.
/// This allows BiometricService to be unit tested without real hardware.
abstract interface class BiometricAuthenticator {
  Future<bool> get canCheckBiometrics;

  Future<List<BiometricType>> getAvailableBiometrics();

  Future<bool> authenticate({
    required String localizedReason,
    required bool biometricOnly,
    required bool persistAcrossBackgrounding,
  });
}

/// Production implementation using the local_auth package.
class LocalBiometricAuthenticator implements BiometricAuthenticator {
  LocalBiometricAuthenticator({LocalAuthentication? authentication})
      : _authentication = authentication ?? LocalAuthentication();

  final LocalAuthentication _authentication;

  @override
  Future<bool> get canCheckBiometrics =>
      _authentication.canCheckBiometrics;

  @override
  Future<List<BiometricType>> getAvailableBiometrics() =>
      _authentication.getAvailableBiometrics();

  @override
  Future<bool> authenticate({
    required String localizedReason,
    required bool biometricOnly,
    required bool persistAcrossBackgrounding,
  }) {
    return _authentication.authenticate(
      localizedReason: localizedReason,
      biometricOnly: biometricOnly,
      persistAcrossBackgrounding: persistAcrossBackgrounding,
    );
  }
}

/// Service responsible for biometric availability and authentication.
class BiometricService {
  BiometricService({
    BiometricAuthenticator? authenticator,
  }) : _authenticator =
            authenticator ?? LocalBiometricAuthenticator();

  final BiometricAuthenticator _authenticator;

  /// Checks whether biometric hardware is supported and
  /// at least one biometric is enrolled and available.
  Future<bool> isBiometricAvailable() async {
    final hardwareAvailable = await _authenticator.canCheckBiometrics;

    if (!hardwareAvailable) {
      return false;
    }

    final availableBiometrics =
        await _authenticator.getAvailableBiometrics();

    return availableBiometrics.isNotEmpty;
  }

  /// Returns the biometric types currently available to the app.
  Future<List<BiometricType>> getAvailableBiometrics() async {
    final hardwareAvailable = await _authenticator.canCheckBiometrics;

    if (!hardwareAvailable) {
      return <BiometricType>[];
    }

    return _authenticator.getAvailableBiometrics();
  }

  /// Requests biometric-only authentication.
  ///
  /// Returns false if biometrics are unavailable or authentication
  /// is rejected/cancelled. Plugin exceptions are allowed to propagate
  /// so callers can handle specific platform errors.
  Future<bool> authenticate({
    required String localizedReason,
  }) async {
    if (localizedReason.trim().isEmpty) {
      throw ArgumentError.value(
        localizedReason,
        'localizedReason',
        'Authentication reason cannot be empty.',
      );
    }

    final available = await isBiometricAvailable();

    if (!available) {
      return false;
    }

    return _authenticator.authenticate(
      localizedReason: localizedReason,
      biometricOnly: true,
      persistAcrossBackgrounding: true,
    );
  }
}

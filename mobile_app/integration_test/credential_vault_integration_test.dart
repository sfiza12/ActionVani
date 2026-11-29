
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:mobile_app/services/security/credential_vault.dart';

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets(
    'CredentialVault works with Android secure storage',
    (tester) async {
      final vault = CredentialVault();

      const key = 'actionvani_integration_test';
      const value = 'temporary_test_credential_123';

      // Save a temporary credential.
      await vault.saveCredential(
        key: key,
        value: value,
      );

      // Confirm that it exists.
      expect(
        await vault.hasCredential(key: key),
        isTrue,
      );

      // Read and verify the saved value.
      expect(
        await vault.readCredential(key: key),
        value,
      );

      // Delete the temporary credential.
      await vault.deleteCredential(key: key);

      // Confirm that it was deleted.
      expect(
        await vault.hasCredential(key: key),
        isFalse,
      );
    },
  );
}

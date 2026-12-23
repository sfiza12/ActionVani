import 'package:flutter/foundation.dart';

import 'security/credential_vault.dart';

const String kPreferredLanguageVaultKey = 'actionvani.preferred_language';

enum AppLanguage {
  english('en', 'English', 'en-IN'),
  hindi('hi', 'हिन्दी (Hindi)', 'hi-IN'),
  kannada('kn', 'ಕನ್ನಡ (Kannada)', 'kn-IN');

  final String code;
  final String displayName;
  final String speechLocale;

  const AppLanguage(this.code, this.displayName, this.speechLocale);

  /// Full UI localization and multilingual reasoning are Phase 6 tasks.
  bool get isFullUiTranslated => this == AppLanguage.english;

  static AppLanguage fromCodeOrName(String? raw) {
    final norm = (raw ?? '').trim().toLowerCase();
    switch (norm) {
      case 'hi':
      case 'hindi':
      case 'हिन्दी':
      case 'हिन्दी (hindi)':
        return AppLanguage.hindi;
      case 'kn':
      case 'kannada':
      case 'ಕನ್ನಡ':
      case 'ಕನ್ನಡ (kannada)':
        return AppLanguage.kannada;
      default:
        return AppLanguage.english;
    }
  }
}

/// Shared, persistent language-preference controller across Home, Profile, Speech, and TTS.
class LanguagePreferencesService extends ChangeNotifier {
  final CredentialVault? _vault;
  AppLanguage _current = AppLanguage.english;
  bool _loaded = false;

  LanguagePreferencesService({CredentialVault? vault}) : _vault = vault;

  AppLanguage get current => _current;
  bool get isLoaded => _loaded;
  String get code => _current.code;
  String get displayName => _current.displayName;
  String get speechLocale => _current.speechLocale;

  Future<void> load() async {
    if (_vault != null) {
      try {
        final stored = await _vault.readCredential(
          key: kPreferredLanguageVaultKey,
        );
        if (stored != null && stored.trim().isNotEmpty) {
          _current = AppLanguage.fromCodeOrName(stored);
        }
      } catch (_) {
        // Keep default English if secure storage is unavailable in tests.
      }
    }
    _loaded = true;
    notifyListeners();
  }

  Future<void> setLanguage(AppLanguage lang) async {
    if (_current == lang && _loaded) return;
    _current = lang;
    _loaded = true;
    notifyListeners();
    if (_vault != null) {
      try {
        await _vault.saveCredential(
          key: kPreferredLanguageVaultKey,
          value: lang.code,
        );
      } catch (_) {
        // Non-fatal in test/headless environments.
      }
    }
  }
}

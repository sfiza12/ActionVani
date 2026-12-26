import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';

import 'database/app_database.dart';
import 'database/session_dao.dart';
import 'services/backend_config.dart';
import 'services/language_service.dart';
import 'services/media_services.dart';
import 'services/security/biometric_service.dart';
import 'services/security/credential_vault.dart';
import 'services/session_service.dart';
import 'ui/screens/auth_screen.dart';
import 'ui/theme/app_theme.dart';

/// Explicit CredentialVault keys managed by the local security UI.
const String kBiometricEnabledVaultKey = 'actionvani.biometric_enabled';
const String kAuthTokenVaultKey = 'actionvani.auth_token';
const List<String> kClearableVaultKeys = <String>[
  'actionvani.local_portal_credential',
  'actionvani.local_user_email',
  kAuthTokenVaultKey,
];

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final vault = CredentialVault();
  await BackendConfig.loadSavedUrl(vault);
  runApp(ActionVaniApp(credentialVault: vault));
}

/// Exposes the application-level services lazily so [AppDatabase] and
/// security services are initialized at most once at the application level.
class ActionVaniSessionScope extends InheritedWidget {
  const ActionVaniSessionScope({
    super.key,
    required SessionService Function() sessionServiceResolver,
    CredentialVault Function()? credentialVaultResolver,
    BiometricService Function()? biometricServiceResolver,
    LanguagePreferencesService Function()? languageServiceResolver,
    required super.child,
  }) : _sessionServiceResolver = sessionServiceResolver,
       _credentialVaultResolver = credentialVaultResolver,
       _biometricServiceResolver = biometricServiceResolver,
       _languageServiceResolver = languageServiceResolver;

  final SessionService Function() _sessionServiceResolver;
  final CredentialVault Function()? _credentialVaultResolver;
  final BiometricService Function()? _biometricServiceResolver;
  final LanguagePreferencesService Function()? _languageServiceResolver;

  SessionService get sessionService => _sessionServiceResolver();
  CredentialVault? get credentialVault => _credentialVaultResolver?.call();
  BiometricService? get biometricService => _biometricServiceResolver?.call();
  LanguagePreferencesService? get languageService => _languageServiceResolver?.call();

  static SessionService? maybeOf(BuildContext context) {
    return context
        .dependOnInheritedWidgetOfExactType<ActionVaniSessionScope>()
        ?.sessionService;
  }

  static CredentialVault? maybeCredentialVaultOf(BuildContext context) {
    return context
        .dependOnInheritedWidgetOfExactType<ActionVaniSessionScope>()
        ?.credentialVault;
  }

  static BiometricService? maybeBiometricServiceOf(BuildContext context) {
    return context
        .dependOnInheritedWidgetOfExactType<ActionVaniSessionScope>()
        ?.biometricService;
  }

  static LanguagePreferencesService? maybeLanguageServiceOf(BuildContext context) {
    return context
        .dependOnInheritedWidgetOfExactType<ActionVaniSessionScope>()
        ?.languageService;
  }

  @override
  bool updateShouldNotify(ActionVaniSessionScope oldWidget) => false;
}

class ActionVaniApp extends StatefulWidget {
  const ActionVaniApp({
    super.key,
    this.databaseFactory,
    this.sessionService,
    this.credentialVault,
    this.biometricService,
  });

  final AppDatabase Function()? databaseFactory;
  final SessionService? sessionService;
  final CredentialVault? credentialVault;
  final BiometricService? biometricService;

  @override
  State<ActionVaniApp> createState() => _ActionVaniAppState();
}

class _ActionVaniAppState extends State<ActionVaniApp> {
  AppDatabase? _database;
  SessionDao? _sessionDao;
  SessionService? _sessionService;
  CredentialVault? _credentialVault;
  BiometricService? _biometricService;
  LanguagePreferencesService? _languageService;
  bool _ownsSessionService = false;

  @override
  void initState() {
    super.initState();
    final vault = _resolveOrCreateCredentialVault();
    unawaited(BackendConfig.loadSavedUrl(vault));
    unawaited(_resolveOrCreateLanguageService().load());
  }

  LanguagePreferencesService _resolveOrCreateLanguageService() {
    return _languageService ??= LanguagePreferencesService(
      vault: _resolveOrCreateCredentialVault(),
    );
  }

  SessionService _resolveOrCreateSessionService() {
    if (_sessionService != null) {
      return _sessionService!;
    }
    if (widget.sessionService != null) {
      _ownsSessionService = false;
      return _sessionService = widget.sessionService!;
    }
    if (!kIsWeb) {
      _database = (widget.databaseFactory ?? AppDatabase.new)();
      _sessionDao = SessionDao(_database!);
    }
    _ownsSessionService = true;
    return _sessionService = SessionService(sessionDao: _sessionDao);
  }

  CredentialVault _resolveOrCreateCredentialVault() {
    return _credentialVault ??= widget.credentialVault ?? CredentialVault();
  }

  BiometricService _resolveOrCreateBiometricService() {
    return _biometricService ??= widget.biometricService ?? BiometricService();
  }

  @override
  void dispose() {
    // Dispose SessionService before closing AppDatabase so no active session
    // continues writing to a closed database.
    if (_ownsSessionService) {
      _sessionService?.dispose();
    }
    final database = _database;
    if (database != null) {
      unawaited(Future<void>.microtask(database.close));
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final langSvc = _resolveOrCreateLanguageService();
    return ActionVaniSessionScope(
      sessionServiceResolver: _resolveOrCreateSessionService,
      credentialVaultResolver: _resolveOrCreateCredentialVault,
      biometricServiceResolver: _resolveOrCreateBiometricService,
      languageServiceResolver: _resolveOrCreateLanguageService,
      child: AnimatedBuilder(
        animation: langSvc,
        builder: (context, _) => MaterialApp(
          title: 'ActionVani',
          debugShowCheckedModeBanner: false,
          locale: Locale(langSvc.code, 'IN'),
          theme: AppTheme.lightTheme,
          home: LoginScreen(authProfileService: AuthProfileService()),
        ),
      ),
    );
  }
}

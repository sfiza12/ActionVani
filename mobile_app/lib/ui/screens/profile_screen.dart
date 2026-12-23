import 'package:flutter/material.dart';

import '../../main.dart';
import '../../services/language_service.dart';
import '../../services/media_services.dart';
import '../../services/security/biometric_service.dart';
import '../../services/security/credential_vault.dart';
import '../widgets/backend_connection_card.dart';
import 'personal_info_screen.dart';

class ProfileScreen extends StatefulWidget {
  const ProfileScreen({
    super.key,
    this.userName = 'Demo User',
    this.email = 'demo@actionvani.app',
    this.onLogout,
    this.biometricService,
    this.credentialVault,
    this.authToken,
    this.authProfileService,
  });

  final String userName;
  final String email;
  final VoidCallback? onLogout;
  final BiometricService? biometricService;
  final CredentialVault? credentialVault;
  final String? authToken;
  final AuthProfileService? authProfileService;

  @override
  State<ProfileScreen> createState() => _ProfileScreenState();
}

class _ProfileScreenState extends State<ProfileScreen> {
  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);
  static const Color secondaryText = Color(0xFF5F6B7A);
  static const Color border = Color(0xFFD8DEE3);

  bool _biometricAvailable = false;
  bool _biometricEnabled = false;
  bool _loadingSecurity = true;
  bool _securityBusy = false;
  bool _initializedSecurity = false;
  VerifiedProfileSummary? _verifiedProfile;
  bool _loadingProfile = false;
  String? _linkedPortalUsername;
  bool _portalBusy = false;

  BiometricService? get _biometricService =>
      widget.biometricService ??
      ActionVaniSessionScope.maybeBiometricServiceOf(context);

  CredentialVault? get _credentialVault =>
      widget.credentialVault ??
      ActionVaniSessionScope.maybeCredentialVaultOf(context);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_initializedSecurity) {
      _initializedSecurity = true;
      _refreshSecurityState();
      _loadVerifiedProfile();
    }
  }

  Future<void> _loadVerifiedProfile() async {
    final token = widget.authToken;
    if (token == null || token.isEmpty) return;
    setState(() => _loadingProfile = true);
    try {
      final service = widget.authProfileService ?? AuthProfileService();
      final summary = await service.getProfile(authToken: token);
      String? portalUser;
      try {
        final portalRes = await service.getPortalAccount(authToken: token);
        final acct = portalRes['account'];
        if (portalRes['linked'] == true && acct is Map<String, dynamic>) {
          portalUser = acct['portal_username'] as String?;
        }
      } catch (_) {}
      if (!mounted) return;
      setState(() {
        _verifiedProfile = summary;
        _linkedPortalUsername = portalUser;
        _loadingProfile = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _loadingProfile = false);
    }
  }

  Future<void> _refreshSecurityState() async {
    final bio = _biometricService;
    final vault = _credentialVault;
    if (bio == null || vault == null) {
      if (mounted) {
        setState(() {
          _biometricAvailable = false;
          _biometricEnabled = false;
          _loadingSecurity = false;
        });
      }
      return;
    }

    try {
      final available = await bio.isBiometricAvailable();
      final flag = await vault.readCredential(key: kBiometricEnabledVaultKey);
      if (!mounted) return;
      setState(() {
        _biometricAvailable = available;
        _biometricEnabled = available && flag == 'true';
        _loadingSecurity = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _biometricAvailable = false;
        _biometricEnabled = false;
        _loadingSecurity = false;
      });
    }
  }

  void _showSnack(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), behavior: SnackBarBehavior.floating),
    );
  }

  Future<void> _toggleBiometricUnlock(bool enable) async {
    final bio = _biometricService;
    final vault = _credentialVault;
    if (bio == null || vault == null || _securityBusy) return;

    setState(() => _securityBusy = true);
    try {
      if (enable) {
        if (!_biometricAvailable) {
          _showSnack('Biometric authentication is unavailable on this device.');
          return;
        }
        final authenticated = await bio.authenticate(
          localizedReason: 'Confirm biometrics to enable local app unlock',
        );
        if (!mounted) return;
        if (!authenticated) {
          _showSnack(
            'Biometric authentication was cancelled or failed. Setting not enabled.',
          );
          return;
        }
        await vault.saveCredential(
          key: kBiometricEnabledVaultKey,
          value: 'true',
        );
        if (!mounted) return;
        setState(() => _biometricEnabled = true);
        _showSnack('Biometric app unlock enabled on this device.');
      } else {
        await vault.saveCredential(
          key: kBiometricEnabledVaultKey,
          value: 'false',
        );
        if (!mounted) return;
        setState(() => _biometricEnabled = false);
        _showSnack('Biometric app unlock disabled.');
      }
    } catch (_) {
      _showSnack('Could not update biometric setting safely.');
    } finally {
      if (mounted) {
        setState(() => _securityBusy = false);
      }
    }
  }

  Future<void> _testBiometricAuthentication() async {
    final bio = _biometricService;
    if (bio == null || _securityBusy) return;
    setState(() => _securityBusy = true);
    try {
      final result = await bio.authenticate(
        localizedReason: 'Test biometric authentication for ActionVani',
      );
      if (!mounted) return;
      _showSnack(
        result
            ? 'Biometric authentication succeeded.'
            : 'Biometric authentication failed or was cancelled.',
      );
    } catch (_) {
      _showSnack('Biometric authentication could not be completed.');
    } finally {
      if (mounted) {
        setState(() => _securityBusy = false);
      }
    }
  }

  Future<void> _confirmClearCredentials() async {
    final vault = _credentialVault;
    if (vault == null || _securityBusy) return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: const Text('Clear saved credentials?'),
        content: const Text(
          'This will permanently delete locally saved portal credentials '
          'and local account email on this device. Your biometric unlock '
          'preference, application drafts, and session history will not be '
          'deleted.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFFD94B3D),
              foregroundColor: Colors.white,
            ),
            child: const Text('Clear Credentials'),
          ),
        ],
      ),
    );

    if (confirmed != true || !mounted) return;

    setState(() => _securityBusy = true);
    try {
      for (final key in kClearableVaultKeys) {
        await vault.deleteCredential(key: key);
      }
      if (!mounted) return;
      _showSnack('Saved local credentials cleared.');
    } catch (_) {
      _showSnack('Could not clear saved credentials.');
    } finally {
      if (mounted) {
        setState(() => _securityBusy = false);
      }
    }
  }

  Future<void> _confirmLogout(BuildContext context) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: const Text('Logout?'),
        content: const Text('Are you sure you want to log out of ActionVani?'),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: navy,
              foregroundColor: Colors.white,
            ),
            child: const Text('Logout'),
          ),
        ],
      ),
    );

    if (confirmed == true && context.mounted) {
      if (widget.onLogout != null) {
        widget.onLogout!();
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Logout navigation is not connected yet.'),
          ),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final availabilityText = _loadingSecurity
        ? 'Checking device support…'
        : (_biometricAvailable
              ? 'Available on this device'
              : 'Unavailable on this device');

    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        title: const Text(
          'Profile & Settings',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        backgroundColor: background,
        foregroundColor: navy,
        elevation: 0,
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            // Profile header
            Container(
              padding: const EdgeInsets.all(24),
              decoration: BoxDecoration(
                gradient: const LinearGradient(
                  colors: [Color(0xFF34495E), Color(0xFF506B80)],
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                ),
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(
                children: [
                  Container(
                    width: 84,
                    height: 84,
                    decoration: BoxDecoration(
                      color: Colors.white.withValues(alpha: 0.15),
                      shape: BoxShape.circle,
                      border: Border.all(
                        color: Colors.white.withValues(alpha: 0.5),
                        width: 2,
                      ),
                    ),
                    child: const Icon(
                      Icons.person_rounded,
                      color: Colors.white,
                      size: 45,
                    ),
                  ),
                  const SizedBox(height: 16),
                  Text(
                    widget.userName,
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 23,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    widget.email,
                    style: const TextStyle(
                      color: Color(0xFFE1E8ED),
                      fontSize: 14,
                    ),
                  ),
                  const SizedBox(height: 16),
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 13,
                      vertical: 7,
                    ),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFFF3D6),
                      borderRadius: BorderRadius.circular(20),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(
                          Icons.science_outlined,
                          size: 15,
                          color: Color(0xFF795516),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          widget.authToken != null
                              ? 'AUTHENTICATED ACCOUNT'
                              : 'DEMO ACCOUNT',
                          style: const TextStyle(
                            color: Color(0xFF795516),
                            fontSize: 11,
                            fontWeight: FontWeight.w800,
                            letterSpacing: 0.5,
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),

            if (widget.authToken != null) ...[
              const SizedBox(height: 18),
              Container(
                padding: const EdgeInsets.all(18),
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(20),
                  border: Border.all(color: border),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        const Expanded(
                          child: Text(
                            'Verified Applicant Profile',
                            style: TextStyle(
                              fontSize: 16,
                              fontWeight: FontWeight.w700,
                              color: navy,
                            ),
                          ),
                        ),
                        IconButton(
                          onPressed: _loadingProfile
                              ? null
                              : _loadVerifiedProfile,
                          icon: const Icon(Icons.refresh),
                          tooltip: 'Refresh Profile',
                        ),
                      ],
                    ),
                    if (_loadingProfile)
                      const LinearProgressIndicator()
                    else if (_verifiedProfile == null ||
                        _verifiedProfile!.fields.isEmpty)
                      const Text(
                        'Upload and verify documents in the Documents tab to populate your profile.',
                        style: TextStyle(color: secondaryText, fontSize: 13),
                      )
                    else ...[
                      for (final entry in _verifiedProfile!.fields.entries)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 4),
                          child: Row(
                            children: [
                              Expanded(
                                flex: 2,
                                child: Text(
                                  entry.key.toUpperCase(),
                                  style: const TextStyle(
                                    fontSize: 12,
                                    fontWeight: FontWeight.w600,
                                    color: dustyBlue,
                                  ),
                                ),
                              ),
                              Expanded(
                                flex: 3,
                                child: Text(
                                  entry.value,
                                  style: const TextStyle(fontSize: 14),
                                ),
                              ),
                            ],
                          ),
                        ),
                    ],
                  ],
                ),
              ),
            ],

            const SizedBox(height: 28),

            _buildSectionTitle('Account'),
            const SizedBox(height: 12),

            _settingsCard(
              icon: Icons.person_outline_rounded,
              title: 'Personal information',
              subtitle: widget.authToken != null && widget.authToken!.isNotEmpty
                  ? 'View and edit your applicant details'
                  : 'Sign in to edit personal information',
              onTap: () {
                final token = widget.authToken;
                if (token != null && token.isNotEmpty) {
                  Navigator.push(
                    context,
                    MaterialPageRoute(
                      builder: (_) => PersonalInfoScreen(
                        authToken: token,
                        userName: widget.userName,
                        email: widget.email,
                        authProfileService: widget.authProfileService,
                      ),
                    ),
                  ).then((_) => _loadVerifiedProfile());
                } else {
                  _showInfo(
                    context,
                    'Personal information',
                    'Sign in with your ActionVani account to view and edit personal information.',
                  );
                }
              },
            ),

            Builder(
              builder: (context) {
                final langSvc = ActionVaniSessionScope.maybeLanguageServiceOf(context);
                return _settingsCard(
                  icon: Icons.language_rounded,
                  title: 'Language',
                  subtitle: langSvc?.displayName ?? 'English',
                  onTap: () => _showLanguageDialog(context),
                );
              },
            ),

            const SizedBox(height: 26),

            _buildSectionTitle('Security & Biometrics'),
            const SizedBox(height: 12),

            Card(
              color: Colors.white,
              elevation: 0,
              margin: const EdgeInsets.only(bottom: 10),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(17),
                side: const BorderSide(color: border),
              ),
              child: ListTile(
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 7,
                ),
                leading: Container(
                  width: 46,
                  height: 46,
                  decoration: BoxDecoration(
                    color: const Color(0xFFE6EFF2),
                    borderRadius: BorderRadius.circular(13),
                  ),
                  child: const Icon(
                    Icons.fingerprint_rounded,
                    color: dustyBlue,
                    size: 23,
                  ),
                ),
                title: const Text(
                  'Biometric availability',
                  style: TextStyle(fontWeight: FontWeight.w600, color: navy),
                ),
                subtitle: Text(
                  availabilityText,
                  style: const TextStyle(color: secondaryText, fontSize: 13),
                ),
              ),
            ),

            Card(
              color: Colors.white,
              elevation: 0,
              margin: const EdgeInsets.only(bottom: 10),
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(17),
                side: const BorderSide(color: border),
              ),
              child: SwitchListTile(
                contentPadding: const EdgeInsets.symmetric(
                  horizontal: 16,
                  vertical: 4,
                ),
                secondary: Container(
                  width: 46,
                  height: 46,
                  decoration: BoxDecoration(
                    color: const Color(0xFFE6EFF2),
                    borderRadius: BorderRadius.circular(13),
                  ),
                  child: const Icon(
                    Icons.lock_open_rounded,
                    color: dustyBlue,
                    size: 23,
                  ),
                ),
                title: const Text(
                  'Biometric app unlock',
                  style: TextStyle(fontWeight: FontWeight.w600, color: navy),
                ),
                subtitle: const Text(
                  'Local unlock on this device only',
                  style: TextStyle(color: secondaryText, fontSize: 13),
                ),
                value: _biometricEnabled,
                onChanged:
                    (_loadingSecurity || _securityBusy || !_biometricAvailable)
                    ? null
                    : _toggleBiometricUnlock,
              ),
            ),

            _settingsCard(
              icon: Icons.verified_user_outlined,
              title: 'Test biometric authentication',
              subtitle: 'Verify device biometric prompt',
              onTap: _testBiometricAuthentication,
            ),

            _settingsCard(
              icon: Icons.delete_outline_rounded,
              title: 'Clear saved credentials',
              subtitle: 'Delete locally stored portal credentials',
              onTap: _confirmClearCredentials,
            ),

            const SizedBox(height: 20),
            _buildSectionTitle('Scholarship Portal Account'),
            const SizedBox(height: 12),
            Card(
              elevation: 0,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(18),
                side: const BorderSide(color: border),
              ),
              child: ListTile(
                leading: CircleAvatar(
                  backgroundColor: _linkedPortalUsername != null
                      ? const Color(0xFFE6F4EA)
                      : const Color(0xFFF1F4F9),
                  child: Icon(
                    _linkedPortalUsername != null
                        ? Icons.link_rounded
                        : Icons.link_off_rounded,
                    color: _linkedPortalUsername != null
                        ? const Color(0xFF137333)
                        : navy,
                  ),
                ),
                title: Text(
                  _linkedPortalUsername != null
                      ? 'Connected: $_linkedPortalUsername'
                      : 'Not connected to NSSAP',
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                    color: navy,
                  ),
                ),
                subtitle: Text(
                  _linkedPortalUsername != null
                      ? 'Your ActionVani account is linked to this NSSAP username.'
                      : 'Sign in or create an NSSAP account during scholarship workflow.',
                ),
                trailing: (_linkedPortalUsername != null &&
                        widget.authToken != null &&
                        !_portalBusy)
                    ? TextButton(
                        onPressed: () async {
                          setState(() => _portalBusy = true);
                          try {
                            final svc =
                                widget.authProfileService ?? AuthProfileService();
                            await svc.unlinkPortalAccount(
                              authToken: widget.authToken!,
                            );
                            if (mounted) {
                              setState(() => _linkedPortalUsername = null);
                              _showSnack('Portal account disconnected.');
                            }
                          } catch (_) {
                            _showSnack('Could not disconnect portal account.');
                          } finally {
                            if (mounted) setState(() => _portalBusy = false);
                          }
                        },
                        child: const Text('Disconnect'),
                      )
                    : (widget.authToken != null && widget.authToken!.isNotEmpty
                        ? TextButton(
                            onPressed: _portalBusy
                                ? null
                                : () => _showLinkPortalDialog(context),
                            child: const Text('Connect'),
                          )
                        : null),
              ),
            ),

            const SizedBox(height: 26),

            _buildSectionTitle('Backend Connection'),
            const SizedBox(height: 12),

            BackendConnectionCard(
              sessionService: ActionVaniSessionScope.maybeOf(context),
              credentialVault: _credentialVault,
              isAuthenticated:
                  widget.authToken != null && widget.authToken!.isNotEmpty,
              onOriginChangedRequireReauth: widget.onLogout != null
                  ? () async {
                      widget.onLogout!();
                    }
                  : null,
            ),

            const SizedBox(height: 26),

            _buildSectionTitle('About ActionVani'),
            const SizedBox(height: 12),

            _settingsCard(
              icon: Icons.info_outline_rounded,
              title: 'About ActionVani',
              subtitle: 'Voice-assisted form filling',
              onTap: () => _showInfo(
                context,
                'About ActionVani',
                'ActionVani aims to make digital application '
                    'forms easier to understand and complete '
                    'through voice-based interaction.',
              ),
            ),

            _settingsCard(
              icon: Icons.shield_outlined,
              title: 'Privacy & security',
              subtitle: 'Encrypted local storage and explicit consent',
              onTap: () => _showInfo(
                context,
                'Privacy & security',
                'ActionVani stores session tokens in encrypted device storage, '
                    'requires explicit user consent before portal submission, '
                    'and protects banking and authentication credentials.',
              ),
            ),

            const SizedBox(height: 22),

            // Account mode notice
            Container(
              padding: const EdgeInsets.all(16),
              decoration: BoxDecoration(
                color: widget.authToken == null
                    ? const Color(0xFFFFF4DF)
                    : const Color(0xFFE6F4EA),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(
                  color: widget.authToken == null
                      ? const Color(0xFFFFE0A3)
                      : const Color(0xFFA8DAB5),
                ),
              ),
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(
                    widget.authToken == null
                        ? Icons.warning_amber_rounded
                        : Icons.verified_user_outlined,
                    color: widget.authToken == null
                        ? const Color(0xFF9A6700)
                        : const Color(0xFF137333),
                    size: 21,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      widget.authToken == null
                          ? 'Demo Mode: Not signed in to an authenticated backend account.'
                          : 'Authenticated Account: Your profile, documents, and portal receipts are persisted per user on the ActionVani backend.',
                      style: TextStyle(
                        color: widget.authToken == null
                            ? const Color(0xFF795400)
                            : const Color(0xFF137333),
                        fontSize: 13,
                        height: 1.5,
                      ),
                    ),
                  ),
                ],
              ),
            ),

            const SizedBox(height: 24),

            // Logout
            SizedBox(
              height: 54,
              child: OutlinedButton.icon(
                onPressed: () => _confirmLogout(context),
                icon: const Icon(Icons.logout_rounded),
                label: const Text(
                  'Logout',
                  style: TextStyle(fontWeight: FontWeight.w600),
                ),
                style: OutlinedButton.styleFrom(
                  foregroundColor: const Color(0xFFD94B3D),
                  side: const BorderSide(color: Color(0xFFD94B3D)),
                  shape: RoundedRectangleBorder(
                    borderRadius: BorderRadius.circular(16),
                  ),
                ),
              ),
            ),

            const SizedBox(height: 20),

            const Center(
              child: Text(
                'ActionVani • Citizen Assistant',
                style: TextStyle(color: secondaryText, fontSize: 12),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildSectionTitle(String title) {
    return Text(
      title,
      style: const TextStyle(
        color: navy,
        fontSize: 18,
        fontWeight: FontWeight.w700,
      ),
    );
  }

  Widget _settingsCard({
    required IconData icon,
    required String title,
    required String subtitle,
    required VoidCallback onTap,
  }) {
    return Card(
      color: Colors.white,
      elevation: 0,
      margin: const EdgeInsets.only(bottom: 10),
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.circular(17),
        side: const BorderSide(color: border),
      ),
      child: ListTile(
        contentPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 7),
        leading: Container(
          width: 46,
          height: 46,
          decoration: BoxDecoration(
            color: const Color(0xFFE6EFF2),
            borderRadius: BorderRadius.circular(13),
          ),
          child: Icon(icon, color: dustyBlue, size: 23),
        ),
        title: Text(
          title,
          style: const TextStyle(fontWeight: FontWeight.w600, color: navy),
        ),
        subtitle: Text(
          subtitle,
          style: const TextStyle(color: secondaryText, fontSize: 13),
        ),
        trailing: const Icon(Icons.chevron_right_rounded, color: dustyBlue),
        onTap: onTap,
      ),
    );
  }

  void _showInfo(BuildContext context, String title, String message) {
    showDialog<void>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        title: Text(title),
        content: Text(message),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext),
            child: const Text('Close'),
          ),
        ],
      ),
    );
  }

  Future<void> _showLinkPortalDialog(BuildContext context) async {
    final token = widget.authToken;
    if (token == null || token.isEmpty) return;
    final ctrl = TextEditingController();
    final username = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Connect NSSAP Portal Account'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Enter your NSSAP portal username to associate it with your ActionVani account. Your portal password is never stored.',
              style: TextStyle(fontSize: 13),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: ctrl,
              decoration: const InputDecoration(
                labelText: 'NSSAP Portal Username',
                hintText: 'e.g. priya.sharma',
              ),
            ),
          ],
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(ctx),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(ctx, ctrl.text.trim()),
            child: const Text('Connect'),
          ),
        ],
      ),
    );
    ctrl.dispose();
    if (username == null || username.isEmpty || !mounted) return;
    setState(() => _portalBusy = true);
    try {
      final service = widget.authProfileService ?? AuthProfileService();
      await service.linkPortalAccount(
        authToken: token,
        portalUsername: username,
      );
      if (!mounted) return;
      setState(() {
        _linkedPortalUsername = username;
        _portalBusy = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _portalBusy = false);
      _showInfo(context, 'Portal Connection Failed', 'Could not connect NSSAP portal account.');
    }
  }

  void _showLanguageDialog(BuildContext context) {
    final langSvc = ActionVaniSessionScope.maybeLanguageServiceOf(context);
    AppLanguage selected = langSvc?.current ?? AppLanguage.english;
    showDialog<void>(
      context: context,
      builder: (dialogContext) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
          title: const Text('Choose preferred language'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Configures speech recognition, voice replies, and backend request language. Full UI translation is scheduled for Phase 6.',
                style: TextStyle(fontSize: 12, color: secondaryText),
              ),
              const SizedBox(height: 8),
              RadioGroup<AppLanguage>(
                groupValue: selected,
                onChanged: (v) {
                  if (v != null) setDialogState(() => selected = v);
                },
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    for (final lang in AppLanguage.values)
                      RadioListTile<AppLanguage>(
                        dense: true,
                        title: Text(lang.displayName),
                        value: lang,
                      ),
                  ],
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogContext),
              child: const Text('Cancel'),
            ),
            ElevatedButton(
              onPressed: () async {
                await langSvc?.setLanguage(selected);
                if (!dialogContext.mounted) return;
                Navigator.pop(dialogContext);
                if (mounted) {
                  setState(() {});
                }
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
  }
}

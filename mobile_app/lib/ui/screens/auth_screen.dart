import 'onboarding_screen.dart';

import 'package:flutter/material.dart';

import '../../main.dart';
import '../../services/backend_config.dart';
import '../../services/media_services.dart';
import '../../services/security/biometric_service.dart';
import '../../services/security/credential_vault.dart';
import '../widgets/backend_connection_card.dart';
import 'document_profile_screen.dart';
import 'main_navigation_screen.dart';

class LoginScreen extends StatefulWidget {
  const LoginScreen({
    super.key,
    this.biometricService,
    this.credentialVault,
    this.authProfileService,
  });

  final BiometricService? biometricService;
  final CredentialVault? credentialVault;
  final AuthProfileService? authProfileService;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _formKey = GlobalKey<FormState>();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();

  bool _hidePassword = true;
  bool _biometricUnlockAvailable = false;
  bool _biometricBusy = false;
  bool _loginBusy = false;
  bool _checkedBiometrics = false;

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);

  BiometricService? get _biometricService =>
      widget.biometricService ??
      ActionVaniSessionScope.maybeBiometricServiceOf(context);

  CredentialVault? get _credentialVault =>
      widget.credentialVault ??
      ActionVaniSessionScope.maybeCredentialVaultOf(context);

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    if (!_checkedBiometrics) {
      _checkedBiometrics = true;
      _loadBiometricAvailability();
    }
  }

  Future<void> _loadBiometricAvailability() async {
    final bio = _biometricService;
    final vault = _credentialVault;
    if (bio == null || vault == null) return;
    try {
      final available = await bio.isBiometricAvailable();
      final enabledFlag = await vault.readCredential(
        key: kBiometricEnabledVaultKey,
      );
      if (!mounted) return;
      setState(() {
        _biometricUnlockAvailable = available && enabledFlag == 'true';
      });
    } catch (_) {
      if (!mounted) return;
      setState(() => _biometricUnlockAvailable = false);
    }
  }

  @override
  void dispose() {
    _passwordController.clear();
    _emailController.dispose();
    _passwordController.dispose();
    super.dispose();
  }

  void _showSafeMessage(String message) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text(message), behavior: SnackBarBehavior.floating),
    );
  }

  Future<void> _login() async {
    if (!_formKey.currentState!.validate() || _loginBusy) return;

    final authService = widget.authProfileService;
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    // Clear password from controller immediately after reading it.
    _passwordController.clear();

    if (authService == null) {
      // DEMO AUTHENTICATION ONLY (preserved for offline/widget tests).
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(builder: (context) => const MainNavigationScreen()),
      );
      return;
    }

    setState(() => _loginBusy = true);
    try {
      final session = await authService.login(email: email, password: password);
      final vault = _credentialVault;
      if (vault != null) {
        await vault.saveCredential(
          key: kAuthTokenVaultKey,
          value: session.token,
        );
        await vault.saveCredential(
          key: 'actionvani.local_user_email',
          value: session.email,
        );
      }
      if (!mounted) return;
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(
          builder: (context) => MainNavigationScreen(
            authToken: session.token,
            userName: session.fullName,
            userEmail: session.email,
            authProfileService: authService,
          ),
        ),
      );
    } catch (e) {
      _showSafeMessage(e.toString().replaceFirst('Bad state: ', ''));
    } finally {
      if (mounted) setState(() => _loginBusy = false);
    }
  }

  Future<void> _unlockWithBiometrics() async {
    final bio = _biometricService;
    if (bio == null || _biometricBusy) return;
    setState(() => _biometricBusy = true);
    try {
      // Local ActionVani app unlock only; does not authenticate any backend or portal.
      final authenticated = await bio.authenticate(
        localizedReason: 'Unlock ActionVani on this device',
      );
      if (!mounted) return;
      if (authenticated) {
        _passwordController.clear();
        String? savedToken;
        final vault = _credentialVault;
        if (vault != null) {
          savedToken = await vault.readCredential(key: kAuthTokenVaultKey);
        }
        if (savedToken == null || savedToken.trim().isEmpty) {
          _showSafeMessage(
            'No saved session token found. Please sign in with your email and password.',
          );
          return;
        }
        final authService = widget.authProfileService;
        if (authService == null) {
          _showSafeMessage(
            'Backend authentication service is unavailable. Please sign in with your password.',
          );
          return;
        }
        try {
          final session = await authService.validateToken(authToken: savedToken);
          if (!mounted) return;
          Navigator.pushReplacement(
            context,
            MaterialPageRoute(
              builder: (context) => MainNavigationScreen(
                authToken: session.token,
                userName: session.fullName,
                userEmail: session.email,
                authProfileService: authService,
              ),
            ),
          );
        } catch (e) {
          final msg = e.toString();
          if (msg.contains('401') ||
              msg.toLowerCase().contains('expired') ||
              msg.toLowerCase().contains('invalid')) {
            if (vault != null) {
              await vault.deleteCredential(key: kAuthTokenVaultKey);
            }
            _showSafeMessage(
              'Your saved session has expired or was revoked. Please sign in with your password.',
            );
          } else {
            _showSafeMessage(
              'Could not verify saved session with the backend. Check connection and try again.',
            );
          }
        }
      } else {
        _showSafeMessage('Biometric unlock was cancelled or not recognized.');
      }
    } catch (_) {
      _showSafeMessage('Biometric unlock could not be completed.');
    } finally {
      if (mounted) {
        setState(() => _biometricBusy = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: background,
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const SizedBox(height: 20),

                    // Logo / branding
                    Center(
                      child: Container(
                        width: 82,
                        height: 82,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          color: navy,
                          borderRadius: BorderRadius.circular(24),
                        ),
                        child: const Icon(
                          Icons.record_voice_over_rounded,
                          color: Colors.white,
                          size: 42,
                        ),
                      ),
                    ),

                    const SizedBox(height: 20),

                    const Text(
                      'ActionVani',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        fontSize: 30,
                        fontWeight: FontWeight.bold,
                        color: navy,
                      ),
                    ),

                    const SizedBox(height: 8),

                    const Text(
                      'Your voice. Your applications. Made simple.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Color(0xFF5F6B7A), fontSize: 15),
                    ),

                    const SizedBox(height: 20),

                    // Demo mode label
                    if (widget.authProfileService == null)
                      Container(
                        padding: const EdgeInsets.symmetric(
                          vertical: 10,
                          horizontal: 14,
                        ),
                        decoration: BoxDecoration(
                          color: const Color(0xFFFFF3D6),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: const Color(0xFFE7A23C)),
                        ),
                        child: const Text(
                          'DEMO MODE — Authentication is not connected.',
                          textAlign: TextAlign.center,
                          style: TextStyle(
                            color: Color(0xFF795516),
                            fontWeight: FontWeight.w600,
                            fontSize: 12,
                          ),
                        ),
                      ),

                    const SizedBox(height: 28),

                    const Text(
                      'Welcome back',
                      style: TextStyle(
                        fontSize: 24,
                        fontWeight: FontWeight.bold,
                        color: Color(0xFF1F2A37),
                      ),
                    ),

                    const SizedBox(height: 8),

                    const Text(
                      'Login to continue to ActionVani.',
                      style: TextStyle(color: Color(0xFF5F6B7A)),
                    ),

                    const SizedBox(height: 24),

                    // Email field
                    TextFormField(
                      controller: _emailController,
                      keyboardType: TextInputType.emailAddress,
                      textInputAction: TextInputAction.next,
                      decoration: InputDecoration(
                        labelText: 'Email address',
                        hintText: 'you@example.com',
                        prefixIcon: const Icon(Icons.email_outlined),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.trim().isEmpty) {
                          return 'Please enter your email';
                        }

                        if (!RegExp(r'^[\w\.-]+@[\w\.-]+\.\w+$')
                            .hasMatch(value.trim())) {
                          return 'Enter a valid email address';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 16),

                    // Password field
                    TextFormField(
                      controller: _passwordController,
                      obscureText: _hidePassword,
                      textInputAction: TextInputAction.done,
                      onFieldSubmitted: (_) => _login(),
                      decoration: InputDecoration(
                        labelText: 'Password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          onPressed: () {
                            setState(() {
                              _hidePassword = !_hidePassword;
                            });
                          },
                          icon: Icon(
                            _hidePassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.isEmpty) {
                          return 'Please enter your password';
                        }

                        if (value.length < 6) {
                          return 'Password must be at least 6 characters';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 24),

                    // Login button
                    SizedBox(
                      height: 54,
                      child: ElevatedButton(
                        onPressed: _loginBusy ? null : _login,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: navy,
                          foregroundColor: Colors.white,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                        ),
                        child: _loginBusy
                            ? const SizedBox(
                                width: 22,
                                height: 22,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2.5,
                                  color: Colors.white,
                                ),
                              )
                            : const Text(
                                'Login',
                                style: TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                      ),
                    ),

                    if (_biometricUnlockAvailable) ...[
                      const SizedBox(height: 12),
                      SizedBox(
                        height: 52,
                        child: OutlinedButton.icon(
                          onPressed: _biometricBusy
                              ? null
                              : _unlockWithBiometrics,
                          icon: const Icon(Icons.fingerprint_rounded),
                          label: const Text(
                            'Unlock with Biometrics',
                            style: TextStyle(
                              fontSize: 15,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                          style: OutlinedButton.styleFrom(
                            foregroundColor: navy,
                            side: const BorderSide(color: dustyBlue),
                            shape: RoundedRectangleBorder(
                              borderRadius: BorderRadius.circular(14),
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(height: 6),
                      const Text(
                        'Local app unlock on this device only.',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          color: Color(0xFF5F6B7A),
                          fontSize: 12,
                        ),
                      ),
                    ],

                    const SizedBox(height: 20),

                    // Signup navigation
                    Wrap(
                      alignment: WrapAlignment.center,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        const Text(
                          "Don't have an account? ",
                          style: TextStyle(color: Color(0xFF5F6B7A)),
                        ),
                        TextButton(
                          onPressed: () {
                            Navigator.push(
                              context,
                              MaterialPageRoute(
                                builder: (context) => SignupScreen(
                                  authProfileService: widget.authProfileService,
                                  credentialVault: _credentialVault,
                                ),
                              ),
                            );
                          },
                          child: const Text(
                            'Sign up',
                            style: TextStyle(
                              color: dustyBlue,
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                      ],
                    ),

                    const SizedBox(height: 16),

                    ValueListenableBuilder<String>(
                      valueListenable: BackendConfig.notifier,
                      builder: (context, _, _) {
                        return TextButton.icon(
                          key: const Key('login-configure-backend-btn'),
                          onPressed: () {
                            showModalBottomSheet<void>(
                              context: context,
                              isScrollControlled: true,
                              builder: (sheetCtx) => Padding(
                                padding: EdgeInsets.fromLTRB(
                                  16,
                                  16,
                                  16,
                                  MediaQuery.viewInsetsOf(sheetCtx).bottom + 20,
                                ),
                                child: SingleChildScrollView(
                                  child: BackendConnectionCard(
                                    credentialVault: _credentialVault,
                                  ),
                                ),
                              ),
                            );
                          },
                          icon: const Icon(Icons.dns_outlined, size: 18),
                          label: Text(
                            'Backend: ${BackendConfig.currentHost}:${BackendConfig.currentPort} · Configure',
                            style: const TextStyle(fontSize: 12),
                          ),
                        );
                      },
                    ),

                    const SizedBox(height: 12),

                    const Text(
                      'ActionVani helps you understand and complete '
                      'application forms using simple voice interaction.',
                      textAlign: TextAlign.center,
                      style: TextStyle(color: Color(0xFF5F6B7A), fontSize: 13),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

// ------------------------------------------------------------
// SIGNUP SCREEN
// ------------------------------------------------------------

class SignupScreen extends StatefulWidget {
  const SignupScreen({
    super.key,
    this.authProfileService,
    this.credentialVault,
  });

  final AuthProfileService? authProfileService;
  final CredentialVault? credentialVault;

  @override
  State<SignupScreen> createState() => _SignupScreenState();
}

class _SignupScreenState extends State<SignupScreen> {
  final _formKey = GlobalKey<FormState>();

  final _nameController = TextEditingController();
  final _emailController = TextEditingController();
  final _passwordController = TextEditingController();
  final _confirmPasswordController = TextEditingController();

  bool _hidePassword = true;
  bool _hideConfirmPassword = true;
  bool _busy = false;

  static const Color navy = Color(0xFF34495E);
  static const Color background = Color(0xFFEFF2F2);

  @override
  void dispose() {
    _nameController.dispose();
    _emailController.dispose();
    _passwordController.clear();
    _confirmPasswordController.clear();
    _passwordController.dispose();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  Future<void> _signup() async {
    if (!_formKey.currentState!.validate() || _busy) return;

    final authService = widget.authProfileService;
    final fullName = _nameController.text.trim();
    final email = _emailController.text.trim();
    final password = _passwordController.text;
    _passwordController.clear();
    _confirmPasswordController.clear();

    if (authService == null) {
      // DEMO ONLY:
      // No real account is created or stored.
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(builder: (context) => const OnboardingScreen()),
      );
      return;
    }

    final vault =
        widget.credentialVault ??
        ActionVaniSessionScope.maybeCredentialVaultOf(context);
    setState(() => _busy = true);
    try {
      final session = await authService.register(
        email: email,
        fullName: fullName,
        password: password,
      );
      if (vault != null) {
        await vault.saveCredential(
          key: kAuthTokenVaultKey,
          value: session.token,
        );
        await vault.saveCredential(
          key: 'actionvani.local_user_email',
          value: session.email,
        );
      }
      if (!mounted) return;
      Navigator.pushReplacement(
        context,
        MaterialPageRoute(
          builder: (context) => DocumentProfileScreen(
            authToken: session.token,
            authProfileService: authService,
            onStartScholarshipWorkflow: () {
              Navigator.pushReplacement(
                context,
                MaterialPageRoute(
                  builder: (context) => MainNavigationScreen(
                    authToken: session.token,
                    userName: session.fullName,
                    userEmail: session.email,
                    authProfileService: authService,
                  ),
                ),
              );
            },
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(e.toString().replaceFirst('Bad state: ', '')),
          behavior: SnackBarBehavior.floating,
        ),
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        backgroundColor: background,
        foregroundColor: navy,
        elevation: 0,
        title: const Text('Create account'),
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: Center(
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 440),
              child: Form(
                key: _formKey,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const SizedBox(height: 8),

                    const Text(
                      'Join ActionVani',
                      style: TextStyle(
                        fontSize: 26,
                        fontWeight: FontWeight.bold,
                        color: navy,
                      ),
                    ),

                    const SizedBox(height: 8),

                    const Text(
                      'Create an app account to get started.',
                      style: TextStyle(color: Color(0xFF5F6B7A)),
                    ),

                    const SizedBox(height: 20),

                    // Mode notice
                    Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: widget.authProfileService == null
                            ? const Color(0xFFFFF3D6)
                            : const Color(0xFFE6F4EA),
                        borderRadius: BorderRadius.circular(12),
                        border: Border.all(
                          color: widget.authProfileService == null
                              ? const Color(0xFFE7A23C)
                              : const Color(0xFFA8DAB5),
                        ),
                      ),
                      child: Text(
                        widget.authProfileService == null
                            ? 'DEMO MODE — Backend authentication is not connected.'
                            : 'Your account will be securely created and stored on the ActionVani backend.',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          color: widget.authProfileService == null
                              ? const Color(0xFF795516)
                              : const Color(0xFF137333),
                          fontWeight: FontWeight.w600,
                          fontSize: 12,
                        ),
                      ),
                    ),

                    const SizedBox(height: 24),

                    // Name
                    TextFormField(
                      controller: _nameController,
                      textCapitalization: TextCapitalization.words,
                      textInputAction: TextInputAction.next,
                      decoration: InputDecoration(
                        labelText: 'Full name',
                        prefixIcon: const Icon(Icons.person_outline),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.trim().isEmpty) {
                          return 'Please enter your name';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 16),

                    // Email
                    TextFormField(
                      controller: _emailController,
                      keyboardType: TextInputType.emailAddress,
                      textInputAction: TextInputAction.next,
                      decoration: InputDecoration(
                        labelText: 'Email address',
                        prefixIcon: const Icon(Icons.email_outlined),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.trim().isEmpty) {
                          return 'Please enter your email';
                        }

                        if (!RegExp(r'^[\w\.-]+@[\w\.-]+\.\w+$')
                            .hasMatch(value.trim())) {
                          return 'Enter a valid email address';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 16),

                    // Password
                    TextFormField(
                      controller: _passwordController,
                      obscureText: _hidePassword,
                      textInputAction: TextInputAction.next,
                      decoration: InputDecoration(
                        labelText: 'Password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          onPressed: () {
                            setState(() {
                              _hidePassword = !_hidePassword;
                            });
                          },
                          icon: Icon(
                            _hidePassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.isEmpty) {
                          return 'Please create a password';
                        }

                        if (value.length < 8) {
                          return 'Use at least 8 characters';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 16),

                    // Confirm password
                    TextFormField(
                      controller: _confirmPasswordController,
                      obscureText: _hideConfirmPassword,
                      textInputAction: TextInputAction.done,
                      onFieldSubmitted: (_) => _signup(),
                      decoration: InputDecoration(
                        labelText: 'Confirm password',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          onPressed: () {
                            setState(() {
                              _hideConfirmPassword = !_hideConfirmPassword;
                            });
                          },
                          icon: Icon(
                            _hideConfirmPassword
                                ? Icons.visibility_outlined
                                : Icons.visibility_off_outlined,
                          ),
                        ),
                        filled: true,
                        fillColor: Colors.white,
                        border: OutlineInputBorder(
                          borderRadius: BorderRadius.circular(14),
                        ),
                      ),
                      validator: (value) {
                        if (value == null || value.isEmpty) {
                          return 'Please confirm your password';
                        }

                        if (value != _passwordController.text) {
                          return 'Passwords do not match';
                        }

                        return null;
                      },
                    ),

                    const SizedBox(height: 24),

                    SizedBox(
                      height: 54,
                      child: ElevatedButton(
                        onPressed: _busy ? null : _signup,
                        style: ElevatedButton.styleFrom(
                          backgroundColor: navy,
                          foregroundColor: Colors.white,
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                        ),
                        child: _busy
                            ? const SizedBox(
                                width: 22,
                                height: 22,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2.5,
                                  color: Colors.white,
                                ),
                              )
                            : const Text(
                                'Create account',
                                style: TextStyle(
                                  fontSize: 16,
                                  fontWeight: FontWeight.bold,
                                ),
                              ),
                      ),
                    ),

                    const SizedBox(height: 20),

                    Wrap(
                      alignment: WrapAlignment.center,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: [
                        const Text('Already have an account?'),
                        TextButton(
                          onPressed: () => Navigator.pop(context),
                          child: const Text(
                            'Login',
                            style: TextStyle(
                              color: Color(0xFF66869A),
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

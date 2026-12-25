import 'package:flutter/material.dart';

class PortalLoginCredentials {
  const PortalLoginCredentials({
    required this.username,
    required this.password,
    this.isRegister = false,
    this.fullName = '',
    this.email = '',
    this.mobile = '',
  });

  final String username;
  final String password;
  final bool isRegister;
  final String fullName;
  final String email;
  final String mobile;
}

Future<String?> showActionVaniPasswordDialog(BuildContext context) {
  return showDialog<String>(
    context: context,
    barrierDismissible: false,
    builder: (context) => const PasswordDialog(),
  );
}

Future<PortalLoginCredentials?> showActionVaniPortalLoginDialog(
  BuildContext context, {
  bool isPlaintextConnection = false,
  bool initialRegisterMode = false,
  String? linkedUsername,
  String? initialFullName,
  String? initialEmail,
  String? initialMobile,
}) {
  return showDialog<PortalLoginCredentials>(
    context: context,
    barrierDismissible: false,
    builder: (context) => _PortalLoginDialog(
      isPlaintextConnection: isPlaintextConnection,
      initialRegisterMode: initialRegisterMode,
      linkedUsername: linkedUsername,
      initialFullName: initialFullName,
      initialEmail: initialEmail,
      initialMobile: initialMobile,
    ),
  );
}

class PasswordDialog extends StatefulWidget {
  const PasswordDialog({super.key});

  @override
  State<PasswordDialog> createState() => _PasswordDialogState();
}

class _PasswordDialogState extends State<PasswordDialog> {
  final TextEditingController _passwordController = TextEditingController();

  bool _obscurePassword = true;

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);

  void _submitPassword() {
    final password = _passwordController.text;

    if (password.trim().isEmpty) {
      return;
    }

    _passwordController.clear();
    Navigator.of(context).pop(password);
  }

  void _cancelDialog() {
    _passwordController.clear();
    Navigator.of(context).pop();
  }

  @override
  void dispose() {
    _passwordController.clear();
    _passwordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      backgroundColor: Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
      title: const Row(
        children: [
          Icon(Icons.lock_outline_rounded, color: navy),
          SizedBox(width: 10),
          Expanded(
            child: Text(
              'Secure Password Entry',
              style: TextStyle(
                color: navy,
                fontSize: 19,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'Enter your password using the keyboard. '
            'Password input is never requested through voice.',
            style: TextStyle(
              color: Color(0xFF5F6B7A),
              fontSize: 14,
              height: 1.5,
            ),
          ),
          const SizedBox(height: 20),
          TextField(
            controller: _passwordController,
            obscureText: _obscurePassword,
            autofocus: true,
            decoration: InputDecoration(
              labelText: 'Password',
              hintText: 'Enter your password',
              prefixIcon: const Icon(Icons.lock_outline, color: dustyBlue),
              suffixIcon: IconButton(
                tooltip: _obscurePassword ? 'Show password' : 'Hide password',
                icon: Icon(
                  _obscurePassword
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                ),
                onPressed: () {
                  setState(() {
                    _obscurePassword = !_obscurePassword;
                  });
                },
              ),
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(14),
              ),
              focusedBorder: OutlineInputBorder(
                borderRadius: BorderRadius.circular(14),
                borderSide: const BorderSide(color: dustyBlue, width: 2),
              ),
            ),
            onSubmitted: (_) => _submitPassword(),
          ),
        ],
      ),
      actionsPadding: const EdgeInsets.fromLTRB(20, 0, 20, 18),
      actions: [
        TextButton(
          onPressed: _cancelDialog,
          child: const Text(
            'Cancel',
            style: TextStyle(color: Color(0xFF5F6B7A)),
          ),
        ),
        ElevatedButton(
          onPressed: _submitPassword,
          style: ElevatedButton.styleFrom(
            backgroundColor: navy,
            foregroundColor: Colors.white,
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(12),
            ),
          ),
          child: const Text('Submit'),
        ),
      ],
    );
  }
}

class _PortalLoginDialog extends StatefulWidget {
  const _PortalLoginDialog({
    required this.isPlaintextConnection,
    this.initialRegisterMode = false,
    this.linkedUsername,
    this.initialFullName,
    this.initialEmail,
    this.initialMobile,
  });

  final bool isPlaintextConnection;
  final bool initialRegisterMode;
  final String? linkedUsername;
  final String? initialFullName;
  final String? initialEmail;
  final String? initialMobile;

  @override
  State<_PortalLoginDialog> createState() => _PortalLoginDialogState();
}

class _PortalLoginDialogState extends State<_PortalLoginDialog> {
  final TextEditingController _fullNameController = TextEditingController();
  final TextEditingController _usernameController = TextEditingController();
  final TextEditingController _emailController = TextEditingController();
  final TextEditingController _mobileController = TextEditingController();
  final TextEditingController _passwordController = TextEditingController();
  final TextEditingController _confirmPasswordController = TextEditingController();
  late bool _isRegister = widget.initialRegisterMode;
  bool _obscurePassword = true;
  String? _errorText;

  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);

  @override
  void initState() {
    super.initState();
    if (widget.linkedUsername != null && widget.linkedUsername!.trim().isNotEmpty) {
      _usernameController.text = widget.linkedUsername!.trim();
    }
    if (widget.initialFullName != null && widget.initialFullName!.trim().isNotEmpty) {
      _fullNameController.text = widget.initialFullName!.trim();
    }
    if (widget.initialEmail != null && widget.initialEmail!.trim().isNotEmpty) {
      _emailController.text = widget.initialEmail!.trim();
    }
    if (widget.initialMobile != null && widget.initialMobile!.trim().isNotEmpty) {
      _mobileController.text = widget.initialMobile!.trim();
    }
  }

  void _submit() {
    final username = _usernameController.text.trim();
    final password = _passwordController.text;
    if (username.isEmpty || password.trim().isEmpty) {
      setState(() => _errorText = 'Username and password are required.');
      return;
    }
    if (_isRegister) {
      final fullName = _fullNameController.text.trim();
      final email = _emailController.text.trim();
      final mobile = _mobileController.text.trim();
      if (fullName.isEmpty || email.isEmpty || mobile.isEmpty) {
        setState(() => _errorText = 'Please fill full name, email, and mobile.');
        return;
      }
      if (password != _confirmPasswordController.text) {
        setState(() => _errorText = 'Passwords do not match.');
        return;
      }
      _passwordController.clear();
      _confirmPasswordController.clear();
      Navigator.of(context).pop(
        PortalLoginCredentials(
          username: username,
          password: password,
          isRegister: true,
          fullName: fullName,
          email: email,
          mobile: mobile,
        ),
      );
      return;
    }
    _usernameController.clear();
    _passwordController.clear();
    Navigator.of(context).pop(
      PortalLoginCredentials(username: username, password: password),
    );
  }

  void _cancel() {
    _usernameController.clear();
    _passwordController.clear();
    _confirmPasswordController.clear();
    Navigator.of(context).pop();
  }

  @override
  void dispose() {
    _fullNameController.dispose();
    _usernameController.clear();
    _usernameController.dispose();
    _emailController.dispose();
    _mobileController.dispose();
    _passwordController.clear();
    _passwordController.dispose();
    _confirmPasswordController.clear();
    _confirmPasswordController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      backgroundColor: Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(22)),
      title: Row(
        children: [
          const Icon(Icons.lock_outline_rounded, color: navy),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              _isRegister ? 'Register NSSAP Account' : 'Scholarship Portal Sign In',
              style: const TextStyle(
                color: navy,
                fontSize: 18,
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Enter your NSSAP portal credentials to continue. '
              'Credentials are never spoken aloud or saved.',
              style: TextStyle(
                color: Color(0xFF5F6B7A),
                fontSize: 13,
                height: 1.45,
              ),
            ),
            const SizedBox(height: 10),
            Row(
              children: [
                Expanded(
                  child: ChoiceChip(
                    label: const Center(child: Text('Sign In')),
                    selected: !_isRegister,
                    onSelected: (_) => setState(() {
                      _isRegister = false;
                      _errorText = null;
                    }),
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: ChoiceChip(
                    label: const Center(child: Text('Register')),
                    selected: _isRegister,
                    onSelected: (_) => setState(() {
                      _isRegister = true;
                      _errorText = null;
                    }),
                  ),
                ),
              ],
            ),
            if (_errorText != null) ...[
              const SizedBox(height: 8),
              Text(
                _errorText!,
                style: const TextStyle(color: Colors.red, fontSize: 12),
              ),
            ],
            if (widget.isPlaintextConnection) ...[
              const SizedBox(height: 10),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF3D6),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: const Color(0xFFE7A23C)),
                ),
                child: const Text(
                  'Local development connection (ws://) — enter synthetic demo credentials only, never real passwords.',
                  style: TextStyle(
                    color: Color(0xFF795516),
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ],
            if (_isRegister) ...[
              const SizedBox(height: 12),
              TextField(
                key: const Key('portal-register-fullname'),
                controller: _fullNameController,
                decoration: InputDecoration(
                  labelText: 'Full Name',
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              TextField(
                key: const Key('portal-register-email'),
                controller: _emailController,
                keyboardType: TextInputType.emailAddress,
                decoration: InputDecoration(
                  labelText: 'Email',
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
              ),
              const SizedBox(height: 10),
              TextField(
                key: const Key('portal-register-mobile'),
                controller: _mobileController,
                keyboardType: TextInputType.phone,
                decoration: InputDecoration(
                  labelText: 'Mobile Number (10 digits)',
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
              ),
            ],
            const SizedBox(height: 14),
            TextField(
              key: const Key('portal-login-username'),
              controller: _usernameController,
              autofocus: true,
              decoration: InputDecoration(
                labelText: 'Portal Username',
                hintText: 'e.g. student.demo',
                prefixIcon: const Icon(Icons.person_outline, color: dustyBlue),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
            ),
            const SizedBox(height: 12),
            TextField(
              key: const Key('portal-login-password'),
              controller: _passwordController,
              obscureText: _obscurePassword,
              decoration: InputDecoration(
                labelText: 'Portal Password',
                hintText: 'Enter portal password',
                prefixIcon: const Icon(Icons.lock_outline, color: dustyBlue),
                suffixIcon: IconButton(
                  tooltip: _obscurePassword ? 'Show password' : 'Hide password',
                  icon: Icon(
                    _obscurePassword
                        ? Icons.visibility_outlined
                        : Icons.visibility_off_outlined,
                  ),
                  onPressed: () {
                    setState(() => _obscurePassword = !_obscurePassword);
                  },
                ),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
              onSubmitted: (_) => _isRegister ? null : _submit(),
            ),
            if (_isRegister) ...[
              const SizedBox(height: 10),
              TextField(
                key: const Key('portal-register-confirm-password'),
                controller: _confirmPasswordController,
                obscureText: _obscurePassword,
                decoration: InputDecoration(
                  labelText: 'Confirm Password',
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
                onSubmitted: (_) => _submit(),
              ),
            ],
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: _cancel,
          child: const Text('Cancel'),
        ),
        ElevatedButton(
          key: const Key('portal-login-submit'),
          onPressed: _submit,
          style: ElevatedButton.styleFrom(
            backgroundColor: navy,
            foregroundColor: Colors.white,
          ),
          child: Text(_isRegister ? 'Register & Continue' : 'Sign In'),
        ),
      ],
    );
  }
}

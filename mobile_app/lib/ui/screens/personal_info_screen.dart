import 'package:flutter/material.dart';

import '../../services/media_services.dart';
import '../theme/app_theme.dart';
import '../widgets/shared_components.dart';

/// Authenticated Personal Information editor connected to GET/PUT /api/profile.
class PersonalInfoScreen extends StatefulWidget {
  const PersonalInfoScreen({
    super.key,
    required this.authToken,
    required this.userName,
    required this.email,
    this.authProfileService,
  });

  final String authToken;
  final String userName;
  final String email;
  final AuthProfileService? authProfileService;

  @override
  State<PersonalInfoScreen> createState() => _PersonalInfoScreenState();
}

class _PersonalInfoScreenState extends State<PersonalInfoScreen> {
  late final AuthProfileService _service =
      widget.authProfileService ?? AuthProfileService();

  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _accountNameCtrl =
      TextEditingController(text: widget.userName);

  static const List<String> _editableKeys = <String>[
    'full_name',
    'dob',
    'gender',
    'mobile',
    'address',
    'father_name',
    'mother_name',
    'category',
    'annual_income',
    'domicile_state',
    'college_name',
    'course',
    'current_semester',
    'admission_year',
  ];

  final Map<String, TextEditingController> _fieldCtrls = {
    for (final k in _editableKeys) k: TextEditingController(),
  };

  bool _loading = true;
  bool _saving = false;
  String? _error;
  String? _statusMessage;
  VerifiedProfileSummary? _profile;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _accountNameCtrl.dispose();
    for (final c in _fieldCtrls.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final summary = await _service.getProfile(authToken: widget.authToken);
      if (!mounted) return;
      for (final k in _editableKeys) {
        final v = summary.fields[k] ??
            (k == 'dob' ? summary.fields['date_of_birth'] : null) ??
            '';
        _fieldCtrls[k]!.text = v;
      }
      setState(() {
        _profile = summary;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString().replaceFirst(RegExp(r'^Bad state:\s*'), '');
        _loading = false;
      });
    }
  }

  Future<void> _save() async {
    if (!_formKey.currentState!.validate() || _saving) return;
    setState(() {
      _saving = true;
      _error = null;
      _statusMessage = null;
    });
    try {
      final updates = <String, String>{};
      for (final entry in _fieldCtrls.entries) {
        final v = entry.value.text.trim();
        if (v.isNotEmpty) {
          updates[entry.key] = v;
        }
      }
      final updated = await _service.updateProfile(
        authToken: widget.authToken,
        accountFullName: _accountNameCtrl.text.trim(),
        fields: updates,
      );
      if (!mounted) return;
      setState(() {
        _profile = updated;
        _saving = false;
        _statusMessage = 'Personal information saved and marked user-confirmed.';
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString().replaceFirst(RegExp(r'^Bad state:\s*'), '');
        _saving = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: const Text('Personal Information'),
        actions: [
          IconButton(
            onPressed: _loading ? null : _load,
            icon: const Icon(Icons.refresh),
            tooltip: 'Reload',
          ),
        ],
      ),
      body: SafeArea(
        child: _loading
            ? const Center(child: CircularProgressIndicator())
            : Form(
                key: _formKey,
                child: ListView(
                  padding: const EdgeInsets.all(AppSpacing.lg),
                  children: [
                    if (_error != null) ...[
                      AppStatePanel(
                        icon: Icons.error_outline,
                        title: 'Could Not Load Personal Information',
                        message: _error!,
                        actionLabel: 'Retry',
                        onAction: _load,
                        isError: true,
                      ),
                      const SizedBox(height: AppSpacing.md),
                    ],
                    if (_statusMessage != null) ...[
                      AppStatusBadge.success(_statusMessage!),
                      const SizedBox(height: AppSpacing.md),
                    ],
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            const AppSectionHeader(
                              title: 'ActionVani Account',
                              subtitle: 'Email is protected and cannot be changed here.',
                            ),
                            const SizedBox(height: AppSpacing.md),
                            TextFormField(
                              initialValue: widget.email,
                              enabled: false,
                              decoration: const InputDecoration(
                                labelText: 'Registered Email (Protected)',
                              ),
                            ),
                            const SizedBox(height: AppSpacing.md),
                            TextFormField(
                              controller: _accountNameCtrl,
                              decoration: const InputDecoration(
                                labelText: 'Account Display Name',
                              ),
                              validator: (v) => (v == null || v.trim().length < 2)
                                  ? 'Enter at least 2 characters.'
                                  : null,
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(height: AppSpacing.md),
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(AppSpacing.lg),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            AppSectionHeader(
                              title: 'Applicant Details',
                              subtitle: _profile == null
                                  ? 'Saved values are marked as user-confirmed.'
                                  : '${_profile!.fields.length} profile fields on file',
                            ),
                            const SizedBox(height: AppSpacing.md),
                            for (final key in _editableKeys) ...[
                              TextFormField(
                                controller: _fieldCtrls[key],
                                keyboardType: key == 'mobile'
                                    ? TextInputType.phone
                                    : (key == 'annual_income' || key == 'admission_year'
                                        ? TextInputType.number
                                        : TextInputType.text),
                                decoration: InputDecoration(
                                  labelText: AppHumanLabel.formatFieldKey(key),
                                ),
                              ),
                              const SizedBox(height: AppSpacing.md),
                            ],
                            SizedBox(
                              width: double.infinity,
                              child: ElevatedButton.icon(
                                onPressed: _saving ? null : _save,
                                icon: _saving
                                    ? const SizedBox(
                                        width: 18,
                                        height: 18,
                                        child: CircularProgressIndicator(
                                          strokeWidth: 2,
                                          color: Colors.white,
                                        ),
                                      )
                                    : const Icon(Icons.save_outlined),
                                label: Text(_saving ? 'Saving...' : 'Save Personal Information'),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
      ),
    );
  }
}

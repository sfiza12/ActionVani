import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

/// Secure Section H banking input dialog.
///
/// Masks account numbers by default, preserves leading zeros, validates
/// matching confirmation and IFSC format, and clears controllers on disposal.
Future<Map<String, dynamic>?> showActionVaniBankDetailsDialog(
  BuildContext context, {
  bool isDemoMode = false,
}) {
  return showDialog<Map<String, dynamic>>(
    context: context,
    barrierDismissible: false,
    builder: (_) => _BankDetailsDialog(isDemoMode: isDemoMode),
  );
}

class _BankDetailsDialog extends StatefulWidget {
  const _BankDetailsDialog({required this.isDemoMode});

  final bool isDemoMode;

  @override
  State<_BankDetailsDialog> createState() => _BankDetailsDialogState();
}

class _BankDetailsDialogState extends State<_BankDetailsDialog> {
  final _formKey = GlobalKey<FormState>();
  final _holderController = TextEditingController();
  final _bankNameController = TextEditingController();
  final _branchNameController = TextEditingController();
  final _ifscController = TextEditingController();
  final _accountController = TextEditingController();
  final _confirmAccountController = TextEditingController();
  final _branchAddressController = TextEditingController();
  String _accountType = 'Savings';
  bool _obscureAccount = true;
  bool _obscureConfirm = true;

  static final _ifscRegex = RegExp(r'^[A-Z]{4}0[A-Z0-9]{6}$');
  static final _acctRegex = RegExp(r'^\d{9,18}$');

  @override
  void dispose() {
    _holderController.clear();
    _bankNameController.clear();
    _branchNameController.clear();
    _ifscController.clear();
    _accountController.clear();
    _confirmAccountController.clear();
    _branchAddressController.clear();
    _holderController.dispose();
    _bankNameController.dispose();
    _branchNameController.dispose();
    _ifscController.dispose();
    _accountController.dispose();
    _confirmAccountController.dispose();
    _branchAddressController.dispose();
    super.dispose();
  }

  void _submit() {
    if (!(_formKey.currentState?.validate() ?? false)) return;
    Navigator.of(context).pop(<String, dynamic>{
      'accountHolderName': _holderController.text.trim(),
      'bankName': _bankNameController.text.trim(),
      'branchName': _branchNameController.text.trim(),
      'ifscCode': _ifscController.text.trim().toUpperCase(),
      'accountNumber': _accountController.text.trim(),
      'confirmAccountNumber': _confirmAccountController.text.trim(),
      'accountType': _accountType,
      'branchAddress': _branchAddressController.text.trim(),
      if (widget.isDemoMode) 'is_synthetic_demo': true,
    });
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Text('Bank Account Details (Section H)'),
      content: SingleChildScrollView(
        child: Form(
          key: _formKey,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Enter fictional demonstration bank details only. Never enter UPI PINs, ATM PINs, CVVs, or passwords.',
                style: TextStyle(fontSize: 12, color: Color(0xFF5F6B7A)),
              ),
              const SizedBox(height: 12),
              TextFormField(
                controller: _holderController,
                decoration: const InputDecoration(labelText: 'Account Holder Name *'),
                validator: (v) => (v == null || v.trim().length < 2) ? 'Required' : null,
              ),
              TextFormField(
                controller: _bankNameController,
                decoration: const InputDecoration(labelText: 'Bank Name *'),
                validator: (v) => (v == null || v.trim().length < 2) ? 'Required' : null,
              ),
              TextFormField(
                controller: _branchNameController,
                decoration: const InputDecoration(labelText: 'Branch Name *'),
                validator: (v) => (v == null || v.trim().length < 2) ? 'Required' : null,
              ),
              TextFormField(
                controller: _ifscController,
                textCapitalization: TextCapitalization.characters,
                maxLength: 11,
                decoration: const InputDecoration(
                  labelText: 'IFSC Code *',
                  hintText: 'DEMO0001234',
                ),
                validator: (v) {
                  final val = (v ?? '').trim().toUpperCase();
                  if (!_ifscRegex.hasMatch(val)) {
                    return 'Invalid IFSC (e.g. DEMO0001234)';
                  }
                  return null;
                },
              ),
              TextFormField(
                controller: _accountController,
                obscureText: _obscureAccount,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                maxLength: 18,
                decoration: InputDecoration(
                  labelText: 'Account Number *',
                  suffixIcon: IconButton(
                    tooltip: _obscureAccount ? 'Show account number' : 'Hide account number',
                    icon: Icon(_obscureAccount ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                    onPressed: () => setState(() => _obscureAccount = !_obscureAccount),
                  ),
                ),
                validator: (v) {
                  final val = (v ?? '').trim();
                  if (!_acctRegex.hasMatch(val)) {
                    return 'Must be 9 to 18 digits';
                  }
                  return null;
                },
              ),
              TextFormField(
                controller: _confirmAccountController,
                obscureText: _obscureConfirm,
                keyboardType: TextInputType.number,
                inputFormatters: [FilteringTextInputFormatter.digitsOnly],
                maxLength: 18,
                decoration: InputDecoration(
                  labelText: 'Confirm Account Number *',
                  suffixIcon: IconButton(
                    tooltip: _obscureConfirm ? 'Show confirmation' : 'Hide confirmation',
                    icon: Icon(_obscureConfirm ? Icons.visibility_outlined : Icons.visibility_off_outlined),
                    onPressed: () => setState(() => _obscureConfirm = !_obscureConfirm),
                  ),
                ),
                validator: (v) {
                  if ((v ?? '').trim() != _accountController.text.trim()) {
                    return 'Account numbers do not match';
                  }
                  return null;
                },
              ),
              DropdownButtonFormField<String>(
                initialValue: _accountType,
                decoration: const InputDecoration(labelText: 'Account Type *'),
                items: const [
                  DropdownMenuItem(value: 'Savings', child: Text('Savings')),
                  DropdownMenuItem(value: 'Other', child: Text('Other')),
                ],
                onChanged: (v) => setState(() => _accountType = v ?? 'Savings'),
              ),
              TextFormField(
                controller: _branchAddressController,
                decoration: const InputDecoration(labelText: 'Bank Branch Address *'),
                validator: (v) => (v == null || v.trim().length < 3) ? 'Required' : null,
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(null),
          child: const Text('Cancel'),
        ),
        ElevatedButton(
          onPressed: _submit,
          child: const Text('Save Bank Details'),
        ),
      ],
    );
  }
}

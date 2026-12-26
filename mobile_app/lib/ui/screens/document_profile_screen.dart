import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../../services/media_services.dart';
import '../theme/app_theme.dart';
import '../widgets/shared_components.dart';

class DocumentProfileScreen extends StatefulWidget {
  const DocumentProfileScreen({
    super.key,
    required this.authToken,
    this.authProfileService,
    this.documentOcrService,
    this.onStartScholarshipWorkflow,
    this.initialProfile,
  });

  final String authToken;
  final AuthProfileService? authProfileService;
  final DocumentOcrService? documentOcrService;
  final VoidCallback? onStartScholarshipWorkflow;
  final VerifiedProfileSummary? initialProfile;

  @override
  State<DocumentProfileScreen> createState() => _DocumentProfileScreenState();
}

class _StagedDocumentItem {
  _StagedDocumentItem({
    required this.document,
    required this.category,
  });

  final PickedDocument document;
  String category;
  String status = 'selected';
  String? errorMessage;
}

class _DocumentProfileScreenState extends State<DocumentProfileScreen> {
  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);

  late final AuthProfileService _profileService =
      widget.authProfileService ?? AuthProfileService();
  late final DocumentOcrService _ocrService =
      widget.documentOcrService ?? DocumentOcrService();

  String _selectedCategory = 'academic';
  bool _loading = false;
  String? _statusMessage;
  String? _errorMessage;
  VerifiedProfileSummary? _profile;
  final List<_StagedDocumentItem> _stagedQueue = <_StagedDocumentItem>[];

  final Map<String, Map<String, TextEditingController>> _fieldControllers =
      <String, Map<String, TextEditingController>>{};

  @override
  void initState() {
    super.initState();
    if (widget.initialProfile != null) {
      _profile = widget.initialProfile;
      _syncControllers(widget.initialProfile!);
    } else {
      _refreshProfile();
    }
  }

  @override
  void dispose() {
    for (final map in _fieldControllers.values) {
      for (final controller in map.values) {
        controller.dispose();
      }
    }
    super.dispose();
  }

  void _syncControllers(VerifiedProfileSummary profile) {
    for (final doc in profile.documents) {
      final docMap = _fieldControllers.putIfAbsent(
        doc.documentId,
        () => <String, TextEditingController>{},
      );
      final source = doc.verifiedFields.isNotEmpty
          ? doc.verifiedFields
          : doc.extractedFields;
      for (final entry in source.entries) {
        if (!docMap.containsKey(entry.key)) {
          docMap[entry.key] = TextEditingController(text: entry.value);
        } else {
          docMap[entry.key]!.text = entry.value;
        }
      }
    }
  }

  Future<void> _refreshProfile() async {
    setState(() {
      _loading = true;
      _errorMessage = null;
    });
    try {
      final summary = await _profileService.getProfile(
        authToken: widget.authToken,
      );
      if (!mounted) return;
      setState(() {
        _profile = summary;
        _syncControllers(summary);
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = _friendlyError(e);
      });
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _pickAndStage({required bool useCamera}) async {
    setState(() {
      _errorMessage = null;
      _statusMessage = null;
    });
    try {
      if (useCamera) {
        final photo = await _ocrService.capturePhoto();
        if (!mounted || photo == null) return;
        setState(() {
          _stagedQueue.add(
            _StagedDocumentItem(document: photo, category: _selectedCategory),
          );
        });
      } else {
        final pickedList = await _ocrService.pickDocuments();
        if (!mounted || pickedList.isEmpty) return;
        setState(() {
          for (final doc in pickedList) {
            _stagedQueue.add(
              _StagedDocumentItem(document: doc, category: _selectedCategory),
            );
          }
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _errorMessage = e.toString());
    }
  }

  Future<void> _uploadStagedQueue({int? onlyIndex}) async {
    final targetIndices = onlyIndex != null
        ? <int>[onlyIndex]
        : <int>[
            for (var i = 0; i < _stagedQueue.length; i++)
              if (_stagedQueue[i].status == 'selected' ||
                  _stagedQueue[i].status == 'failed')
                i,
          ];
    if (targetIndices.isEmpty) return;

    setState(() {
      _loading = true;
      _errorMessage = null;
      _statusMessage = null;
    });

    final batchItems = <({File file, String category})>[
      for (final idx in targetIndices)
        (
          file: File(_stagedQueue[idx].document.path),
          category: _stagedQueue[idx].category,
        ),
    ];
    final rawBytesMap = <int, Uint8List>{
      for (var i = 0; i < targetIndices.length; i++)
        if (_stagedQueue[targetIndices[i]].document.bytes != null)
          i: _stagedQueue[targetIndices[i]].document.bytes!,
    };

    final results = await _profileService.uploadDocumentsBatch(
      authToken: widget.authToken,
      items: batchItems,
      rawBytesByIndex: rawBytesMap.isEmpty ? null : rawBytesMap,
      onItemUpdate: (batchIdx, status, {record, error}) {
        if (!mounted) return;
        final queueIdx = targetIndices[batchIdx];
        setState(() {
          _stagedQueue[queueIdx].status = status;
          _stagedQueue[queueIdx].errorMessage = error;
        });
      },
    );

    if (!mounted) return;
    final okCount = results.where((r) => r.record != null).length;
    final failCount = results.length - okCount;
    setState(() {
      _stagedQueue.removeWhere(
        (item) =>
            item.status == 'extraction_completed' ||
            item.status == 'review_required',
      );
      _statusMessage = failCount == 0
          ? 'Uploaded and processed $okCount document(s).'
          : 'Processed $okCount document(s); $failCount failed (tap Retry below).';
    });
    await _refreshProfile();
  }

  Future<void> _verifyDocument(UploadedDocumentRecord doc) async {
    final controllers = _fieldControllers[doc.documentId] ?? const {};
    final corrected = <String, String>{};
    for (final entry in controllers.entries) {
      final value = entry.value.text.trim();
      if (value.isNotEmpty) {
        corrected[entry.key] = value;
      }
    }
    setState(() {
      _loading = true;
      _errorMessage = null;
      _statusMessage = null;
    });
    try {
      await _profileService.verifyDocument(
        authToken: widget.authToken,
        documentId: doc.documentId,
        correctedFields: corrected,
      );
      if (!mounted) return;
      _statusMessage = 'Verified fields saved from ${doc.filename}.';
      await _refreshProfile();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = e.toString();
        _loading = false;
      });
    }
  }

  Future<void> _reprocessDocument(UploadedDocumentRecord doc) async {
    setState(() {
      _loading = true;
      _errorMessage = null;
    });
    try {
      final res = await _profileService.reprocessDocument(
        authToken: widget.authToken,
        documentId: doc.documentId,
      );
      await _refreshProfile();
      if (!mounted) return;
      final changed = (res['changed_fields'] as List<dynamic>?) ?? const [];
      final added = (res['new_fields'] as List<dynamic>?) ?? const [];
      final summary = changed.isEmpty && added.isEmpty
          ? 'No field changes detected for ${doc.filename}.'
          : 'Updated ${doc.filename}: ${changed.length} changed, ${added.length} new. Please review and Approve & Verify.';
      if (changed.isNotEmpty) {
        await showDialog<void>(
          context: context,
          builder: (ctx) => AlertDialog(
            title: Text('Review Changes: ${doc.filename}'),
            content: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: changed.whereType<Map<String, dynamic>>().map((c) {
                  return Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Text(
                      '${c['field']}: "${c['old_value']}" -> "${c['new_value']}"',
                    ),
                  );
                }).toList(),
              ),
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.of(ctx).pop(),
                child: const Text('Review in Card'),
              ),
            ],
          ),
        );
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(summary)),
        );
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _errorMessage = 'Reprocess failed: $e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _reprocessAllDocuments() async {
    setState(() {
      _loading = true;
      _errorMessage = null;
    });
    try {
      final res = await _profileService.reprocessAllDocuments(
        authToken: widget.authToken,
      );
      await _refreshProfile();
      if (!mounted) return;
      final total = res['total'] ?? 0;
      final needsReview = res['needs_review'] ?? 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            'Reprocessed $total documents. $needsReview document(s) require review.',
          ),
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() => _errorMessage = 'Bulk reprocess failed: $e');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  String _friendlyError(Object e) {
    return e.toString().replaceFirst(RegExp(r'^Bad state:\s*'), '').trim();
  }

  Future<void> _editDocumentCategory(UploadedDocumentRecord doc) async {
    const categories = <String>['identity', 'income', 'caste', 'academic', 'banking', 'disability', 'other'];
    String chosen = categories.contains(doc.category.toLowerCase())
        ? doc.category.toLowerCase()
        : 'other';
    final next = await showDialog<String>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDialogState) => AlertDialog(
          title: const Text('Update Document Category'),
          content: DropdownButtonFormField<String>(
            initialValue: chosen,
            decoration: const InputDecoration(labelText: 'Category'),
            items: categories
                .map((c) => DropdownMenuItem(value: c, child: Text(AppHumanLabel.formatFieldKey(c))))
                .toList(),
            onChanged: (v) {
              if (v != null) setDialogState(() => chosen = v);
            },
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
            ElevatedButton(onPressed: () => Navigator.pop(ctx, chosen), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (next == null || !mounted) return;
    setState(() {
      _loading = true;
      _errorMessage = null;
    });
    try {
      await _profileService.updateDocumentCategory(
        authToken: widget.authToken,
        documentId: doc.documentId,
        category: next,
      );
      if (!mounted) return;
      _statusMessage = 'Updated category for ${AppHumanLabel.formatDocType(doc.documentType)}.';
      await _refreshProfile();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = _friendlyError(e);
        _loading = false;
      });
    }
  }

  static const Set<String> _restrictedProfileKeys = <String>{
    'account_number',
    'accountnumber',
    'confirm_account_number',
    'ifsc',
    'ifsc_code',
    'password',
    'pin',
    'otp',
  };

  List<({String title, List<MapEntry<String, String>> entries})> _groupProfileFields(
    Map<String, String> fields,
  ) {
    final buckets = <String, List<MapEntry<String, String>>>{
      'Personal Information': [],
      'Contact & Address': [],
      'Family & Income': [],
      'Class 10 Education': [],
      'Class 12 Education': [],
      'Current Education': [],
      'Certificates & Other': [],
    };
    for (final entry in fields.entries) {
      final k = entry.key.toLowerCase();
      if (_restrictedProfileKeys.any((r) => k.contains(r))) continue;
      if (k.startsWith('class_10') || k.startsWith('tenth')) {
        buckets['Class 10 Education']!.add(entry);
      } else if (k.startsWith('class_12') || k.startsWith('twelfth')) {
        buckets['Class 12 Education']!.add(entry);
      } else if ({
        'college_name',
        'course',
        'course_year',
        'academic_year',
        'current_semester',
        'admission_year',
        'roll_number',
      }.any((t) => k.contains(t))) {
        buckets['Current Education']!.add(entry);
      } else if ({'mobile', 'email', 'address', 'pincode', 'district', 'taluk', 'street'}.any((t) => k.contains(t))) {
        buckets['Contact & Address']!.add(entry);
      } else if ({'father', 'mother', 'income', 'category', 'caste'}.any((t) => k.contains(t))) {
        buckets['Family & Income']!.add(entry);
      } else if ({'full_name', 'dob', 'date_of_birth', 'gender', 'disability', 'domicile'}.any((t) => k.contains(t))) {
        buckets['Personal Information']!.add(entry);
      } else {
        buckets['Certificates & Other']!.add(entry);
      }
    }
    return buckets.entries
        .where((b) => b.value.isNotEmpty)
        .map((b) => (title: b.key, entries: b.value))
        .toList(growable: false);
  }

  Future<void> _deleteDocument(UploadedDocumentRecord doc) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogCtx) => AlertDialog(
        title: const Text('Delete Document?'),
        content: Text(
          'Remove ${doc.filename} from your Document Vault? Extracted fields from this document will also be cleared.',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogCtx, false),
            child: const Text('Cancel'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogCtx, true),
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFFC5221F),
              foregroundColor: Colors.white,
            ),
            child: const Text('Delete'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    setState(() {
      _loading = true;
      _errorMessage = null;
      _statusMessage = null;
    });
    try {
      await _profileService.deleteDocument(
        authToken: widget.authToken,
        documentId: doc.documentId,
      );
      if (!mounted) return;
      _statusMessage = 'Removed ${doc.filename}.';
      await _refreshProfile();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = e.toString();
        _loading = false;
      });
    }
  }

  Future<void> _previewDocument(UploadedDocumentRecord doc) async {
    setState(() {
      _loading = true;
      _errorMessage = null;
    });
    try {
      final bytes = await _profileService.downloadDocumentBytes(
        authToken: widget.authToken,
        documentId: doc.documentId,
      );
      if (!mounted) return;
      setState(() => _loading = false);
      final lower = doc.filename.toLowerCase();
      final isImage =
          lower.endsWith('.png') ||
          lower.endsWith('.jpg') ||
          lower.endsWith('.jpeg') ||
          lower.endsWith('.webp');
      await showDialog<void>(
        context: context,
        builder: (dialogCtx) => AlertDialog(
          title: Text(doc.filename),
          content: isImage
              ? SizedBox(
                  width: 320,
                  height: 360,
                  child: Image.memory(
                    Uint8List.fromList(bytes),
                    fit: BoxFit.contain,
                  ),
                )
              : Text(
                  'Stored document (${bytes.length} bytes). Extracted ${doc.extractedFields.length} fields.',
                ),
          actions: [
            if (lower.endsWith('.pdf'))
              TextButton.icon(
                onPressed: () async {
                  final saved = await savePdfBytesToPhoneDownloads(
                    bytes: bytes,
                    fileName: doc.filename,
                  );
                  if (!mounted) return;
                  Navigator.pop(dialogCtx);
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text('Saved PDF to ${saved.displayPath}'),
                      behavior: SnackBarBehavior.floating,
                      action: (saved.contentUri != null && saved.contentUri!.isNotEmpty)
                          ? SnackBarAction(
                              label: 'Open',
                              onPressed: () {
                                openSavedPdfUri(saved.contentUri);
                              },
                            )
                          : null,
                    ),
                  );
                },
                icon: const Icon(Icons.download_rounded, size: 18),
                label: const Text('Save PDF to Phone'),
              ),
            TextButton(
              onPressed: () => Navigator.pop(dialogCtx),
              child: const Text('Close'),
            ),
          ],
        ),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _errorMessage = e.toString();
        _loading = false;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final profile = _profile;
    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        backgroundColor: navy,
        foregroundColor: Colors.white,
        title: const Text('Document Profile & Verification'),
        actions: [
          IconButton(
            onPressed: _loading ? null : _reprocessAllDocuments,
            icon: const Icon(Icons.autorenew),
            tooltip: 'Reprocess All Documents',
          ),
          IconButton(
            onPressed: _loading ? null : _refreshProfile,
            icon: const Icon(Icons.refresh),
            tooltip: 'Refresh Profile',
          ),
        ],
      ),
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Card(
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(14),
              ),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Upload Supporting Documents',
                      style: TextStyle(
                        fontSize: 17,
                        fontWeight: FontWeight.bold,
                        color: navy,
                      ),
                    ),
                    const SizedBox(height: 6),
                    const Text(
                      'Upload your ID or academic certificate once. Extracted fields are reviewed by you and reused across scholarship applications.',
                      style: TextStyle(color: Color(0xFF5F6B7A), fontSize: 13),
                    ),
                    const SizedBox(height: 12),
                    DropdownButtonFormField<String>(
                      initialValue: _selectedCategory,
                      decoration: const InputDecoration(
                        labelText: 'Document Category',
                        border: OutlineInputBorder(),
                      ),
                      items: const [
                        DropdownMenuItem(
                          value: 'identity',
                          child: Text('Identity Document'),
                        ),
                        DropdownMenuItem(
                          value: 'academic',
                          child: Text('Academic / Marksheet'),
                        ),
                        DropdownMenuItem(
                          value: 'income',
                          child: Text('Income Certificate'),
                        ),
                        DropdownMenuItem(
                          value: 'caste',
                          child: Text('Caste Certificate'),
                        ),
                        DropdownMenuItem(
                          value: 'bank',
                          child: Text('Bank Passbook'),
                        ),
                        DropdownMenuItem(
                          value: 'photograph',
                          child: Text('Passport Photograph'),
                        ),
                        DropdownMenuItem(
                          value: 'signature',
                          child: Text('Signature'),
                        ),
                        DropdownMenuItem(
                          value: 'general',
                          child: Text('General Supporting Document'),
                        ),
                      ],
                      onChanged: _loading
                          ? null
                          : (val) {
                              if (val != null) {
                                setState(() => _selectedCategory = val);
                              }
                            },
                    ),
                    const SizedBox(height: 12),
                    Wrap(
                      spacing: 10,
                      runSpacing: 8,
                      children: [
                        ElevatedButton.icon(
                          onPressed: _loading
                              ? null
                              : () => _pickAndStage(useCamera: false),
                          icon: const Icon(Icons.upload_file),
                          label: const Text('Select Documents'),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: navy,
                            foregroundColor: Colors.white,
                          ),
                        ),
                        OutlinedButton.icon(
                          onPressed: _loading
                              ? null
                              : () => _pickAndStage(useCamera: true),
                          icon: const Icon(Icons.camera_alt_outlined),
                          label: const Text('Take Photo'),
                          style: OutlinedButton.styleFrom(
                            foregroundColor: navy,
                            side: const BorderSide(color: dustyBlue),
                          ),
                        ),
                      ],
                    ),
                    if (_stagedQueue.isNotEmpty) ...[
                      const Divider(height: 24),
                      Text(
                        'Selected Documents (${_stagedQueue.length})',
                        style: const TextStyle(
                          fontWeight: FontWeight.bold,
                          color: navy,
                        ),
                      ),
                      const SizedBox(height: 8),
                      for (var i = 0; i < _stagedQueue.length; i++)
                        ListTile(
                          dense: true,
                          contentPadding: EdgeInsets.zero,
                          leading: Icon(
                            _stagedQueue[i].status == 'failed'
                                ? Icons.error_outline
                                : (_stagedQueue[i].status == 'uploading'
                                      ? Icons.cloud_upload_outlined
                                      : Icons.insert_drive_file_outlined),
                            color: _stagedQueue[i].status == 'failed'
                                ? const Color(0xFFC5221F)
                                : navy,
                          ),
                          title: Text(_stagedQueue[i].document.name),
                          subtitle: Text(
                            _stagedQueue[i].errorMessage != null
                                ? '${_stagedQueue[i].status}: ${_stagedQueue[i].errorMessage}'
                                : 'Status: ${_stagedQueue[i].status} • ${_stagedQueue[i].category}',
                          ),
                          trailing: Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              if (_stagedQueue[i].status == 'failed')
                                IconButton(
                                  icon: const Icon(Icons.refresh),
                                  tooltip: 'Retry Upload',
                                  onPressed: _loading
                                      ? null
                                      : () => _uploadStagedQueue(onlyIndex: i),
                                ),
                              IconButton(
                                icon: const Icon(Icons.close),
                                tooltip: 'Remove',
                                onPressed: _loading
                                    ? null
                                    : () => setState(
                                        () => _stagedQueue.removeAt(i),
                                      ),
                              ),
                            ],
                          ),
                        ),
                      const SizedBox(height: 8),
                      SizedBox(
                        width: double.infinity,
                        child: ElevatedButton.icon(
                          onPressed: _loading ? null : () => _uploadStagedQueue(),
                          icon: const Icon(Icons.cloud_upload),
                          label: Text('Upload All (${_stagedQueue.length})'),
                          style: ElevatedButton.styleFrom(
                            backgroundColor: const Color(0xFF1E7E34),
                            foregroundColor: Colors.white,
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
            if (_loading) ...[
              const SizedBox(height: 12),
              const LinearProgressIndicator(),
            ],
            if (_statusMessage != null) ...[
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFFE6F4EA),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  _statusMessage!,
                  style: const TextStyle(color: Color(0xFF137333)),
                ),
              ),
            ],
            if (_errorMessage != null) ...[
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFFFCE8E6),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  _errorMessage!,
                  style: const TextStyle(color: Color(0xFFC5221F)),
                ),
              ),
            ],
            if (profile != null && profile.conflicts.isNotEmpty) ...[
              const SizedBox(height: 12),
              Card(
                color: const Color(0xFFFFF8E1),
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'Conflicting Document Values Detected',
                        style: TextStyle(
                          fontWeight: FontWeight.bold,
                          color: Color(0xFF795516),
                        ),
                      ),
                      const SizedBox(height: 6),
                      for (final conflict in profile.conflicts)
                        Text(
                          '• ${conflict.field}: ${conflict.values.join(" vs ")}',
                          style: const TextStyle(color: Color(0xFF795516)),
                        ),
                    ],
                  ),
                ),
              ),
            ],
            if (profile != null && profile.fields.isNotEmpty) ...[
              const SizedBox(height: 12),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const AppSectionHeader(
                        title: 'Verified Applicant Profile',
                        subtitle: 'Structured fields from your verified documents (banking credentials hidden)',
                      ),
                      const SizedBox(height: 10),
                      for (final section in _groupProfileFields(profile.fields)) ...[
                        Container(
                          margin: const EdgeInsets.only(bottom: 6),
                          padding: const EdgeInsets.all(8),
                          decoration: BoxDecoration(
                            color: AppColors.background,
                            borderRadius: BorderRadius.circular(AppRadius.sm),
                            border: Border.all(color: AppColors.border),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                section.title,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                  fontSize: 12,
                                  color: AppColors.primary,
                                ),
                              ),
                              const SizedBox(height: 4),
                              for (final entry in section.entries)
                                Padding(
                                  padding: const EdgeInsets.symmetric(vertical: 1.5),
                                  child: Row(
                                    crossAxisAlignment: CrossAxisAlignment.start,
                                    children: [
                                      Expanded(
                                        flex: 2,
                                        child: Text(
                                          AppHumanLabel.formatFieldKey(entry.key),
                                          style: const TextStyle(
                                            fontWeight: FontWeight.w600,
                                            color: AppColors.textSecondary,
                                            fontSize: 12,
                                          ),
                                        ),
                                      ),
                                      const SizedBox(width: 8),
                                      Expanded(
                                        flex: 3,
                                        child: Text(
                                          entry.value,
                                          style: const TextStyle(
                                            fontSize: 14,
                                            color: AppColors.textPrimary,
                                          ),
                                        ),
                                      ),
                                    ],
                                  ),
                                ),
                            ],
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ],
            if (profile != null && profile.documents.isEmpty) ...[
              const SizedBox(height: 12),
              AppStatePanel(
                icon: Icons.folder_open_outlined,
                title: 'No Documents Uploaded Yet',
                message:
                    'Select your Aadhaar, income, caste, marksheets, or bonafide certificates to populate your verified profile.',
                actionLabel: 'Browse Device Files',
                onAction: _loading ? null : () => _pickAndStage(useCamera: false),
              ),
            ],
            if (profile != null && profile.documents.isNotEmpty) ...[
              const SizedBox(height: 12),
              for (final doc in profile.documents)
                Card(
                  margin: const EdgeInsets.only(bottom: 12),
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text(
                                    AppHumanLabel.formatDocType(doc.documentType),
                                    style: const TextStyle(
                                      fontWeight: FontWeight.bold,
                                      fontSize: 15,
                                      color: navy,
                                    ),
                                  ),
                                  const SizedBox(height: 2),
                                  Text(
                                    doc.filename,
                                    style: const TextStyle(
                                      fontSize: 12,
                                      color: AppColors.textSecondary,
                                    ),
                                  ),
                                  Text(
                                    'Category: ${AppHumanLabel.formatFieldKey(doc.category)}',
                                    style: const TextStyle(
                                      fontSize: 11,
                                      color: AppColors.textSecondary,
                                    ),
                                  ),
                                ],
                              ),
                            ),
                            const SizedBox(width: 8),
                            doc.verified
                                ? AppStatusBadge.success('Verified')
                                : AppStatusBadge.warning('Review Needed'),
                          ],
                        ),
                        const SizedBox(height: 8),
                        Wrap(
                          spacing: 8,
                          runSpacing: 6,
                          children: [
                            OutlinedButton.icon(
                              onPressed: _loading ? null : () => _previewDocument(doc),
                              icon: const Icon(Icons.visibility_outlined, size: 16),
                              label: const Text('Preview'),
                            ),
                            OutlinedButton.icon(
                              onPressed: _loading ? null : () => _editDocumentCategory(doc),
                              icon: const Icon(Icons.label_outline, size: 16),
                              label: const Text('Category'),
                            ),
                            OutlinedButton.icon(
                              onPressed: _loading ? null : () => _reprocessDocument(doc),
                              icon: const Icon(Icons.autorenew, size: 16),
                              label: const Text('Reprocess'),
                            ),
                            OutlinedButton.icon(
                              onPressed: _loading ? null : () => _deleteDocument(doc),
                              icon: const Icon(Icons.delete_outline, size: 16, color: AppColors.error),
                              label: const Text('Delete', style: TextStyle(color: AppColors.error)),
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        Text(
                          'OCR: ${doc.ocrStatus} (${doc.ocrEngine})'
                          ' • Extraction: ${doc.extractionStatus}'
                          '${doc.pageCount > 1 ? ' • Pages: ${doc.pageCount}' : ''}'
                          '${doc.confidence != null ? ' • Confidence: ${(doc.confidence! * 100).toStringAsFixed(0)}%' : ''}'
                          '${doc.isMock ? ' • Mock OCR' : ''}',
                          style: const TextStyle(
                            fontSize: 12,
                            color: Color(0xFF5F6B7A),
                          ),
                        ),
                        if (doc.errorDetails != null &&
                            doc.errorDetails!.isNotEmpty) ...[
                          const SizedBox(height: 4),
                          Text(
                            'Processing error: ${doc.errorDetails}',
                            style: const TextStyle(
                              fontSize: 12,
                              color: Color(0xFFC5221F),
                            ),
                          ),
                        ],
                        const SizedBox(height: 10),
                        for (final entry
                            in (_fieldControllers[doc.documentId] ?? const {})
                                .entries)
                          Padding(
                            padding: const EdgeInsets.only(bottom: 8),
                            child: TextFormField(
                              controller: entry.value,
                              decoration: InputDecoration(
                                labelText: AppHumanLabel.formatFieldKey(entry.key),
                                helperText: 'Key: ${entry.key}',
                                border: const OutlineInputBorder(),
                                isDense: true,
                              ),
                            ),
                          ),
                        Align(
                          alignment: Alignment.centerRight,
                          child: ElevatedButton.icon(
                            onPressed: _loading
                                ? null
                                : () => _verifyDocument(doc),
                            icon: const Icon(Icons.verified_outlined),
                            label: const Text('Approve & Verify'),
                            style: ElevatedButton.styleFrom(
                              backgroundColor: navy,
                              foregroundColor: Colors.white,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
            if (widget.onStartScholarshipWorkflow != null) ...[
              const SizedBox(height: 8),
              SizedBox(
                height: 50,
                child: ElevatedButton.icon(
                  onPressed: widget.onStartScholarshipWorkflow,
                  icon: const Icon(Icons.auto_awesome),
                  label: const Text('Start Scholarship Application'),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: navy,
                    foregroundColor: Colors.white,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

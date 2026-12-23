import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../../services/media_services.dart';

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
        _errorMessage = e.toString();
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

    final results = await _profileService.uploadDocumentsBatch(
      authToken: widget.authToken,
      items: batchItems,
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
                      const Text(
                        'Verified Applicant Profile',
                        style: TextStyle(
                          fontSize: 16,
                          fontWeight: FontWeight.bold,
                          color: navy,
                        ),
                      ),
                      const SizedBox(height: 8),
                      for (final entry in profile.fields.entries)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 2),
                          child: Row(
                            children: [
                              Expanded(
                                flex: 2,
                                child: Text(
                                  entry.key.toUpperCase(),
                                  style: const TextStyle(
                                    fontWeight: FontWeight.w600,
                                    color: dustyBlue,
                                    fontSize: 12,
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
                  ),
                ),
              ),
            ],
            if (profile != null) ...[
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
                          children: [
                            Expanded(
                              child: Text(
                                doc.filename,
                                style: const TextStyle(
                                  fontWeight: FontWeight.bold,
                                  fontSize: 15,
                                  color: navy,
                                ),
                              ),
                            ),
                            Chip(
                              label: Text(
                                doc.verified ? 'Verified' : 'Review Needed',
                                style: const TextStyle(fontSize: 12),
                              ),
                              backgroundColor: doc.verified
                                  ? const Color(0xFFE6F4EA)
                                  : const Color(0xFFFFF3D6),
                            ),
                            IconButton(
                              onPressed: _loading
                                  ? null
                                  : () => _previewDocument(doc),
                              icon: const Icon(Icons.visibility_outlined),
                              tooltip: 'Preview Document',
                            ),
                            IconButton(
                              onPressed: _loading
                                  ? null
                                  : () => _deleteDocument(doc),
                              icon: const Icon(Icons.delete_outline),
                              tooltip: 'Delete Document',
                            ),
                          ],
                        ),
                        Text(
                          'Type: ${doc.documentType} • OCR: ${doc.ocrStatus} (${doc.ocrEngine})'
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
                                labelText: entry.key,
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

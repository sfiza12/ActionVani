import 'package:flutter/material.dart';

import '../../services/media_services.dart';
import '../../services/workflow_controller.dart';

class Receipt {
  final String applicationName;
  final String referenceNumber;
  final String submissionDate;

  const Receipt({
    required this.applicationName,
    required this.referenceNumber,
    required this.submissionDate,
  });
}

// Temporary sample data — not real submissions.
const List<Receipt> demoReceipts = [
  Receipt(
    applicationName: 'Scholarship Application',
    referenceNumber: 'AV-2026-001',
    submissionDate: '12 November 2026',
  ),
  Receipt(
    applicationName: 'Income Certificate',
    referenceNumber: 'AV-2026-002',
    submissionDate: '10 November 2026',
  ),
  Receipt(
    applicationName: 'Caste Certificate',
    referenceNumber: 'AV-2026-003',
    submissionDate: '08 November 2026',
  ),
];

class ReceiptsScreen extends StatefulWidget {
  const ReceiptsScreen({
    super.key,
    this.receipts = demoReceipts,
    this.workflowController,
    this.authToken,
    this.authProfileService,
  });

  final List<Receipt> receipts;
  final WorkflowController? workflowController;
  final String? authToken;
  final AuthProfileService? authProfileService;

  @override
  State<ReceiptsScreen> createState() => _ReceiptsScreenState();
}

class _ReceiptsScreenState extends State<ReceiptsScreen> {
  static const Color navy = Color(0xFF34495E);
  static const Color dustyBlue = Color(0xFF66869A);
  static const Color background = Color(0xFFEFF2F2);
  static const Color secondaryText = Color(0xFF5F6B7A);
  static const Color border = Color(0xFFD8DEE3);

  List<Map<String, dynamic>> _backendReceipts = const <Map<String, dynamic>>[];
  bool _loading = false;
  String? _downloadingId;
  String? _error;

  @override
  void initState() {
    super.initState();
    if (widget.authToken != null && widget.authToken!.isNotEmpty) {
      _loadBackendReceipts();
    }
  }

  Future<void> _loadBackendReceipts() async {
    final token = widget.authToken;
    if (token == null || token.isEmpty) return;
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final svc = widget.authProfileService ?? AuthProfileService();
      final list = await svc.listPortalReceipts(authToken: token);
      if (!mounted) return;
      setState(() {
        _backendReceipts = list;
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

  void _showMessage(BuildContext context, String message, {String? pdfUri}) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(message),
        behavior: SnackBarBehavior.floating,
        action: (pdfUri != null && pdfUri.isNotEmpty)
            ? SnackBarAction(
                label: 'Open',
                onPressed: () {
                  openSavedPdfUri(pdfUri);
                },
              )
            : null,
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final wf = widget.workflowController;
    if (wf == null) {
      return _buildScaffold(context, widget.receipts, liveRecords: const []);
    }
    return AnimatedBuilder(
      animation: wf,
      builder: (context, _) {
        final liveRecords = wf.receipts;
        return _buildScaffold(context, const [], liveRecords: liveRecords);
      },
    );
  }

  Widget _buildScaffold(
    BuildContext context,
    List<Receipt> staticReceipts, {
    required List<ReceiptRecord> liveRecords,
  }) {
    final isLive = widget.workflowController != null ||
        (widget.authToken != null && widget.authToken!.isNotEmpty);
    final hasItems = isLive
        ? (liveRecords.isNotEmpty || _backendReceipts.isNotEmpty)
        : staticReceipts.isNotEmpty;

    return Scaffold(
      backgroundColor: background,
      appBar: AppBar(
        backgroundColor: Colors.white,
        foregroundColor: navy,
        elevation: 0,
        title: const Text(
          'My Receipts',
          style: TextStyle(fontWeight: FontWeight.w700),
        ),
        actions: [
          if (widget.authToken != null && widget.authToken!.isNotEmpty)
            IconButton(
              onPressed: _loading ? null : _loadBackendReceipts,
              icon: const Icon(Icons.refresh),
              tooltip: 'Refresh Receipts',
            ),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : !hasItems
              ? _buildEmptyState(isLive: isLive)
              : ListView(
                  padding: const EdgeInsets.all(20),
                  children: [
                    if (_error != null) ...[
                      Text(_error!, style: const TextStyle(color: Color(0xFFB3261E))),
                      const SizedBox(height: 12),
                    ],
                const Text(
                  'Your application receipts',
                  style: TextStyle(
                    color: navy,
                    fontSize: 22,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 8),
                const Text(
                  'Access acknowledgement details for your applications.',
                  style: TextStyle(
                    color: secondaryText,
                    fontSize: 14,
                    height: 1.5,
                  ),
                ),
                const SizedBox(height: 18),

                if (!isLive) ...[
                  // Demo disclaimer
                  Container(
                    padding: const EdgeInsets.all(14),
                    decoration: BoxDecoration(
                      color: const Color(0xFFFFF4DF),
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(color: const Color(0xFFFFE0A3)),
                    ),
                    child: const Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Icon(
                          Icons.info_outline,
                          color: Color(0xFF9A6700),
                          size: 20,
                        ),
                        SizedBox(width: 10),
                        Expanded(
                          child: Text(
                            'Demo mode: These are sample receipts. '
                            'Real application receipts will appear '
                            'when submission is connected.',
                            style: TextStyle(
                              color: Color(0xFF795400),
                              fontSize: 13,
                              height: 1.5,
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 20),
                  ...staticReceipts.map(
                    (receipt) => _buildReceiptCard(context, receipt),
                  ),
                ] else ...[
                  for (final rec in _backendReceipts)
                    Container(
                      margin: const EdgeInsets.only(bottom: 16),
                      padding: const EdgeInsets.all(18),
                      decoration: BoxDecoration(
                        color: Colors.white,
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(color: border),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            (rec['reference_number'] ?? rec['receipt_id'] ?? 'Acknowledgement').toString(),
                            style: const TextStyle(
                              color: navy,
                              fontSize: 16,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                          const SizedBox(height: 6),
                          Text(
                            'Portal: ${(rec['portal_name'] ?? 'NSSAP').toString()} • Status: ${(rec['portal_status'] ?? 'Submitted').toString()}',
                            style: const TextStyle(color: secondaryText, fontSize: 13),
                          ),
                          if ((rec['created_at'] ?? '').toString().isNotEmpty) ...[
                            const SizedBox(height: 4),
                            Text(
                              'Submitted: ${rec['created_at']}',
                              style: const TextStyle(color: secondaryText, fontSize: 12),
                            ),
                          ],
                          const SizedBox(height: 12),
                          SizedBox(
                            width: double.infinity,
                            child: ElevatedButton.icon(
                              onPressed: (_downloadingId != null || widget.authToken == null)
                                  ? null
                                  : () async {
                                      final rid = (rec['receipt_id'] ?? '').toString();
                                      if (rid.isEmpty) return;
                                      setState(() => _downloadingId = rid);
                                      try {
                                        final svc = widget.authProfileService ?? AuthProfileService();
                                        final saved = await svc.downloadPortalReceiptToPhone(
                                          authToken: widget.authToken!,
                                          receiptId: rid,
                                        );
                                        if (!context.mounted) return;
                                        _showMessage(
                                          context,
                                          'Saved PDF to ${saved.displayPath}',
                                          pdfUri: saved.contentUri,
                                        );
                                      } catch (e) {
                                        if (!context.mounted) return;
                                        _showMessage(context, 'Download failed: $e');
                                      } finally {
                                        if (mounted) setState(() => _downloadingId = null);
                                      }
                                    },
                              icon: _downloadingId == rec['receipt_id']
                                  ? const SizedBox(
                                      width: 16,
                                      height: 16,
                                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                                    )
                                  : const Icon(Icons.picture_as_pdf_outlined, size: 18),
                              label: const Text('Download PDF Acknowledgement'),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ...liveRecords.map(
                    (record) => _buildLiveReceiptCard(context, record),
                  ),
                ],
              ],
            ),
    );
  }

  Widget _buildLiveReceiptCard(BuildContext context, ReceiptRecord record) {
    final wf = widget.workflowController!;
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Demo Submission: ${record.submissionId}',
            style: const TextStyle(
              color: navy,
              fontSize: 16,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            record.portalMessage,
            style: const TextStyle(color: secondaryText, fontSize: 13),
          ),
          if (record.note.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(
              record.note,
              style: const TextStyle(color: secondaryText, fontSize: 12),
            ),
          ],
          if (record.localFilePath != null) ...[
            const SizedBox(height: 8),
            Text(
              'Saved acknowledgement: ${record.localFilePath}',
              style: const TextStyle(
                color: Color(0xFF1F7A4C),
                fontSize: 12,
                fontWeight: FontWeight.w600,
              ),
            ),
          ],
          const SizedBox(height: 12),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              onPressed: () async {
                final file = await wf.downloadReceipt(record.submissionId);
                if (!context.mounted) return;
                if (file == null) {
                  _showMessage(context, 'Acknowledgement file is not available from backend.');
                  return;
                }
                final bytes = await file.readAsBytes();
                final saved = await savePdfBytesToPhoneDownloads(
                  bytes: bytes,
                  fileName: '${record.submissionId}_acknowledgement.pdf',
                  tempFile: file,
                );
                if (!context.mounted) return;
                _showMessage(
                  context,
                  'Saved acknowledgement to ${saved.displayPath}',
                  pdfUri: saved.contentUri,
                );
              },
              icon: const Icon(Icons.download_rounded, size: 18),
              label: const Text('Download Acknowledgement'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildReceiptCard(BuildContext context, Receipt receipt) {
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(18),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Receipt header
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Container(
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFFE4EDF1),
                  borderRadius: BorderRadius.circular(14),
                ),
                child: const Icon(
                  Icons.receipt_long_rounded,
                  color: dustyBlue,
                  size: 26,
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      receipt.applicationName,
                      style: const TextStyle(
                        color: navy,
                        fontSize: 16,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 7),
                    Text(
                      receipt.submissionDate,
                      style: const TextStyle(
                        color: secondaryText,
                        fontSize: 13,
                      ),
                    ),
                  ],
                ),
              ),
              Container(
                padding: const EdgeInsets.symmetric(
                  horizontal: 10,
                  vertical: 6,
                ),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF4DF),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: const Text(
                  'DEMO',
                  style: TextStyle(
                    color: Color(0xFF9A6700),
                    fontSize: 10,
                    fontWeight: FontWeight.w800,
                    letterSpacing: 0.5,
                  ),
                ),
              ),
            ],
          ),

          const SizedBox(height: 18),

          // Reference number
          Container(
            width: double.infinity,
            padding: const EdgeInsets.all(13),
            decoration: BoxDecoration(
              color: background,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'REFERENCE NUMBER',
                  style: TextStyle(
                    color: secondaryText,
                    fontSize: 11,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.6,
                  ),
                ),
                const SizedBox(height: 6),
                Text(
                  receipt.referenceNumber,
                  style: const TextStyle(
                    color: navy,
                    fontSize: 15,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.3,
                  ),
                ),
              ],
            ),
          ),

          const SizedBox(height: 16),

          const Divider(color: border),

          const SizedBox(height: 10),

          // Action buttons
          Row(
            children: [
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () {
                    _showMessage(
                      context,
                      'PDF viewing is not connected in demo mode.',
                    );
                  },
                  icon: const Icon(Icons.visibility_outlined, size: 17),
                  label: const Text('View'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: navy,
                    side: const BorderSide(color: border),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () {
                    _showMessage(
                      context,
                      'Receipt sharing is not connected in demo mode.',
                    );
                  },
                  icon: const Icon(Icons.share_outlined, size: 17),
                  label: const Text('Share'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: navy,
                    side: const BorderSide(color: border),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: OutlinedButton.icon(
                  onPressed: () {
                    _showMessage(
                      context,
                      'Printing is not connected in demo mode.',
                    );
                  },
                  icon: const Icon(Icons.print_outlined, size: 17),
                  label: const Text('Print'),
                  style: OutlinedButton.styleFrom(
                    foregroundColor: navy,
                    side: const BorderSide(color: border),
                    padding: const EdgeInsets.symmetric(vertical: 12),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildEmptyState({required bool isLive}) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(30),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              padding: const EdgeInsets.all(24),
              decoration: BoxDecoration(
                color: const Color(0xFFE4EDF1),
                shape: BoxShape.circle,
              ),
              child: const Icon(
                Icons.receipt_long_outlined,
                size: 55,
                color: dustyBlue,
              ),
            ),
            const SizedBox(height: 20),
            const Text(
              'No receipts yet',
              style: TextStyle(
                color: navy,
                fontSize: 21,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 10),
            const Text(
              'Your application acknowledgement receipts '
              'will appear here after submission.',
              textAlign: TextAlign.center,
              style: TextStyle(color: secondaryText, fontSize: 14, height: 1.6),
            ),
            if (!isLive) ...[
              const SizedBox(height: 18),
              Container(
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF4DF),
                  borderRadius: BorderRadius.circular(20),
                ),
                child: const Text(
                  'Submission feature not connected',
                  style: TextStyle(
                    color: Color(0xFF795400),
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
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

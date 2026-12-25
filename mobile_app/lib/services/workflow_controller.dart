import 'dart:async';
import 'dart:io';

import 'package:flutter/foundation.dart';

import 'backend_config.dart';
import 'media_services.dart';
import 'session_service.dart';
import 'sensitive_input.dart';
import 'websocket/websocket_message.dart';

enum ActivityStepStatus { pending, inProgress, completed, failed }

class ActivityStep {
  const ActivityStep({
    required this.id,
    required this.description,
    required this.status,
    this.errorMessage,
  });

  final String id;
  final String description;
  final ActivityStepStatus status;
  final String? errorMessage;

  ActivityStep copyWith({
    ActivityStepStatus? status,
    String? errorMessage,
    bool clearError = false,
  }) {
    return ActivityStep(
      id: id,
      description: description,
      status: status ?? this.status,
      errorMessage: clearError ? null : (errorMessage ?? this.errorMessage),
    );
  }
}

class ExtractedFormField {
  const ExtractedFormField({
    required this.label,
    required this.type,
    required this.required,
    this.tag,
  });

  final String label;
  final String type;
  final bool required;
  final String? tag;
}

class FillResultItem {
  const FillResultItem({
    required this.field,
    required this.status,
    required this.verified,
    required this.message,
  });

  final String field;
  final String status;
  final bool verified;
  final String message;
}

class ValidationSummary {
  const ValidationSummary({
    required this.nativeValid,
    required this.requiredValid,
  });

  final bool nativeValid;
  final bool requiredValid;
}

class AutomationProgress {
  const AutomationProgress({
    this.fieldsDiscovered = 0,
    this.mappingsAccepted = 0,
    this.fieldsFilled = 0,
    this.documentsUploaded = 0,
    this.missingFields = const <String>[],
  });

  final int fieldsDiscovered;
  final int mappingsAccepted;
  final int fieldsFilled;
  final int documentsUploaded;
  final List<String> missingFields;

  factory AutomationProgress.fromJson(Map<String, dynamic> json) {
    final rawMissing = json['missing_fields'];
    final missing = rawMissing is List
        ? rawMissing.whereType<String>().toList(growable: false)
        : const <String>[];
    return AutomationProgress(
      fieldsDiscovered: (json['fields_discovered'] as num?)?.toInt() ?? 0,
      mappingsAccepted: (json['mappings_accepted'] as num?)?.toInt() ?? 0,
      fieldsFilled: (json['fields_filled'] as num?)?.toInt() ?? 0,
      documentsUploaded: (json['documents_uploaded'] as num?)?.toInt() ?? 0,
      missingFields: missing,
    );
  }
}

class SubmissionOutcome {
  const SubmissionOutcome({
    required this.outcome,
    required this.portalMessage,
    required this.note,
    this.reference,
    this.submissionId,
    this.receiptAvailable = false,
    this.receiptUrl,
  });

  final String outcome;
  final String portalMessage;
  final String note;
  final String? reference;
  final String? submissionId;
  final bool receiptAvailable;
  final String? receiptUrl;
}

class WorkflowChatMessage {
  const WorkflowChatMessage({
    required this.text,
    required this.fromAssistant,
    this.audioPath,
  });

  final String text;
  final bool fromAssistant;
  final String? audioPath;
}

/// Coordinates the real Flutter-to-Backend workflow over [SessionService]
/// using the strict `{event, session_id, request_id, data}` contract.
class WorkflowController extends ChangeNotifier {
  WorkflowController({
    required SessionService sessionService,
    TtsService? ttsService,
    ReceiptService? receiptService,
    Duration requestTimeout = const Duration(seconds: 45),
  }) : _sessionService = sessionService,
       _ttsService = ttsService,
       _receiptService = receiptService ?? ReceiptService(),
       _requestTimeout = requestTimeout {
    _sessionService.addListener(_handleSessionServiceChanged);
    _subscription = _sessionService.messages.listen(
      _handleMessage,
      onError: (_) => _recordStreamError(),
    );
  }

  final SessionService _sessionService;
  final TtsService? _ttsService;
  final ReceiptService _receiptService;
  final Duration _requestTimeout;
  StreamSubscription<WebSocketMessage>? _subscription;

  String _languageCode = 'en';
  String? _detectedIntent;
  String? _targetScheme;
  bool _intentIsMock = false;
  bool _clarificationRequired = false;
  String _workflowStage = 'idle';
  String? _pendingField;
  List<String> _missingFields = const <String>[];
  List<String> _manualReviewFields = const <String>[];
  String? _authToken;
  String? get authToken => _authToken;
  bool _profilePreloaded = false;
  AutomationProgress? _automationProgress;

  void setAuthToken(String? token) {
    final clean = token?.trim();
    if (_authToken != clean) {
      _authToken = (clean == null || clean.isEmpty) ? null : clean;
      _profilePreloaded = false;
    }
  }

  AutomationProgress? get automationProgress => _automationProgress;
  String? _portalState;
  bool _requiresPortalLogin = false;
  bool _portalRegisterMode = false;
  bool _hasLinkedPortalAccount = false;
  String? _linkedPortalUsername;
  bool _stopAfterNavigate = false;
  String? _currentSectionTitle;
  String? _sectionWorkflowState;
  List<String> _completedSections = const <String>[];
  String? _pendingQuestionId;
  String? _pendingQuestionFieldKey;
  String? _pendingQuestionLabel;
  List<String> _pendingQuickReplies = const <String>[];
  String? _pendingDocumentSlot;
  String? _pendingDocumentLabel;
  bool _requiresManualBrowserBank = false;
  Map<String, dynamic> _bankPrefill = const {};
  bool _demoPortalBankingAllowed = false;
  List<Map<String, dynamic>> _documentChecklist = const [];
  List<String> _previewMissingWarnings = const [];
  String? _captchaChallengeId;
  String? _captchaImageBase64;
  String? _captchaError;
  String? _submittedScholarshipName;
  String? _submittedAt;
  String? _submittedPortalStatus;
  List<Map<String, dynamic>> _previewBlocks = const <Map<String, dynamic>>[];
  bool _captchaVerified = false;
  bool _readyForFinalSubmission = false;
  String? _declarationText;
  bool _declarationAccepted = false;
  String? _submissionConfirmationId;
  String? _submittedReferenceNumber;
  String? _submittedReceiptId;
  bool _acknowledgementAvailable = false;
  int _lastWorkflowSeq = 0;
  final Set<String> _timedOutRequestIds = <String>{};
  bool _reconciling = false;
  String? _pendingControlConfirmationAction;
  String? _pausedWorkflowStage;

  String? get portalState => _portalState;
  bool get isWorkflowPaused => _workflowStage == 'paused';
  String? get pendingControlConfirmationAction =>
      _pendingControlConfirmationAction;
  bool get requiresPortalLogin => _requiresPortalLogin;
  bool get portalRegisterMode => _portalRegisterMode;
  bool get hasLinkedPortalAccount => _hasLinkedPortalAccount;
  String? get linkedPortalUsername => _linkedPortalUsername;
  String? get currentSectionTitle => _currentSectionTitle;
  String? get sectionWorkflowState => _sectionWorkflowState;
  List<String> get completedSections => List.unmodifiable(_completedSections);
  String? get pendingQuestionId => _pendingQuestionId;
  String? get pendingQuestionFieldKey => _pendingQuestionFieldKey;
  String? get pendingQuestionLabel => _pendingQuestionLabel;
  List<String> get pendingQuickReplies => List.unmodifiable(_pendingQuickReplies);
  String? get pendingDocumentSlot => _pendingDocumentSlot;
  String? get pendingDocumentLabel => _pendingDocumentLabel;
  bool get requiresManualBrowserBank => _requiresManualBrowserBank;
  Map<String, dynamic> get bankPrefill => _bankPrefill;
  bool get demoPortalBankingAllowed => _demoPortalBankingAllowed;
  List<Map<String, dynamic>> get documentChecklist => _documentChecklist;
  List<String> get previewMissingWarnings => _previewMissingWarnings;
  String? get captchaChallengeId => _captchaChallengeId;
  String? get captchaImageBase64 => _captchaImageBase64;
  String? get captchaError => _captchaError;
  String? get submittedScholarshipName => _submittedScholarshipName;
  String? get submittedAt => _submittedAt;
  String? get submittedPortalStatus => _submittedPortalStatus;
  List<Map<String, dynamic>> get previewBlocks => List.unmodifiable(_previewBlocks);
  bool get captchaVerified => _captchaVerified;
  bool get readyForFinalSubmission => _readyForFinalSubmission;
  String? get declarationText => _declarationText;
  bool get declarationAccepted => _declarationAccepted;
  String? get submissionConfirmationId => _submissionConfirmationId;
  String? get submittedReferenceNumber => _submittedReferenceNumber;
  String? get submittedReceiptId => _submittedReceiptId;
  bool get acknowledgementAvailable => _acknowledgementAvailable;

  Future<bool> submitBankDetails(Map<String, dynamic> bankData) async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'fill',
        event: 'bank.submit',
        data: <String, dynamic>{
          ...bankData,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'DOCUMENTS_READY' ||
          _sectionWorkflowState == 'WAIT_FOR_MISSING_DOCUMENT' ||
          _sectionWorkflowState == 'WAIT_FOR_REVIEW_CONFIRMATION';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> checkManualBankCompletion() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'fill',
        event: 'bank.manual_check',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'DOCUMENTS_READY' ||
          _sectionWorkflowState == 'WAIT_FOR_MISSING_DOCUMENT' ||
          _sectionWorkflowState == 'WAIT_FOR_REVIEW_CONFIRMATION';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> fetchApplicationPreview() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'validate',
        event: 'preview.fetch',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'WAIT_FOR_REVIEW_CONFIRMATION';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> confirmApplicationReview({required bool confirmed}) async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'validate',
        event: 'preview.confirm_review',
        data: <String, dynamic>{
          'confirmed': confirmed,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'WAIT_FOR_MANUAL_CAPTCHA';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> verifyManualCaptcha(String challengeAnswer) async {
    if (_disposed || _busy) return false;
    final clean = challengeAnswer.trim();
    if (clean.isEmpty) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _captchaError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'validate',
        event: 'captcha.verify',
        data: <String, dynamic>{
          'challenge_answer': clean,
          if (_captchaChallengeId != null) 'challenge_id': _captchaChallengeId,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _captchaVerified;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> refreshCaptcha() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _captchaError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'validate',
        event: 'captcha.refresh',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _captchaImageBase64 != null && _captchaImageBase64!.isNotEmpty;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<void> readPreviewSummaryAloud() async {
    if (_previewBlocks.isEmpty) return;
    final parts = <String>[];
    for (final block in _previewBlocks) {
      final title = _safeBackendText(block['title'] as String?);
      if (title.isNotEmpty) {
        parts.add(title);
      }
      final rows = block['rows'];
      if (rows is List) {
        for (final r in rows.whereType<Map>()) {
          final lbl = _safeBackendText(r['label']?.toString());
          final low = lbl.toLowerCase();
          if (low.contains('account') ||
              low.contains('ifsc') ||
              low.contains('password') ||
              low.contains('aadhaar') ||
              low.contains('pan')) {
            continue;
          }
          final val = _safeBackendText(r['value']?.toString());
          if (lbl.isNotEmpty && val.isNotEmpty) {
            parts.add('$lbl: $val');
          }
        }
      }
    }
    if (parts.isNotEmpty) {
      _speakSafe(parts.join('. '));
    }
  }

  Future<bool> fetchFinalDeclaration() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'validate',
        event: 'declaration.fetch',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return (_declarationText ?? '').isNotEmpty;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> acceptFinalDeclaration({required bool accepted}) async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'confirm',
        event: 'declaration.accept',
        data: <String, dynamic>{
          'accepted': accepted,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _declarationAccepted;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> executeFinalSubmission({required bool confirmed}) async {
    if (_disposed || _busy) return false;
    if (!confirmed) return false;
    final confId = _submissionConfirmationId;
    if (confId == null || confId.isEmpty) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'confirm',
        event: 'submission.execute',
        data: <String, dynamic>{
          'confirmed': true,
          'confirmation_id': confId,
          'draft_revision': _draftRevision,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'SUBMISSION_SUCCESS';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<bool> retryAcknowledgementDownload() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();
    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'receipt',
        event: 'receipt.retry_download',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _acknowledgementAvailable;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Runs intelligent document matching and Playwright attachment (`documents.execute`).
  Future<bool> executeDocumentUploads() async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'fill',
        event: 'documents.execute',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState == 'DOCUMENTS_READY';
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Executes the active multi-section loop (`section.execute`).
  Future<bool> executeActiveSection({
    Map<String, dynamic>? values,
    bool advance = true,
    bool autoContinue = true,
  }) async {
    if (_disposed || _busy) return false;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'fill',
        event: 'section.execute',
        data: <String, dynamic>{
          if (values != null && values.isNotEmpty) 'values': values,
          'advance': advance,
          'auto_continue': autoContinue,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState != 'VALIDATION_ERROR';
    } catch (_) {
      if (_isCurrentGeneration(generation) && _sessionService.isSessionReady) {
        Future<void>.microtask(reconcileWorkflowState);
      }
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Submits a structured or conversational answer for [_pendingQuestionId] (`section.answer`).
  Future<bool> submitSectionAnswer(
    dynamic value, {
    bool advance = true,
    bool autoContinue = true,
    String? audioPath,
  }) async {
    if (_disposed || _busy || _pendingQuestionId == null) return false;
    final strVal = value.toString().trim();
    if (strVal.isEmpty) return false;
    if (SensitiveInput.containsSensitiveInput(strVal)) {
      const safeNotice =
          'Sensitive information cannot be submitted through workflow text input.';
      _lastError = safeNotice;
      _messages.add(
        const WorkflowChatMessage(text: safeNotice, fromAssistant: true),
      );
      _notify();
      return false;
    }

    _busy = true;
    final generation = _workflowGeneration;
    final qid = _pendingQuestionId!;
    _lastError = null;
    _messages.add(
      WorkflowChatMessage(
        text: strVal,
        fromAssistant: false,
        audioPath: audioPath,
      ),
    );
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'fill',
        event: 'section.answer',
        data: <String, dynamic>{
          'question_id': qid,
          'value': value,
          'advance': advance,
          'auto_continue': autoContinue,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _sectionWorkflowState != 'VALIDATION_ERROR';
    } catch (_) {
      if (_isCurrentGeneration(generation) && _sessionService.isSessionReady) {
        Future<void>.microtask(reconcileWorkflowState);
      }
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Synchronizes the mobile controller with the authoritative backend workflow state.
  Future<void> reconcileWorkflowState() async {
    if (_disposed || _reconciling || !_sessionService.isSessionReady) return;
    _reconciling = true;
    try {
      final reqId = _sessionService.sendEvent('workflow.state_sync', <String, dynamic>{
        if (_authToken != null) 'auth_token': _authToken,
        'language': _languageCode,
      });
      _timedOutRequestIds.add(reqId);
    } catch (_) {
      // Best-effort reconciliation.
    } finally {
      _reconciling = false;
    }
  }

  void openPortalAuthPrompt({bool register = false}) {
    _portalRegisterMode = register;
    _requiresPortalLogin = true;
    _notify();
  }

  void dismissPortalLoginPrompt() {
    if (!_requiresPortalLogin) return;
    _requiresPortalLogin = false;
    _messages.add(
      const WorkflowChatMessage(
        text: 'Portal sign-in was cancelled. You can retry when ready.',
        fromAssistant: true,
      ),
    );
    _notify();
  }

  /// Submits NSSAP portal credentials over the active WebSocket without
  /// storing them in local history, drafts, or logs.
  Future<bool> submitPortalLogin({
    required String username,
    required String password,
  }) async {
    if (_disposed || _busy) return false;
    final cleanUser = username.trim();
    if (cleanUser.isEmpty || password.trim().isEmpty) return false;

    final activeWsUrl = _sessionService.currentWebsocketUrl;
    if (activeWsUrl.startsWith('ws://') && !BackendConfig.allowPlaintextLocalDev) {
      const msg =
          'Plaintext portal credential transfer is disabled outside explicit local development mode.';
      _lastError = msg;
      _messages.add(const WorkflowChatMessage(text: msg, fromAssistant: true));
      _notify();
      return false;
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _requiresPortalLogin = false;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'extract',
        event: 'portal.login',
        data: <String, dynamic>{
          'username': cleanUser,
          'password': password,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      final loggedIn = _portalState == 'application_form';
      if (loggedIn) {
        _busy = false;
        await executeActiveSection(autoContinue: true);
      }
      return loggedIn;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Registers a new NSSAP portal account over the active WebSocket without
  /// storing credentials in local history, drafts, or logs.
  Future<bool> submitPortalRegister({
    required String fullName,
    required String username,
    required String email,
    required String mobile,
    required String password,
  }) async {
    if (_disposed || _busy) return false;
    final cleanUser = username.trim();
    if (cleanUser.isEmpty ||
        password.trim().isEmpty ||
        fullName.trim().isEmpty ||
        email.trim().isEmpty ||
        mobile.trim().isEmpty) {
      return false;
    }

    final activeWsUrl = _sessionService.currentWebsocketUrl;
    if (activeWsUrl.startsWith('ws://') && !BackendConfig.allowPlaintextLocalDev) {
      const msg =
          'Plaintext portal credential transfer is disabled outside explicit local development mode.';
      _lastError = msg;
      _messages.add(const WorkflowChatMessage(text: msg, fromAssistant: true));
      _notify();
      return false;
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _requiresPortalLogin = false;
    _portalRegisterMode = false;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'extract',
        event: 'portal.register',
        data: <String, dynamic>{
          'full_name': fullName.trim(),
          'username': cleanUser,
          'email': email.trim(),
          'mobile': mobile.trim(),
          'password': password,
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      final registered = _portalState == 'application_form';
      if (registered) {
        _busy = false;
        await executeActiveSection(autoContinue: true);
      }
      return registered;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Map<String, dynamic> _navigatePayload() => <String, dynamic>{
    if (_authToken != null) 'auth_token': _authToken,
    if (_targetScheme != null) 'scheme': _targetScheme,
  };
  bool _consentConfirmed = false;
  bool _lastSubmitNeededClarification = false;
  final List<ReceiptRecord> _receipts = <ReceiptRecord>[];

  String? _activeSessionId;
  int _sessionRevision = 0;
  int _draftRevision = 0;
  bool _navigated = false;
  bool _disposed = false;
  bool _busy = false;
  int _workflowGeneration = 0;
  String? _lastError;

  final Map<String, String> _draftFields = <String, String>{};
  List<ExtractedFormField> _extractedFields = const <ExtractedFormField>[];
  List<FillResultItem> _fillResults = const <FillResultItem>[];
  ValidationSummary? _validationSummary;
  List<String> _aiIssues = const <String>[];
  String? _aiStatus;
  bool _readyForReview = false;
  String? _confirmationId;
  SubmissionOutcome? _submissionOutcome;
  static const String _initialGreeting =
      'Enter your application details below (for example: name: Asha Rao, dob: 2002-04-23, gender: female) to start.';

  final List<WorkflowChatMessage> _messages = <WorkflowChatMessage>[
    const WorkflowChatMessage(text: _initialGreeting, fromAssistant: true),
  ];
  List<ActivityStep> _activities = const <ActivityStep>[];

  Completer<void>? _pendingTurn;
  String? _pendingRequestId;
  String? _pendingActivityId;

  int get sessionRevision => _sessionRevision;
  int get draftRevision => _draftRevision;
  bool get isBusy => _busy;
  String? get lastError => _lastError;
  Map<String, String> get draftFields => Map.unmodifiable(_draftFields);
  List<ExtractedFormField> get extractedFields => _extractedFields;
  List<FillResultItem> get fillResults => _fillResults;
  ValidationSummary? get validationSummary => _validationSummary;
  List<String> get aiIssues => _aiIssues;
  String? get aiStatus => _aiStatus;
  bool get readyForReview => _readyForReview;
  String? get confirmationId => _confirmationId;
  SubmissionOutcome? get submissionOutcome => _submissionOutcome;
  List<WorkflowChatMessage> get messages => List.unmodifiable(_messages);
  List<ActivityStep> get activities => List.unmodifiable(_activities);
  String get languageCode => _languageCode;
  String? get detectedIntent => _detectedIntent;
  String? get targetScheme => _targetScheme;
  bool get intentIsMock => _intentIsMock;
  bool get clarificationRequired => _clarificationRequired;
  String get workflowStage => _workflowStage;
  String? get pendingField => _pendingField;
  List<String> get missingFields => _missingFields;
  List<String> get manualReviewFields => _manualReviewFields;
  bool get consentConfirmed => _consentConfirmed;
  bool get isWorkflowActive =>
      (!_clarificationRequired &&
          _detectedIntent != null &&
          _detectedIntent != 'unknown') ||
      _navigated ||
      _draftFields.isNotEmpty;
  bool get showApplicationPreview =>
      _missingFields.isEmpty &&
      (_readyForReview || _manualReviewFields.isNotEmpty);
  List<ReceiptRecord> get receipts => List.unmodifiable(_receipts);

  void setLanguageCode(String code) {
    final normalized = code.trim().toLowerCase();
    final next = (normalized == 'hi' || normalized == 'kn') ? normalized : 'en';
    final changed = _languageCode != next;
    _languageCode = next;
    if (changed &&
        _sessionService.state == SessionConnectionState.connected) {
      try {
        _sessionService.sendEvent('session.language', <String, dynamic>{
          'language': next,
        });
      } catch (_) {
        // Non-fatal: next workflow event also includes language.
      }
    }
    _notify();
  }

  void _speakSafe(String text) {
    final tts = _ttsService;
    if (tts == null || _disposed) return;
    unawaited(tts.speak(text, languageCode: _languageCode));
  }

  void _initPipelineSteps() {
    _activities = const <ActivityStep>[
      ActivityStep(
        id: 'connect',
        description: 'Connecting to ActionVani',
        status: ActivityStepStatus.pending,
      ),
      ActivityStep(
        id: 'submit',
        description: 'Saving your application details',
        status: ActivityStepStatus.pending,
      ),
      ActivityStep(
        id: 'navigate',
        description: 'Opening the application page',
        status: ActivityStepStatus.pending,
      ),
      ActivityStep(
        id: 'extract',
        description: 'Reading application fields',
        status: ActivityStepStatus.pending,
      ),
      ActivityStep(
        id: 'fill',
        description: 'Filling supported information and checking details',
        status: ActivityStepStatus.pending,
      ),
      ActivityStep(
        id: 'confirm',
        description: 'Waiting for your confirmation',
        status: ActivityStepStatus.pending,
      ),
    ];
  }

  void _setStepStatus(
    String id,
    ActivityStepStatus status, {
    String? errorMessage,
  }) {
    _activities = _activities
        .map(
          (step) => step.id == id
              ? step.copyWith(
                  status: status,
                  errorMessage: errorMessage,
                  clearError: errorMessage == null,
                )
              : step,
        )
        .toList(growable: false);
    _notify();
  }

  void _notify() {
    if (!_disposed) {
      notifyListeners();
    }
  }

  void _appendAssistantMessage(String text) {
    final clean = text.trim();
    if (clean.isEmpty) return;
    if (_messages.isNotEmpty &&
        _messages.last.fromAssistant &&
        _messages.last.text.trim() == clean) {
      return;
    }
    _messages.add(WorkflowChatMessage(text: clean, fromAssistant: true));
  }

  /// Returns whether [key] names a credential, CAPTCHA, or restricted ID/bank field.
  static bool isSensitiveKey(String key) => SensitiveInput.isSensitiveKey(key);

  /// Returns whether [value] matches known credential, token, or secret patterns.
  static bool containsSensitiveValue(String value) =>
      SensitiveInput.containsSensitiveValue(value);

  /// Parses `key: value` text into safe draft fields while flagging whether any
  /// sensitive key or credential/token pattern was detected.
  static ({Map<String, dynamic> fields, bool hasSensitiveData})
  parseAndSanitizeText(String input) =>
      SensitiveInput.parseAndSanitizeText(input);

  /// Parses simple `key: value` comma/newline-separated user text into a safe
  /// draft patch, excluding sensitive credential and identity keys.
  static Map<String, dynamic> parseKeyValueText(String input) {
    return parseAndSanitizeText(input).fields;
  }

  static const String _genericWorkflowError =
      'The backend could not complete this step. Please review your details and try again.';

  static String _safeWorkflowError(String? message) {
    final candidate = message?.trim();
    if (candidate == null ||
        candidate.isEmpty ||
        SensitiveInput.containsSensitiveInput(candidate)) {
      return _genericWorkflowError;
    }
    return candidate;
  }

  static String _safeBackendText(String? value, {String fallback = ''}) =>
      SensitiveInput.sanitizeDisplayText(value, fallback: fallback);

  static bool _isExplicitServiceSwitch(String input) {
    final lower = input.toLowerCase();
    return lower.contains('change service') ||
        lower.contains('switch service') ||
        lower.contains('different service') ||
        lower.contains('start over') ||
        lower.contains('new application');
  }

  static bool _isStatusCheckQuery(String input) {
    final lower = input.toLowerCase();
    return lower.contains('application status') ||
        lower.contains('check status') ||
        lower.contains('check my status') ||
        lower.contains('track application') ||
        lower.contains('track my application');
  }

  /// Guards against uncertain voice transcriptions before routing into the
  /// conversational workflow.
  Future<void> handleVoiceTranscript(
    SpeechTranscriptionResult result, {
    String? audioPath,
  }) async {
    if (_disposed || _busy) return;
    final clean = result.transcript.trim();
    final lowConfidence =
        result.confidence != null && result.confidence! < 0.55;
    if (clean.isEmpty || lowConfidence) {
      const retryPrompt =
          'I could not hear that clearly. Could you please repeat?';
      _messages.add(
        const WorkflowChatMessage(text: retryPrompt, fromAssistant: true),
      );
      _speakSafe(retryPrompt);
      _notify();
      return;
    }
    await submitNaturalOrStructuredInput(clean, audioPath: audioPath);
  }

  /// Queries the backend for current application or receipt tracking status.
  Future<void> checkApplicationStatus() async {
    if (_disposed || _busy) return;
    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _messages.add(
      const WorkflowChatMessage(
        text: 'Check my application status',
        fromAssistant: false,
      ),
    );
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return;
      final subId =
          _submissionOutcome?.submissionId ??
          (_receipts.isNotEmpty ? _receipts.last.submissionId : null);
      await _sendAndAwait(
        activityId: 'connect',
        event: 'application.status_check',
        data: <String, dynamic>{
          if (subId != null) 'submission_id': subId,
        },
      );
    } catch (_) {
      // Recorded via _lastError.
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Parses explicit natural-language workflow-control commands (restart, new
  /// conversation, pause, resume, cancel, refresh, status, use uploaded docs).
  static String? parseWorkflowControlCommand(String input) {
    final cleaned = input
        .trim()
        .toLowerCase()
        .replaceAll(RegExp(r'[.!?]+$'), '')
        .trim();
    if (cleaned.isEmpty || cleaned.length > 80) return null;

    if (RegExp(
      r"^(?:let'?s\s+)?(?:start\s+again|start\s+over|begin\s+again|"
      r"start\s+from\s+scratch|start\s+fresh(?:\s+application)?|"
      r"new\s+application|fresh\s+application|"
      r"restart(?:\s+(?:the\s+)?(?:application|form|workflow|scholarship))?|"
      r"reset(?:\s+(?:the\s+)?(?:application|form|workflow))?|"
      r"phir\s+se\s+shuru(?:\s+karo)?)$",
    ).hasMatch(cleaned)) {
      return 'restart_application';
    }
    if (RegExp(
      r'^(?:start\s+(?:a\s+)?)?(?:new\s+conversation|new\s+chat|'
      r'fresh\s+conversation|start\s+fresh|clear\s+chat)$',
    ).hasMatch(cleaned)) {
      return 'new_conversation';
    }
    if (RegExp(
      r'^(?:cancel|abort|quit|stop)(?:\s+(?:this|the|my))?'
      r'(?:\s+(?:application|scholarship|workflow|process))?$',
    ).hasMatch(cleaned)) {
      return 'cancel_application';
    }
    if (RegExp(
      r'^(?:pause(?:\s+(?:the\s+)?(?:application|workflow|process))?|'
      r'stop\s+for\s+now|hold\s+on|ruko)$',
    ).hasMatch(cleaned)) {
      return 'pause_workflow';
    }
    if (RegExp(
      r'^(?:(?:please\s+)?(?:resume|continue)(?:\s+(?:from\s+where\s+(?:you|we)\s+(?:stopped|left\s+off)|where\s+we\s+left\s+off|(?:with\s+)?(?:the\s+)?(?:existing\s+)?(?:application|workflow|process|form|draft)))?|'
      r'proceed(?:\s+(?:with\s+)?(?:the\s+)?(?:application|workflow|form))?|'
      r'keep\s+going|go\s+ahead|move\s+forward|next\s+step)$',
    ).hasMatch(cleaned)) {
      return 'resume_workflow';
    }
    if (RegExp(
      r'^(?:refresh(?:\s+status)?|check\s+status|current\s+status|'
      r'where\s+are\s+we|status)$',
    ).hasMatch(cleaned)) {
      return 'refresh_status';
    }
    if (RegExp(
      r"^(?:what(?:'s|\s+is)\s+(?:missing|left|completed|filled)|"
      r'which\s+fields\s+are\s+(?:missing|filled)|show\s+progress)$',
    ).hasMatch(cleaned)) {
      return 'summarize_missing';
    }
    if (RegExp(
      r'^(?:(?:please\s+)?(?:use|check|get|take|fetch|pull|read|load|apply)\s+'
      r'(?:the\s+)?(?:information|info|data|details|values?)?\s*(?:from\s+)?'
      r'(?:my\s+|the\s+)?(?:uploaded\s+|profile\s+|saved\s+)?'
      r'(?:documents?|files?|certificates?|marks?\s*cards?|aadhaar|id)'
      r'(?:\s+(?:information|info|data|details|values?|again))?|'
      r'(?:please\s+)?(?:re)?check\s+(?:my\s+|the\s+)?(?:uploaded\s+)?documents(?:\s+again)?|'
      r'reload\s+documents|search\s+my\s+documents|look\s+in\s+my\s+documents)$',
    ).hasMatch(cleaned)) {
      return 'use_uploaded_docs';
    }
    if (RegExp(
      r'^(?:(?:i\s+(?:have\s+)?)?(?:completed|filled|entered|saved|done\s+with)\s+(?:the\s+)?bank(?:ing)?\s+(?:details|info|information|section)(?:\s+manually)?|'
      r'bank(?:ing)?\s+details\s+(?:completed|done|filled)|'
      r'check\s+bank(?:ing)?\s+(?:details|section))$',
    ).hasMatch(cleaned)) {
      return 'check_manual_banking';
    }
    return null;
  }

  /// Executes a workflow lifecycle control action locally and on the backend
  /// while preserving uploaded documents, saved profile, auth, and receipts.
  Future<void> executeWorkflowControl(
    String action, {
    bool confirm = false,
    String? userDisplayText,
  }) async {
    if (_disposed || _busy) return;
    if (userDisplayText != null && userDisplayText.trim().isNotEmpty) {
      _messages.add(
        WorkflowChatMessage(text: userDisplayText.trim(), fromAssistant: false),
      );
    }

    if ((action == 'restart_application' || action == 'cancel_application') &&
        !confirm) {
      _pendingControlConfirmationAction = action;
      _pendingQuickReplies = const <String>['Confirm', 'Keep current'];
      _messages.add(
        WorkflowChatMessage(
          text: action == 'restart_application'
              ? 'Are you sure you want to restart this application? Your uploaded documents, saved profile, and receipts will stay safe.'
              : 'Are you sure you want to cancel this application? Your uploaded documents, saved profile, and receipts will stay safe.',
          fromAssistant: true,
        ),
      );
      _notify();
      return;
    }

    _pendingControlConfirmationAction = null;
    if (action == 'new_conversation') {
      _resetForNewSession(_activeSessionId);
      if (_sessionService.isSessionReady) {
        _busy = true;
        _notify();
        try {
          await _sendAndAwait(
            activityId: 'control',
            event: 'workflow.control',
            data: <String, dynamic>{
              'action': 'new_conversation',
              'confirm': true,
              if (_authToken != null) 'auth_token': _authToken,
            },
          );
        } catch (_) {
          // Local fresh conversation is already ready.
        } finally {
          if (!_disposed) {
            _busy = false;
            _notify();
          }
        }
      }
      return;
    }

    if (action == 'restart_application' || action == 'cancel_application') {
      final preservedMessages = List<WorkflowChatMessage>.from(_messages);
      _resetForNewSession(_activeSessionId);
      _messages
        ..clear()
        ..addAll(preservedMessages);
      if (action == 'cancel_application') {
        _workflowStage = 'cancelled';
      }
      _messages.add(
        WorkflowChatMessage(
          text: action == 'restart_application'
              ? 'Application restarted. Your uploaded documents, saved profile, and receipts are still preserved.'
              : 'Application cancelled. Your uploaded documents, saved profile, and receipts are still safe.',
          fromAssistant: true,
        ),
      );
      _notify();
      if (_sessionService.isSessionReady) {
        _busy = true;
        _notify();
        try {
          await _sendAndAwait(
            activityId: 'control',
            event: 'workflow.control',
            data: <String, dynamic>{
              'action': action,
              'confirm': true,
              if (_authToken != null) 'auth_token': _authToken,
            },
          );
        } catch (_) {
          // Local reset succeeded.
        } finally {
          if (!_disposed) {
            _busy = false;
            _notify();
          }
        }
      }
      return;
    }

    if (action == 'pause_workflow') {
      if (_workflowStage != 'paused') {
        _pausedWorkflowStage = _workflowStage;
      }
      _workflowStage = 'paused';
      _messages.add(
        const WorkflowChatMessage(
          text:
              'Workflow paused. Tap Resume or say "resume" whenever you are ready to continue.',
          fromAssistant: true,
        ),
      );
      _notify();
      if (_sessionService.isSessionReady) {
        try {
          await _sendAndAwait(
            activityId: 'control',
            event: 'workflow.control',
            data: <String, dynamic>{
              'action': 'pause_workflow',
              if (_authToken != null) 'auth_token': _authToken,
            },
          );
        } catch (_) {}
      }
      return;
    }

    if (action == 'resume_workflow') {
      _workflowStage = _pausedWorkflowStage ??
          (_pendingQuestionId != null ? 'collecting_details' : 'idle');
      _pausedWorkflowStage = null;
      if (_sessionService.isSessionReady) {
        _busy = true;
        _notify();
        try {
          await _sendAndAwait(
            activityId: 'control',
            event: 'workflow.control',
            data: <String, dynamic>{
              'action': 'resume_workflow',
              if (_authToken != null) 'auth_token': _authToken,
            },
          );
          return;
        } catch (_) {
          // Fall through to local resume message.
        } finally {
          if (!_disposed) {
            _busy = false;
            _notify();
          }
        }
      }
      _messages.add(
        WorkflowChatMessage(
          text: _pendingQuestionLabel != null
              ? 'Resuming your application. Please provide $_pendingQuestionLabel.'
              : 'Resumed. You can continue your scholarship application.',
          fromAssistant: true,
        ),
      );
      _notify();
      return;
    }

    if (action == 'refresh_status' ||
        action == 'summarize_missing' ||
        action == 'use_uploaded_docs' ||
        action == 'check_manual_banking') {
      if (_sessionService.isSessionReady) {
        _busy = true;
        _notify();
        try {
          await _sendAndAwait(
            activityId: 'control',
            event: 'workflow.control',
            data: <String, dynamic>{
              'action': action,
              if (_authToken != null) 'auth_token': _authToken,
            },
          );
        } catch (_) {
          _messages.add(
            WorkflowChatMessage(
              text: _buildLocalWorkflowSummary(action),
              fromAssistant: true,
            ),
          );
        } finally {
          if (!_disposed) {
            _busy = false;
            _notify();
          }
        }
      } else {
        _messages.add(
          WorkflowChatMessage(
            text: _buildLocalWorkflowSummary(action),
            fromAssistant: true,
          ),
        );
        _notify();
      }
    }
  }

  String _buildLocalWorkflowSummary(String action) {
    if (action == 'use_uploaded_docs') {
      return 'Your uploaded documents and verified profile will be loaded automatically when you start or continue your application.';
    }
    final parts = <String>[];
    if (_currentSectionTitle != null && _currentSectionTitle!.isNotEmpty) {
      parts.add('Current section: $_currentSectionTitle.');
    }
    if (_completedSections.isNotEmpty) {
      parts.add('Completed: ${_completedSections.join(', ')}.');
    }
    if (_pendingQuestionLabel != null && _pendingQuestionLabel!.isNotEmpty) {
      parts.add('Waiting for: $_pendingQuestionLabel.');
    }
    if (parts.isEmpty) {
      parts.add('Current status: $_workflowStage.');
    }
    return parts.join(' ');
  }

  /// Handles either structured `key: value` details, conversational answers in
  /// an active workflow, or initial service intent classification.
  Future<void> submitNaturalOrStructuredInput(
    String rawInput, {
    String? audioPath,
  }) async {
    if (_disposed || _busy) return;
    final trimmed = rawInput.trim();
    if (trimmed.isEmpty) return;

    if (_pendingControlConfirmationAction != null) {
      final lower = trimmed.toLowerCase();
      final pendingAction = _pendingControlConfirmationAction!;
      if (lower == 'confirm' ||
          lower == 'confirm restart' ||
          lower == 'yes' ||
          lower == 'yes, restart' ||
          lower == 'yes, cancel') {
        _pendingQuickReplies = const <String>[];
        await executeWorkflowControl(
          pendingAction,
          confirm: true,
          userDisplayText: trimmed,
        );
        return;
      }
      if (lower == 'keep current' ||
          lower == 'cancel restart' ||
          lower == 'no' ||
          lower == 'never mind' ||
          lower == 'keep') {
        _pendingControlConfirmationAction = null;
        _pendingQuickReplies = const <String>[];
        _messages.add(WorkflowChatMessage(text: trimmed, fromAssistant: false));
        _messages.add(
          const WorkflowChatMessage(
            text: 'Okay, keeping your current application progress.',
            fromAssistant: true,
          ),
        );
        _notify();
        return;
      }
    }

    final lowerInput = trimmed.toLowerCase();
    if (lowerInput == 'login' ||
        lowerInput == 'login to nssap' ||
        lowerInput == 'sign in' ||
        lowerInput == 'sign in to nssap') {
      _messages.add(WorkflowChatMessage(text: trimmed, fromAssistant: false));
      openPortalAuthPrompt(register: false);
      return;
    }
    if (lowerInput == 'register account' ||
        lowerInput == 'register nssap account' ||
        lowerInput == 'register new account' ||
        lowerInput == 'register') {
      _messages.add(WorkflowChatMessage(text: trimmed, fromAssistant: false));
      openPortalAuthPrompt(register: true);
      return;
    }

    final controlAction = parseWorkflowControlCommand(trimmed);
    if (controlAction != null) {
      await executeWorkflowControl(controlAction, userDisplayText: trimmed);
      return;
    }

    if (_isStatusCheckQuery(trimmed)) {
      await checkApplicationStatus();
      return;
    }

    final parsed = parseAndSanitizeText(trimmed);
    if (parsed.hasSensitiveData) {
      await submitTextRequest(
        parsed.fields,
        userDisplayText: trimmed,
        containsSensitiveInput: true,
      );
      return;
    }

    if (_pendingQuestionId != null) {
      await submitSectionAnswer(trimmed, audioPath: audioPath);
      return;
    }

    if (parsed.fields.isNotEmpty) {
      await submitTextRequest(
        parsed.fields,
        userDisplayText: trimmed,
        audioPath: audioPath,
      );
      return;
    }

    if (isWorkflowActive && !_isExplicitServiceSwitch(trimmed)) {
      await submitNaturalLanguageAnswer(trimmed, audioPath: audioPath);
      return;
    }

    await classifyIntent(trimmed, audioPath: audioPath);
  }

  /// Sends a natural-language conversational answer in the active workflow
  /// (`user.text.submit` with `text` and `pending_field`) and updates form state.
  Future<void> submitNaturalLanguageAnswer(
    String text, {
    String? audioPath,
  }) async {
    if (_disposed || _busy) return;
    final clean = text.trim();
    if (clean.isEmpty) return;
    if (SensitiveInput.containsSensitiveInput(clean)) {
      const safeNotice =
          'Sensitive information (such as passwords, OTPs, tokens, Aadhaar/PAN, or bank details) cannot be submitted through workflow text input.';
      _lastError = safeNotice;
      _messages.add(
        const WorkflowChatMessage(text: safeNotice, fromAssistant: true),
      );
      _notify();
      return;
    }

    if (!_sessionService.isSessionReady && _activeSessionId != null) {
      _resetForNewSession(null);
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _lastSubmitNeededClarification = false;
    _submissionOutcome = null;
    _workflowStage = 'collecting_details';
    _messages.add(
      WorkflowChatMessage(
        text: clean,
        fromAssistant: false,
        audioPath: audioPath,
      ),
    );
    if (_activities.isEmpty) {
      _initPipelineSteps();
    }
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return;
      if (_authToken != null && !_profilePreloaded) {
        await _sendAndAwait(
          activityId: 'connect',
          event: 'profile.preload',
          data: <String, dynamic>{
            'auth_token': _authToken,
            'scheme': _targetScheme ?? 'ssp',
          },
        );
        if (!_isCurrentGeneration(generation)) return;
      }
      await _sendAndAwait(
        activityId: 'submit',
        event: 'user.text.submit',
        data: <String, dynamic>{
          'text': clean,
          'revision': _sessionRevision,
          if (_pendingField != null) 'pending_field': _pendingField,
        },
      );
      if (!_isCurrentGeneration(generation) || _lastSubmitNeededClarification) {
        return;
      }

      if (!_navigated) {
        await _sendAndAwait(
          activityId: 'navigate',
          event: 'form.navigate',
          data: _navigatePayload(),
        );
        if (!_isCurrentGeneration(generation)) return;
        if (_stopAfterNavigate) return;
      } else {
        _setStepStatus('navigate', ActivityStepStatus.completed);
        if (_stopAfterNavigate) return;
      }

      if (_extractedFields.isEmpty) {
        await _sendAndAwait(
          activityId: 'extract',
          event: 'form.extract',
          data: const <String, dynamic>{},
        );
        if (!_isCurrentGeneration(generation)) return;
      } else {
        _setStepStatus('extract', ActivityStepStatus.completed);
      }

      await _sendAndAwait(
        activityId: 'fill',
        event: 'form.fill',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return;
    } catch (_) {
      // Recorded via _lastError and activity steps.
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Sends `intent.classify` to identify the requested government service.
  Future<void> classifyIntent(String transcript, {String? audioPath}) async {
    if (_disposed || _busy) return;
    final clean = transcript.trim();
    if (clean.isEmpty) return;
    if (SensitiveInput.containsSensitiveInput(clean)) {
      const safeNotice =
          'Sensitive information cannot be submitted through workflow text input.';
      _lastError = safeNotice;
      _messages.add(
        const WorkflowChatMessage(text: safeNotice, fromAssistant: true),
      );
      _notify();
      return;
    }

    if (!_sessionService.isSessionReady && _activeSessionId != null) {
      _resetForNewSession(null);
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _messages.add(
      WorkflowChatMessage(
        text: clean,
        fromAssistant: false,
        audioPath: audioPath,
      ),
    );
    if (_activities.isEmpty) {
      _initPipelineSteps();
    }
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return;
      await _sendAndAwait(
        activityId: 'connect',
        event: 'intent.classify',
        data: <String, dynamic>{'transcript': clean},
      );
      if (!_isCurrentGeneration(generation)) return;
      if (!_clarificationRequired && _authToken != null) {
        if (!_profilePreloaded) {
          await _sendAndAwait(
            activityId: 'connect',
            event: 'profile.preload',
            data: <String, dynamic>{
              'auth_token': _authToken,
              'scheme': _targetScheme ?? 'ssp',
            },
          );
          if (!_isCurrentGeneration(generation)) return;
        }
        if (!_navigated) {
          await _sendAndAwait(
            activityId: 'navigate',
            event: 'form.navigate',
            data: _navigatePayload(),
          );
          if (!_isCurrentGeneration(generation)) return;
          if (_stopAfterNavigate) return;
        }
        if (_extractedFields.isEmpty) {
          await _sendAndAwait(
            activityId: 'extract',
            event: 'form.extract',
            data: const <String, dynamic>{},
          );
          if (!_isCurrentGeneration(generation)) return;
        }
        await _sendAndAwait(
          activityId: 'fill',
          event: 'form.fill',
          data: const <String, dynamic>{},
        );
      }
    } catch (_) {
      // Recorded via _lastError.
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Downloads and verifies the local demonstration acknowledgement file.
  Future<File?> downloadReceipt(String submissionId) async {
    try {
      final file = await _receiptService.downloadAcknowledgement(
        submissionId,
        authToken: _authToken,
      );
      for (var i = 0; i < _receipts.length; i++) {
        if (_receipts[i].submissionId == submissionId) {
          _receipts[i] = _receipts[i].copyWith(localFilePath: file.path);
          break;
        }
      }
      _notify();
      return file;
    } catch (_) {
      return null;
    }
  }

  /// Runs the text-first workflow: connect -> `user.text.submit` ->
  /// `form.navigate` (if needed) -> `form.extract` -> `form.fill`.
  Future<void> submitTextRequest(
    Map<String, dynamic> patch, {
    String? userDisplayText,
    bool containsSensitiveInput = false,
    String? audioPath,
  }) async {
    if (_disposed || _busy) return;

    final sanitizedPatch = <String, dynamic>{};
    var sensitiveDetected =
        containsSensitiveInput ||
        (userDisplayText != null &&
            SensitiveInput.containsSensitiveInput(userDisplayText));
    patch.forEach((key, value) {
      final valueStr = value.toString();
      if (isSensitiveKey(key) ||
          SensitiveInput.containsSensitiveInput(valueStr)) {
        sensitiveDetected = true;
      } else if (valueStr.trim().isNotEmpty) {
        sanitizedPatch[SensitiveInput.normalizeIdentifier(key)] = value;
      }
    });

    if (sensitiveDetected) {
      const safeNotice =
          'Sensitive information (such as passwords, OTPs, tokens, Aadhaar/PAN, or bank details) cannot be submitted through workflow text input.';
      _messages.add(
        const WorkflowChatMessage(text: safeNotice, fromAssistant: true),
      );
      if (sanitizedPatch.isEmpty) {
        _lastError = safeNotice;
        _notify();
        return;
      }
    }

    if (sanitizedPatch.isEmpty) {
      _lastError = 'Please enter details in key: value format (e.g., name: Asha Rao, dob: 2002-04-23).';
      _messages.add(
        WorkflowChatMessage(text: _lastError!, fromAssistant: true),
      );
      _notify();
      return;
    }

    if (!_sessionService.isSessionReady && _activeSessionId != null) {
      _resetForNewSession(null);
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _submissionOutcome = null;
    if (!sensitiveDetected &&
        userDisplayText != null &&
        userDisplayText.trim().isNotEmpty) {
      _messages.add(
        WorkflowChatMessage(
          text: userDisplayText.trim(),
          fromAssistant: false,
          audioPath: audioPath,
        ),
      );
    }
    if (_activities.isEmpty) {
      _initPipelineSteps();
    }
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return;
      if (_authToken != null && !_profilePreloaded) {
        await _sendAndAwait(
          activityId: 'connect',
          event: 'profile.preload',
          data: <String, dynamic>{
            'auth_token': _authToken,
            'scheme': _targetScheme ?? 'ssp',
          },
        );
        if (!_isCurrentGeneration(generation)) return;
      }
      await _sendAndAwait(
        activityId: 'submit',
        event: 'user.text.submit',
        data: <String, dynamic>{
          'patch': sanitizedPatch,
          'revision': _sessionRevision,
        },
      );
      if (!_isCurrentGeneration(generation)) return;
      sanitizedPatch.forEach((k, v) {
        _draftFields[k] = v.toString();
      });

      if (!_navigated) {
        await _sendAndAwait(
          activityId: 'navigate',
          event: 'form.navigate',
          data: _navigatePayload(),
        );
        if (!_isCurrentGeneration(generation)) return;
        if (_stopAfterNavigate) return;
      } else {
        _setStepStatus('navigate', ActivityStepStatus.completed);
        if (_stopAfterNavigate) return;
      }

      await _sendAndAwait(
        activityId: 'extract',
        event: 'form.extract',
        data: const <String, dynamic>{},
      );
      if (!_isCurrentGeneration(generation)) return;

      await _sendAndAwait(
        activityId: 'fill',
        event: 'form.fill',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return;
    } catch (_) {
      // Errors are already recorded in _lastError and activity steps.
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Updates one field in the backend draft and re-runs `form.fill` so
  /// `confirmation_id` and `draft_revision` stay current.
  Future<void> submitFieldCorrection(String key, String value) async {
    if (_disposed || _busy) return;
    final cleanValue = value.trim();
    if (cleanValue.isEmpty) return;
    if (isSensitiveKey(key) ||
        SensitiveInput.containsSensitiveInput(cleanValue)) {
      _lastError = 'Sensitive information cannot be submitted through workflow corrections.';
      _messages.add(
        WorkflowChatMessage(text: _lastError!, fromAssistant: true),
      );
      _notify();
      return;
    }

    _busy = true;
    final generation = _workflowGeneration;
    // A prior confirmation must never be reused after a correction attempt.
    _readyForReview = false;
    _confirmationId = null;
    _lastError = null;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return;
      if (_authToken != null && !_profilePreloaded) {
        await _sendAndAwait(
          activityId: 'connect',
          event: 'profile.preload',
          data: <String, dynamic>{
            'auth_token': _authToken,
            'scheme': _targetScheme ?? 'ssp',
          },
        );
        if (!_isCurrentGeneration(generation)) return;
      }
      await _sendAndAwait(
        activityId: 'submit',
        event: 'user.text.submit',
        data: <String, dynamic>{
          'patch': <String, dynamic>{key: cleanValue},
          'revision': _sessionRevision,
        },
      );
      if (!_isCurrentGeneration(generation)) return;
      _draftFields[key] = cleanValue;

      if (!_navigated) {
        await _sendAndAwait(
          activityId: 'navigate',
          event: 'form.navigate',
          data: _navigatePayload(),
        );
        if (!_isCurrentGeneration(generation)) return;
        if (_stopAfterNavigate) return;
        await _sendAndAwait(
          activityId: 'extract',
          event: 'form.extract',
          data: const <String, dynamic>{},
        );
        if (!_isCurrentGeneration(generation)) return;
      }

      await _sendAndAwait(
        activityId: 'fill',
        event: 'form.fill',
        data: <String, dynamic>{
          if (_authToken != null) 'auth_token': _authToken,
        },
      );
      if (!_isCurrentGeneration(generation)) return;
    } catch (_) {
      // Handled via _lastError and activity steps.
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Records explicit user consent for manual consent controls via `user.consent`.
  Future<bool> submitConsent({required bool confirmed}) async {
    if (_disposed || _busy || !confirmed) return false;
    if (_missingFields.isNotEmpty) {
      _lastError = 'Complete all required fields before confirming consent.';
      _notify();
      return false;
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();

    try {
      await _ensureConnected();
      if (!_isCurrentGeneration(generation)) return false;
      await _sendAndAwait(
        activityId: 'confirm',
        event: 'user.consent',
        data: <String, dynamic>{
          'confirmed': true,
          'revision': _sessionRevision,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      return _consentConfirmed && _readyForReview && _confirmationId != null;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  /// Sends `user.confirm` only when `readyForReview` is true and a valid
  /// `confirmationId` is present, then calls `completeSession()` on success.
  Future<bool> confirmSubmission() async {
    if (_disposed || _busy) return false;
    final cid = _confirmationId;
    if (!_readyForReview || cid == null || cid.trim().isEmpty) {
      _lastError = 'Your application still needs review or manual fields before confirmation.';
      _setStepStatus(
        'confirm',
        ActivityStepStatus.failed,
        errorMessage: _lastError,
      );
      return false;
    }

    _busy = true;
    final generation = _workflowGeneration;
    _lastError = null;
    _notify();

    try {
      await _sendAndAwait(
        activityId: 'confirm',
        event: 'user.confirm',
        data: <String, dynamic>{
          'confirmation_id': cid,
          'expected_draft_revision': _draftRevision,
        },
      );
      if (!_isCurrentGeneration(generation)) return false;
      if (_submissionOutcome?.outcome == 'submitted') {
        await _sessionService.completeSession();
        return true;
      }
      return false;
    } catch (_) {
      return false;
    } finally {
      if (_isCurrentGeneration(generation)) {
        _busy = false;
        _notify();
      }
    }
  }

  Future<void> _ensureConnected() async {
    if (_sessionService.isSessionReady) {
      _setStepStatus('connect', ActivityStepStatus.completed);
      return;
    }
    _setStepStatus('connect', ActivityStepStatus.inProgress);
    try {
      await _sessionService.connect();
      _setStepStatus('connect', ActivityStepStatus.completed);
    } catch (_) {
      _lastError = 'Could not connect to the ActionVani backend.';
      _setStepStatus(
        'connect',
        ActivityStepStatus.failed,
        errorMessage: _lastError,
      );
      _messages.add(
        WorkflowChatMessage(text: _lastError!, fromAssistant: true),
      );
      rethrow;
    }
  }

  Future<void> _sendAndAwait({
    required String activityId,
    required String event,
    required Map<String, dynamic> data,
  }) async {
    _setStepStatus(activityId, ActivityStepStatus.inProgress);
    final completer = _pendingTurn = Completer<void>();
    _pendingActivityId = activityId;
    String? sentReqId;
    try {
      final payload = <String, dynamic>{...data, 'language': _languageCode};
      sentReqId = _sessionService.sendEvent(event, payload);
      _pendingRequestId = sentReqId;
      await completer.future.timeout(_requestTimeout);
    } catch (error) {
      if (sentReqId != null) {
        _timedOutRequestIds.add(sentReqId);
      }
      if (identical(_pendingTurn, completer)) {
        _pendingTurn = null;
        _pendingRequestId = null;
        _pendingActivityId = null;
      }
      if (!completer.isCompleted) {
        _lastError ??= 'The operation timed out or could not be completed.';
        _setStepStatus(
          activityId,
          ActivityStepStatus.failed,
          errorMessage: _lastError,
        );
      }
      rethrow;
    }
  }

  void _handleMessage(WebSocketMessage message) {
    if (_disposed) return;
    final data = message.data is Map<String, dynamic>
        ? message.data as Map<String, dynamic>
        : const <String, dynamic>{};

    switch (message.event) {
      case 'session.ready':
        final incomingSid = message.sessionId.trim();
        if (incomingSid.isNotEmpty) {
          if (_activeSessionId != null && _activeSessionId != incomingSid) {
            _resetForNewSession(incomingSid);
          } else if (_activeSessionId == null) {
            _activeSessionId = incomingSid;
          } else {
            // A duplicate ready for this session must not roll back revisions.
            return;
          }
        }
        _sessionRevision = (data['revision'] as int?) ?? 0;
        _draftRevision = (data['draft_revision'] as int?) ?? 0;
        _notify();
        if (_portalState == 'application_form' && _authToken != null) {
          Future<void>.microtask(reconcileWorkflowState);
        }
        return;

      case 'workflow.progress':
        if (!_isFromActiveSession(message)) return;
        final progSec = _safeBackendText(data['section_title'] as String?);
        if (progSec.isNotEmpty) {
          _currentSectionTitle = progSec;
        }
        _notify();
        return;

      case 'profile.preload_result':
        if (!_isCorrelatedResponse('connect', message)) return;
        _profilePreloaded = true;
        _sessionRevision = (data['revision'] as int?) ?? _sessionRevision;
        _draftRevision = (data['draft_revision'] as int?) ?? _draftRevision;
        final preloaded = data['preloaded_fields'];
        if (preloaded is List) {
          for (final key in preloaded.whereType<String>()) {
            _draftFields.putIfAbsent(key, () => 'Verified from document');
          }
        }
        _completeStep('connect', message.requestId);
        return;

      case 'intent.classify_result':
        if (!_isCorrelatedResponse('connect', message)) return;
        _detectedIntent = _safeBackendText(
          data['intent'] as String?,
          fallback: 'unknown',
        );
        _targetScheme = data['target_scheme'] is String
            ? _safeBackendText(data['target_scheme'] as String)
            : null;
        _intentIsMock = data['is_mock'] == true;
        _clarificationRequired = data['clarification_required'] == true;
        _workflowStage = _clarificationRequired ? 'idle' : 'collecting_details';
        if (!_clarificationRequired &&
            _authToken == null &&
            _pendingField == null &&
            !_draftFields.containsKey('name')) {
          _pendingField = 'name';
        }
        final isNssapDemo = data['target_portal'] == 'nssap';
        final schemeLabel = _targetScheme != null && _targetScheme!.isNotEmpty
            ? '${_targetScheme!.toUpperCase()} '
            : '';
        final reply = _clarificationRequired
            ? (_detectedIntent == 'scholarship_application'
                  ? 'Are you asking about a scholarship application?'
                  : 'Could you please clarify what you need help with (for example, applying for a scholarship)?')
            : (_authToken != null
                  ? (isNssapDemo
                        ? 'Sure! I will open the configured NSSAP demonstration scholarship portal and check your verified details.'
                        : 'Sure! I will help you apply for the ${schemeLabel}application. Checking your verified documents and preparing the form.')
                  : 'Understood ($schemeLabel${_detectedIntent!.replaceAll('_', ' ')}). What is your full name?');
        _messages.add(WorkflowChatMessage(text: reply, fromAssistant: true));
        _speakSafe(reply);
        _completeStep('connect', message.requestId);
        return;

      case 'application.status_result':
        if (!_isCorrelatedResponse('connect', message)) return;
        final statusMsg = _safeBackendText(
          data['message'] as String?,
          fallback: 'Application status retrieved.',
        );
        _messages.add(
          WorkflowChatMessage(text: statusMsg, fromAssistant: true),
        );
        _speakSafe(statusMsg);
        _completeStep('connect', message.requestId);
        return;

      case 'user.text.submit_result':
        if (!_isCorrelatedResponse('submit', message)) return;
        _sessionRevision = (data['revision'] as int?) ?? _sessionRevision;
        _draftRevision = (data['draft_revision'] as int?) ?? _draftRevision;
        final rawDraftFields = data['draft_fields'];
        if (rawDraftFields is Map<String, dynamic>) {
          rawDraftFields.forEach((k, v) {
            if (!isSensitiveKey(k) && v != null) {
              final safeVal = _safeBackendText(v.toString());
              if (safeVal.isNotEmpty) {
                _draftFields[k] = safeVal;
              }
            }
          });
        }
        _lastSubmitNeededClarification = data['clarification_required'] == true;
        if (_lastSubmitNeededClarification) {
          final clarify = _safeBackendText(
            data['clarification_message'] as String?,
            fallback:
                'I could not extract a field from that message. Please try again.',
          );
          _messages.add(WorkflowChatMessage(text: clarify, fromAssistant: true));
          _speakSafe(clarify);
        } else {
          _confirmationId = null;
          _readyForReview = false;
          _consentConfirmed = false;
        }
        _completeStep('submit', message.requestId);
        return;

      case 'form.navigate_result':
        if (!_isCorrelatedResponse('navigate', message)) return;
        if (data['success'] == true) {
          _navigated = true;
          final rawPortalState = data['portal_state'];
          _portalState = rawPortalState is String && rawPortalState.trim().isNotEmpty
              ? rawPortalState.trim()
              : null;
          _requiresPortalLogin = data['requires_login'] == true;
          _hasLinkedPortalAccount = data['has_linked_portal_account'] == true;
          final rawLinkedUser = data['linked_portal_username'];
          _linkedPortalUsername = rawLinkedUser is String && rawLinkedUser.trim().isNotEmpty
              ? rawLinkedUser.trim()
              : null;
          if (_requiresPortalLogin && !_hasLinkedPortalAccount) {
            _portalRegisterMode = true;
          } else {
            _portalRegisterMode = false;
          }
          final rawQuickReplies = data['quick_replies'];
          if (rawQuickReplies is List) {
            _pendingQuickReplies = rawQuickReplies
                .whereType<String>()
                .map((s) => s.trim())
                .where((s) => s.isNotEmpty)
                .toList(growable: false);
          }
          _stopAfterNavigate =
              data['stop_after_navigate'] == true || _requiresPortalLogin;
          final portalMsg = _safeBackendText(data['portal_message'] as String?);
          if (portalMsg.isNotEmpty) {
            _messages.add(
              WorkflowChatMessage(text: portalMsg, fromAssistant: true),
            );
            _speakSafe(portalMsg);
          }
          final rawPortalFields = data['fields'];
          if (rawPortalFields is List && rawPortalFields.isNotEmpty) {
            _extractedFields = rawPortalFields
                .whereType<Map<String, dynamic>>()
                .map(
                  (f) => ExtractedFormField(
                    label: _safeBackendText(
                      f['label'] as String?,
                      fallback: 'Field',
                    ),
                    type: _safeBackendText(
                      f['type'] as String?,
                      fallback: 'text',
                    ),
                    required: f['required'] == true,
                    tag: _safeBackendText(f['tag'] as String?),
                  ),
                )
                .toList(growable: false);
          }
          _completeStep('navigate', message.requestId);
        } else {
          _failStep(
            'navigate',
            message.requestId,
            'The application page could not be opened.',
          );
        }
        return;

      case 'portal.login_result':
      case 'portal.register_result':
        if (!_isCorrelatedResponse('extract', message)) return;
        final rawState = data['portal_state'];
        _portalState = rawState is String && rawState.trim().isNotEmpty
            ? rawState.trim()
            : _portalState;
        _requiresPortalLogin = data['requires_login'] == true;
        final rawPortalQr = data['quick_replies'];
        if (rawPortalQr is List) {
          _pendingQuickReplies = rawPortalQr
              .whereType<String>()
              .map((s) => s.trim())
              .where((s) => s.isNotEmpty)
              .toList(growable: false);
        } else if (!_requiresPortalLogin && _portalState == 'application_form') {
          _pendingQuickReplies = const <String>[];
        }
        final portalMsg = _safeBackendText(data['portal_message'] as String?);
        if (portalMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: portalMsg, fromAssistant: true),
          );
          _speakSafe(portalMsg);
        }
        final rawLoginFields = data['fields'];
        if (rawLoginFields is List) {
          _extractedFields = rawLoginFields
              .whereType<Map<String, dynamic>>()
              .map(
                (f) => ExtractedFormField(
                  label: _safeBackendText(
                    f['label'] as String?,
                    fallback: 'Field',
                  ),
                  type: _safeBackendText(
                    f['type'] as String?,
                    fallback: 'text',
                  ),
                  required: f['required'] == true,
                  tag: _safeBackendText(f['tag'] as String?),
                ),
              )
              .toList(growable: false);
        }
        final rawLoginProgress = data['progress'];
        if (rawLoginProgress is Map<String, dynamic>) {
          _automationProgress = AutomationProgress.fromJson(rawLoginProgress);
        }
        if (data['success'] == true) {
          _completeStep('extract', message.requestId);
        } else {
          _failStep(
            'extract',
            message.requestId,
            portalMsg.isNotEmpty
                ? portalMsg
                : 'Portal sign-in failed. Please try again.',
          );
        }
        return;

      case 'workflow.control_result':
        final matchedCtrl = _isCorrelatedResponse('control', message);
        final matchedFillCtrl = !matchedCtrl && _isCorrelatedResponse('fill', message);
        if (!matchedCtrl && !matchedFillCtrl) return;
        final ctrlAction = data['action'] as String?;
        final ctrlMsg = _safeBackendText(data['portal_message'] as String?);
        final ctrlPending = data['pending_question'];
        if (ctrlPending is Map<String, dynamic>) {
          final pqId = ctrlPending['question_id'] as String?;
          final pqLabel = _safeBackendText(ctrlPending['label'] as String?);
          if (pqId != null && pqId.isNotEmpty) {
            _pendingQuestionId = pqId;
            _pendingQuestionLabel = pqLabel.isNotEmpty ? pqLabel : pqId;
            _workflowStage = 'collecting_details';
          }
        }
        if (ctrlMsg.isNotEmpty &&
            (ctrlAction == 'refresh_status' ||
                ctrlAction == 'summarize_missing' ||
                ctrlAction == 'use_uploaded_docs' ||
                ctrlAction == 'resume_workflow' ||
                ctrlAction == 'check_manual_banking')) {
          _messages.add(
            WorkflowChatMessage(text: ctrlMsg, fromAssistant: true),
          );
        }
        _completeStep(matchedCtrl ? 'control' : 'fill', message.requestId);
        return;

      case 'section.execute_result':
      case 'workflow.state_result':
        final isStateSync = message.event == 'workflow.state_result';
        final incomingSeq = (data['workflow_seq'] as int?) ?? 0;
        if (incomingSeq > 0 && incomingSeq < _lastWorkflowSeq) {
          return;
        }
        final matchedFill = _isCorrelatedResponse('fill', message);
        final matchedControl = !matchedFill && _isCorrelatedResponse('control', message);
        final matchedLateOrAuthoritative = !matchedFill &&
            !matchedControl &&
            _isFromActiveSession(message) &&
            (_timedOutRequestIds.remove(message.requestId) ||
                isStateSync ||
                (incomingSeq > _lastWorkflowSeq && incomingSeq > 0));
        if (!matchedFill && !matchedControl && !matchedLateOrAuthoritative) return;
        if (incomingSeq > _lastWorkflowSeq) {
          _lastWorkflowSeq = incomingSeq;
        }
        if (matchedLateOrAuthoritative) {
          _busy = false;
          _lastError = null;
        }
        if (matchedControl) {
          _completeStep('control', message.requestId);
        }
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        final rawNotice = _safeBackendText(
          data['portal_account_notice'] as String?,
        );
        if (rawNotice.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: rawNotice, fromAssistant: true),
          );
        }
        final rawSecTitle = _safeBackendText(data['section_title'] as String?);
        if (rawSecTitle.isNotEmpty) {
          _currentSectionTitle = rawSecTitle;
        }
        final rawBankPrefill = data['bank_prefill'];
        if (rawBankPrefill is Map<String, dynamic>) {
          _bankPrefill = Map<String, dynamic>.from(rawBankPrefill);
        } else if (_sectionWorkflowState != 'WAIT_FOR_BANK_DETAILS') {
          _bankPrefill = const {};
        }
        _demoPortalBankingAllowed = data['demo_portal_banking_allowed'] == true;
        final rawCompleted = data['completed_sections'];
        if (rawCompleted is List) {
          _completedSections = rawCompleted
              .whereType<String>()
              .map((s) => _safeBackendText(s))
              .where((s) => s.isNotEmpty)
              .toList(growable: false);
        }
        final rawPending = data['pending_question'];
        if (rawPending is Map<String, dynamic>) {
          _pendingQuestionId = rawPending['question_id'] as String?;
          _pendingQuestionFieldKey = rawPending['field_key'] as String?;
          _pendingQuestionLabel = _safeBackendText(
            rawPending['label'] as String?,
          );
          final rawQuick = rawPending['quick_replies'];
          if (rawQuick is List) {
            _pendingQuickReplies = rawQuick
                .whereType<String>()
                .map((s) => _safeBackendText(s))
                .where((s) => s.isNotEmpty)
                .toList(growable: false);
          } else {
            _pendingQuickReplies = const <String>[];
          }
        } else if (_sectionWorkflowState != 'VALIDATION_ERROR' &&
            _sectionWorkflowState != 'CLARIFICATION_REQUIRED') {
          _pendingQuestionId = null;
          _pendingQuestionFieldKey = null;
          _pendingQuestionLabel = null;
          _pendingQuickReplies = const <String>[];
        }
        final rawSecFields = data['fields'];
        if (rawSecFields is List) {
          _extractedFields = rawSecFields
              .whereType<Map<String, dynamic>>()
              .map(
                (f) => ExtractedFormField(
                  label: _safeBackendText(
                    f['label'] as String?,
                    fallback: 'Field',
                  ),
                  type: _safeBackendText(
                    f['type'] as String?,
                    fallback: 'text',
                  ),
                  required: f['required'] == true,
                  tag: _safeBackendText(f['tag'] as String?),
                ),
              )
              .toList(growable: false);
        }
        final rawSecProgress = data['progress'];
        if (rawSecProgress is Map<String, dynamic>) {
          _automationProgress = AutomationProgress.fromJson(rawSecProgress);
        }
        final rawValErrors = data['validation_errors'];
        if (rawValErrors is List && rawValErrors.isNotEmpty) {
          _aiIssues = rawValErrors
              .whereType<Map<String, dynamic>>()
              .map((e) => _safeBackendText(e['message'] as String?))
              .where((s) => s.isNotEmpty)
              .toList(growable: false);
        }
        final secMsg = _safeBackendText(data['portal_message'] as String?);
        if (secMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: secMsg, fromAssistant: true),
          );
          _speakSafe(secMsg);
        }
        if (_sectionWorkflowState == 'VALIDATION_ERROR') {
          _failStep(
            'fill',
            message.requestId,
            secMsg.isNotEmpty ? secMsg : 'Validation failed for current section.',
          );
        } else {
          if (matchedFill) {
            _completeStep('fill', message.requestId);
          } else {
            _setStepStatus('fill', ActivityStepStatus.completed);
            _notify();
          }
          if (_sectionWorkflowState == 'SECTION_ADVANCED' &&
              _pendingQuestionId == null &&
              !isStateSync &&
              !_disposed) {
            Future<void>.microtask(reconcileWorkflowState);
          }
        }
        return;

      case 'bank.submit_result':
        final matchedBankFill = _isCorrelatedResponse('fill', message);
        final matchedBankCtrl = !matchedBankFill && _isCorrelatedResponse('control', message);
        if (!matchedBankFill && !matchedBankCtrl) return;
        if (matchedBankCtrl) {
          _completeStep('control', message.requestId);
        }
        final incomingBankSeq = (data['workflow_seq'] as int?) ?? 0;
        if (incomingBankSeq > _lastWorkflowSeq) {
          _lastWorkflowSeq = incomingBankSeq;
        }
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        _requiresManualBrowserBank = data['requires_manual_browser'] == true;
        final rawRetryPrefill = data['bank_prefill'];
        if (rawRetryPrefill is Map<String, dynamic>) {
          _bankPrefill = Map<String, dynamic>.from(rawRetryPrefill);
        } else if (data['success'] == true) {
          _bankPrefill = const {};
          _requiresManualBrowserBank = false;
        }
        final rawSec = _safeBackendText(data['section_title'] as String?);
        if (rawSec.isNotEmpty) {
          _currentSectionTitle = rawSec;
        }
        final rawChecklistBank = data['document_checklist'];
        if (rawChecklistBank is List) {
          _documentChecklist = rawChecklistBank
              .whereType<Map<String, dynamic>>()
              .toList(growable: false);
        }
        final rawPendingBankDoc = data['pending_document'];
        if (rawPendingBankDoc is Map<String, dynamic>) {
          _pendingDocumentSlot = rawPendingBankDoc['slot_key'] as String?;
          _pendingDocumentLabel = _safeBackendText(
            rawPendingBankDoc['label'] as String?,
          );
        } else {
          _pendingDocumentSlot = null;
          _pendingDocumentLabel = null;
        }
        final bankMsg = _safeBackendText(data['portal_message'] as String?);
        if (bankMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: bankMsg, fromAssistant: true),
          );
          _speakSafe(bankMsg);
        }
        _completeStep('fill', message.requestId);
        return;

      case 'preview.result':
        if (!_isCorrelatedResponse('validate', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        final prevRev = data['draft_revision'];
        if (prevRev is int) {
          _draftRevision = prevRev;
        }
        final rawBlocks = data['preview_blocks'];
        if (rawBlocks is List) {
          _previewBlocks = rawBlocks
              .whereType<Map<String, dynamic>>()
              .toList(growable: false);
        }
        final rawWarnings = data['missing_warnings'];
        if (rawWarnings is List) {
          _previewMissingWarnings = rawWarnings
              .map((w) => _safeBackendText(w?.toString()))
              .where((s) => s.isNotEmpty)
              .toList(growable: false);
        } else {
          _previewMissingWarnings = const [];
        }
        final prevMsg = _safeBackendText(data['portal_message'] as String?);
        if (prevMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: prevMsg, fromAssistant: true),
          );
          _speakSafe(prevMsg);
        }
        _completeStep('validate', message.requestId);
        return;

      case 'preview.confirm_result':
        if (!_isCorrelatedResponse('validate', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        final capId = data['captcha_challenge_id'] as String?;
        final capImg = data['captcha_image_base64'] as String?;
        if (capId != null && capId.isNotEmpty) {
          _captchaChallengeId = capId;
        }
        if (capImg != null && capImg.isNotEmpty) {
          _captchaImageBase64 = capImg;
        }
        _captchaError = null;
        final confMsg = _safeBackendText(data['portal_message'] as String?);
        if (confMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: confMsg, fromAssistant: true),
          );
          _speakSafe(confMsg);
        }
        _completeStep('validate', message.requestId);
        return;

      case 'captcha.refresh_result':
        if (!_isCorrelatedResponse('validate', message)) return;
        final refCapId = data['captcha_challenge_id'] as String?;
        final refCapImg = data['captcha_image_base64'] as String?;
        if (refCapId != null && refCapId.isNotEmpty) {
          _captchaChallengeId = refCapId;
        }
        if (refCapImg != null && refCapImg.isNotEmpty) {
          _captchaImageBase64 = refCapImg;
        }
        _captchaError = null;
        _completeStep('validate', message.requestId);
        return;

      case 'captcha.verify_result':
        if (!_isCorrelatedResponse('validate', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        _captchaVerified = data['captcha_verified'] == true;
        final verCapId = data['captcha_challenge_id'] as String?;
        final verCapImg = data['captcha_image_base64'] as String?;
        if (verCapId != null && verCapId.isNotEmpty) {
          _captchaChallengeId = verCapId;
        }
        if (verCapImg != null && verCapImg.isNotEmpty) {
          _captchaImageBase64 = verCapImg;
        }
        final capMsg = _safeBackendText(data['portal_message'] as String?);
        if (!_captchaVerified && capMsg.isNotEmpty) {
          _captchaError = capMsg;
        } else {
          _captchaError = null;
        }
        final rawDecl = _safeBackendText(data['declaration_text'] as String?);
        if (rawDecl.isNotEmpty) {
          _declarationText = rawDecl;
        }
        _readyForFinalSubmission =
            (_sectionWorkflowState == 'READY_FOR_FINAL_SUBMISSION' ||
                _sectionWorkflowState == 'READY_FOR_FINAL_DECLARATION') &&
            _captchaVerified;
        if (capMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: capMsg, fromAssistant: true),
          );
          _speakSafe(capMsg);
        }
        _completeStep('validate', message.requestId);
        return;

      case 'declaration.result':
        if (!_isCorrelatedResponse('validate', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        final dText = _safeBackendText(data['declaration_text'] as String?);
        if (dText.isNotEmpty) {
          _declarationText = dText;
        }
        final dMsg = _safeBackendText(data['portal_message'] as String?);
        if (dMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: dMsg, fromAssistant: true),
          );
          _speakSafe(dMsg);
        }
        _completeStep('validate', message.requestId);
        return;

      case 'declaration.accept_result':
        if (!_isCorrelatedResponse('confirm', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        _declarationAccepted = data['declaration_accepted'] == true;
        _submissionConfirmationId = data['confirmation_id'] as String?;
        final accDraftRev = data['draft_revision'];
        if (accDraftRev is int) {
          _draftRevision = accDraftRev;
        }
        final accMsg = _safeBackendText(data['portal_message'] as String?);
        if (accMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: accMsg, fromAssistant: true),
          );
          _speakSafe(accMsg);
        }
        _completeStep('confirm', message.requestId);
        return;

      case 'submission.result':
        if (!_isCorrelatedResponse('confirm', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        _submissionConfirmationId = null;
        final refNo = _safeBackendText(data['reference_number'] as String?);
        if (refNo.isNotEmpty) {
          _submittedReferenceNumber = refNo;
        }
        final schName = _safeBackendText(data['scholarship_name'] as String?);
        if (schName.isNotEmpty) {
          _submittedScholarshipName = schName;
        }
        final subAt = _safeBackendText(data['submitted_at'] as String?);
        if (subAt.isNotEmpty) {
          _submittedAt = subAt;
        }
        _submittedPortalStatus = _safeBackendText(
          data['portal_status'] as String?,
          fallback: 'Submitted',
        );
        _submittedReceiptId = data['receipt_id'] as String?;
        _acknowledgementAvailable = data['acknowledgement_available'] == true;
        if (_sectionWorkflowState == 'SUBMISSION_SUCCESS' &&
            _submittedReferenceNumber != null) {
          final recId = _submittedReceiptId ?? _submittedReferenceNumber!;
          final portalMsg =
              'NSSAP Reference: $_submittedReferenceNumber (${_safeBackendText(data['portal_status'] as String?, fallback: 'Submitted')})';
          final noteMsg = _acknowledgementAvailable
              ? 'Genuine NSSAP acknowledgement PDF saved.'
              : 'Submitted; acknowledgement PDF pending retry.';
          final receiptPath =
              _acknowledgementAvailable && _submittedReceiptId != null
                  ? '/api/portal-receipts/${_submittedReceiptId!}/download'
                  : null;
          _submissionOutcome = SubmissionOutcome(
            outcome: 'submitted',
            portalMessage: portalMsg,
            note: noteMsg,
            reference: _submittedReferenceNumber,
            submissionId: recId,
            receiptAvailable: _acknowledgementAvailable,
            receiptUrl: receiptPath,
          );
          _receipts.removeWhere((r) => r.submissionId == recId);
          _receipts.insert(
            0,
            ReceiptRecord(
              submissionId: recId,
              portalMessage: portalMsg,
              note: noteMsg,
              createdAt: DateTime.now(),
              receiptUrl: receiptPath,
            ),
          );
          _completeStep('confirm', message.requestId);
          _completeStep('receipt', message.requestId);
        }
        final subMsg = _safeBackendText(data['portal_message'] as String?);
        if (subMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: subMsg, fromAssistant: true),
          );
          _speakSafe(subMsg);
        }
        return;

      case 'receipt.download_result':
        if (!_isCorrelatedResponse('receipt', message)) return;
        _acknowledgementAvailable = data['acknowledgement_available'] == true;
        _submittedReceiptId = data['receipt_id'] as String? ?? _submittedReceiptId;
        final dlMsg = _safeBackendText(data['portal_message'] as String?);
        if (dlMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: dlMsg, fromAssistant: true),
          );
          _speakSafe(dlMsg);
        }
        _completeStep('receipt', message.requestId);
        return;

      case 'documents.execute_result':
        if (!_isCorrelatedResponse('fill', message)) return;
        _sectionWorkflowState = _safeBackendText(
          data['workflow_state'] as String?,
        );
        final rawChecklist = data['document_checklist'];
        if (rawChecklist is List) {
          _documentChecklist = rawChecklist
              .whereType<Map<String, dynamic>>()
              .toList(growable: false);
        }
        final rawPendingDoc = data['pending_document'];
        if (rawPendingDoc is Map<String, dynamic>) {
          _pendingDocumentSlot = rawPendingDoc['slot_key'] as String?;
          _pendingDocumentLabel = _safeBackendText(
            rawPendingDoc['label'] as String?,
          );
        } else {
          _pendingDocumentSlot = null;
          _pendingDocumentLabel = null;
        }
        final docsUploaded = data['documents_uploaded'] as int?;
        if (docsUploaded != null && _automationProgress != null) {
          _automationProgress = AutomationProgress(
            fieldsDiscovered: _automationProgress!.fieldsDiscovered,
            mappingsAccepted: _automationProgress!.mappingsAccepted,
            fieldsFilled: _automationProgress!.fieldsFilled,
            documentsUploaded: docsUploaded,
            missingFields: _automationProgress!.missingFields,
          );
        }
        final docMsg = _safeBackendText(data['portal_message'] as String?);
        if (docMsg.isNotEmpty) {
          _messages.add(
            WorkflowChatMessage(text: docMsg, fromAssistant: true),
          );
          _speakSafe(docMsg);
        }
        _completeStep('fill', message.requestId);
        return;

      case 'form.extract_result':
        if (!_isCorrelatedResponse('extract', message)) return;
        final rawFields = data['fields'];
        if (rawFields is List) {
          _extractedFields = rawFields
              .whereType<Map<String, dynamic>>()
              .map(
                (f) => ExtractedFormField(
                  label: _safeBackendText(
                    f['label'] as String?,
                    fallback: 'Field',
                  ),
                  type: _safeBackendText(
                    f['type'] as String?,
                    fallback: 'text',
                  ),
                  required: f['required'] == true,
                  tag: _safeBackendText(f['tag'] as String?),
                ),
              )
              .toList(growable: false);
        }
        final rawExtractProgress = data['progress'];
        if (rawExtractProgress is Map<String, dynamic>) {
          _automationProgress = AutomationProgress.fromJson(rawExtractProgress);
        }
        _completeStep('extract', message.requestId);
        return;

      case 'form.fill_result':
        if (!_isCorrelatedResponse('fill', message)) return;
        _aiStatus = _safeBackendText(data['ai_status'] as String?);
        final rawIssues = data['ai_issues'];
        _aiIssues = rawIssues is List
            ? rawIssues
                  .whereType<Map<String, dynamic>>()
                  .map((i) => _safeBackendText(i['message'] as String?))
                  .where((m) => m.isNotEmpty)
                  .toList(growable: false)
            : const <String>[];

        final rawFill = data['fill_results'];
        _fillResults = rawFill is List
            ? rawFill
                  .whereType<Map<String, dynamic>>()
                  .map(
                    (r) => FillResultItem(
                      field: _safeBackendText(
                        r['field'] as String?,
                        fallback: 'Field',
                      ),
                      status: _safeBackendText(
                        r['status'] as String?,
                        fallback: 'unknown',
                      ),
                      verified: r['verified'] == true,
                      message: _safeBackendText(r['message'] as String?),
                    ),
                  )
                  .toList(growable: false)
            : const <FillResultItem>[];

        final rawValidation = data['validation_summary'];
        if (rawValidation is Map<String, dynamic>) {
          _validationSummary = ValidationSummary(
            nativeValid: rawValidation['native_valid'] == true,
            requiredValid: rawValidation['required_valid'] == true,
          );
        }
        final rawFillProgress = data['progress'];
        if (rawFillProgress is Map<String, dynamic>) {
          _automationProgress = AutomationProgress.fromJson(rawFillProgress);
        }

        final rawMissing = data['missing_fields'];
        _missingFields = rawMissing is List
            ? rawMissing
                  .whereType<String>()
                  .map((s) => _safeBackendText(s))
                  .where((s) => s.isNotEmpty)
                  .toList(growable: false)
            : const <String>[];
        final rawManual = data['manual_review_fields'];
        _manualReviewFields = rawManual is List
            ? rawManual
                  .whereType<String>()
                  .map((s) => _safeBackendText(s))
                  .where((s) => s.isNotEmpty)
                  .toList(growable: false)
            : const <String>[];
        _pendingField = data['pending_field'] is String
            ? _safeBackendText(data['pending_field'] as String)
            : null;
        final nextQuestion = data['next_question'] is String
            ? _safeBackendText(data['next_question'] as String)
            : '';

        _readyForReview = data['ready_for_review'] == true;
        _confirmationId = data['confirmation_id'] as String?;
        if (data['revision'] is int) {
          _sessionRevision = data['revision'] as int;
        }
        if (data['draft_revision'] is int) {
          _draftRevision = data['draft_revision'] as int;
        }

        final fillOk = data['fill_success'] == true;
        final anyFilled =
            _fillResults.any((r) => r.status == 'filled') ||
            (_automationProgress?.fieldsFilled ?? 0) > 0 ||
            (_fillResults.isEmpty && _readyForReview);
        if (fillOk && anyFilled) {
          _completeStep('fill', message.requestId);
          _workflowStage =
              _readyForReview ? 'ready_for_review' : 'collecting_details';
          if (_readyForReview && _confirmationId != null) {
            _setStepStatus('confirm', ActivityStepStatus.inProgress);
            const promptText =
                'Your application details are filled and validated. Open Review to confirm submission.';
            _appendAssistantMessage(promptText);
            _speakSafe(promptText);
          } else {
            final issueSummary = nextQuestion.isNotEmpty
                ? nextQuestion
                : (_aiIssues.isNotEmpty
                    ? 'Please review: ${_aiIssues.join(' ')}'
                    : 'Supported fields were filled, but manual review or missing details are still required before confirmation.');
            _appendAssistantMessage(issueSummary);
            _speakSafe(issueSummary);
          }
        } else {
          final failReason = nextQuestion.isNotEmpty
              ? nextQuestion
              : 'Some form details could not be filled automatically.';
          _failStep('fill', message.requestId, failReason);
          _appendAssistantMessage(failReason);
          _speakSafe(failReason);
        }
        return;

      case 'user.consent_result':
        if (!_isCorrelatedResponse('confirm', message)) return;
        _consentConfirmed = data['consent_confirmed'] == true;
        _readyForReview = data['ready_for_review'] == true;
        _confirmationId = data['confirmation_id'] as String?;
        if (data['revision'] is int) {
          _sessionRevision = data['revision'] as int;
        }
        if (data['draft_revision'] is int) {
          _draftRevision = data['draft_revision'] as int;
        }
        if (_consentConfirmed && _readyForReview && _confirmationId != null) {
          _workflowStage = 'ready_for_review';
          _manualReviewFields = const <String>[];
          const readyMsg =
              'Consent recorded. Your application is ready for final review and confirmation.';
          _messages.add(
            const WorkflowChatMessage(text: readyMsg, fromAssistant: true),
          );
          _speakSafe(readyMsg);
          _setStepStatus('confirm', ActivityStepStatus.inProgress);
          final pending = _pendingTurn;
          if (pending != null &&
              message.requestId == _pendingRequestId &&
              !pending.isCompleted) {
            _pendingTurn = null;
            _pendingRequestId = null;
            _pendingActivityId = null;
            pending.complete();
          }
          _notify();
        } else {
          _failStep(
            'confirm',
            message.requestId,
            'Consent could not be verified for submission.',
          );
        }
        return;

      case 'form.confirm_result':
        if (!_isCorrelatedResponse('confirm', message)) return;
        _submissionOutcome = SubmissionOutcome(
          outcome: _safeBackendText(
            data['outcome'] as String?,
            fallback: 'unknown',
          ),
          portalMessage: _safeBackendText(data['portal_message'] as String?),
          note: _safeBackendText(data['note'] as String?),
          reference: data['reference'] is String
              ? _safeBackendText(data['reference'] as String)
              : null,
          submissionId: data['submission_id'] is String
              ? _safeBackendText(data['submission_id'] as String)
              : null,
          receiptAvailable: data['receipt_available'] == true,
          receiptUrl: data['receipt_url'] is String
              ? _safeBackendText(data['receipt_url'] as String)
              : null,
        );
        if (_submissionOutcome!.outcome == 'submitted' &&
            _submissionOutcome!.submissionId != null) {
          _receipts.insert(
            0,
            ReceiptRecord(
              submissionId: _submissionOutcome!.submissionId!,
              portalMessage: _submissionOutcome!.portalMessage,
              note: _submissionOutcome!.note,
              createdAt: DateTime.now(),
              receiptUrl: _submissionOutcome!.receiptUrl,
            ),
          );
        }
        _confirmationId = null;
        _readyForReview = false;
        if (_submissionOutcome!.outcome == 'submitted') {
          _workflowStage = 'submitted';
        }
        _completeStep('confirm', message.requestId);
        final finalMsg = _submissionOutcome!.portalMessage.isNotEmpty
            ? _submissionOutcome!.portalMessage
            : 'Application submitted.';
        _messages.add(WorkflowChatMessage(text: finalMsg, fromAssistant: true));
        _speakSafe(finalMsg);
        return;

      case 'error':
        final activityId = _pendingActivityId;
        if (activityId == null || !_isCorrelatedResponse(activityId, message)) {
          return;
        }
        final msg = _safeWorkflowError(data['message'] as String?);
        _failStep(activityId, message.requestId, msg);
        return;
    }
  }

  bool _isFromActiveSession(WebSocketMessage message) {
    final expectedSid = _activeSessionId ?? _sessionService.sessionId;
    if (expectedSid == null || expectedSid.isEmpty) {
      return false;
    }
    return message.sessionId == expectedSid;
  }

  bool _isCorrelatedResponse(String activityId, WebSocketMessage message) {
    final pending = _pendingTurn;
    return _isFromActiveSession(message) &&
        pending != null &&
        !pending.isCompleted &&
        _pendingActivityId == activityId &&
        _pendingRequestId == message.requestId;
  }

  bool _isCurrentGeneration(int generation) =>
      !_disposed && generation == _workflowGeneration;

  void _resetForNewSession(String? newSessionId) {
    _workflowGeneration++;
    _busy = false;
    _lastWorkflowSeq = 0;
    _timedOutRequestIds.clear();
    _reconciling = false;
    _activeSessionId = newSessionId;
    _sessionRevision = 0;
    _draftRevision = 0;
    _profilePreloaded = false;
    _automationProgress = null;
    _navigated = false;
    _lastError = null;
    _detectedIntent = null;
    _targetScheme = null;
    _intentIsMock = false;
    _clarificationRequired = false;
    _workflowStage = 'idle';
    _pendingField = null;
    _missingFields = const <String>[];
    _manualReviewFields = const <String>[];
    _consentConfirmed = false;
    _lastSubmitNeededClarification = false;
    _portalState = null;
    _requiresPortalLogin = false;
    _stopAfterNavigate = false;
    _currentSectionTitle = null;
    _sectionWorkflowState = null;
    _completedSections = const <String>[];
    _pendingQuestionId = null;
    _pendingQuestionFieldKey = null;
    _pendingQuestionLabel = null;
    _pendingQuickReplies = const <String>[];
    _pendingDocumentSlot = null;
    _pendingDocumentLabel = null;
    _requiresManualBrowserBank = false;
    _previewBlocks = const <Map<String, dynamic>>[];
    _captchaVerified = false;
    _readyForFinalSubmission = false;
    _declarationText = null;
    _declarationAccepted = false;
    _submissionConfirmationId = null;
    _submittedReferenceNumber = null;
    _submittedReceiptId = null;
    _acknowledgementAvailable = false;
    _pendingControlConfirmationAction = null;
    _pausedWorkflowStage = null;
    _draftFields.clear();
    _extractedFields = const <ExtractedFormField>[];
    _fillResults = const <FillResultItem>[];
    _validationSummary = null;
    _aiIssues = const <String>[];
    _aiStatus = null;
    _readyForReview = false;
    _confirmationId = null;
    _submissionOutcome = null;
    _activities = const <ActivityStep>[];
    _messages
      ..clear()
      ..add(
        const WorkflowChatMessage(text: _initialGreeting, fromAssistant: true),
      );

    final pending = _pendingTurn;
    _pendingTurn = null;
    _pendingRequestId = null;
    _pendingActivityId = null;
    if (pending != null && !pending.isCompleted) {
      pending.completeError(StateError('Session changed.'));
    }
  }

  void _handleSessionServiceChanged() {
    if (_disposed) return;
    final state = _sessionService.state;
    if (state != SessionConnectionState.disconnected &&
        state != SessionConnectionState.error) {
      return;
    }
    final pending = _pendingTurn;
    if (pending == null || pending.isCompleted) {
      return;
    }
    final errorMsg =
        _sessionService.error ?? 'Lost connection to the ActionVani backend.';
    _lastError = errorMsg;
    final activityId = _pendingActivityId;
    _pendingTurn = null;
    _pendingRequestId = null;
    _pendingActivityId = null;
    if (activityId != null) {
      _setStepStatus(
        activityId,
        ActivityStepStatus.failed,
        errorMessage: errorMsg,
      );
    }
    _messages.add(WorkflowChatMessage(text: errorMsg, fromAssistant: true));
    pending.completeError(StateError(errorMsg));
    _notify();
  }

  void _completeStep(String activityId, String requestId) {
    _setStepStatus(activityId, ActivityStepStatus.completed);
    final pending = _pendingTurn;
    if (pending != null &&
        requestId == _pendingRequestId &&
        !pending.isCompleted) {
      _pendingTurn = null;
      _pendingRequestId = null;
      _pendingActivityId = null;
      pending.complete();
    }
    _notify();
  }

  void _failStep(String activityId, String requestId, String userMessage) {
    final safeMessage = _safeWorkflowError(userMessage);
    _lastError = safeMessage;
    _setStepStatus(
      activityId,
      ActivityStepStatus.failed,
      errorMessage: safeMessage,
    );
    _messages.add(WorkflowChatMessage(text: safeMessage, fromAssistant: true));
    final pending = _pendingTurn;
    if (pending != null &&
        requestId == _pendingRequestId &&
        !pending.isCompleted) {
      _pendingTurn = null;
      _pendingRequestId = null;
      _pendingActivityId = null;
      pending.completeError(StateError(safeMessage));
    }
    _notify();
  }

  void _recordStreamError() {
    _lastError = 'Lost connection to the ActionVani backend.';
    if (_pendingActivityId != null) {
      _setStepStatus(
        _pendingActivityId!,
        ActivityStepStatus.failed,
        errorMessage: _lastError,
      );
    }
    final pending = _pendingTurn;
    if (pending != null && !pending.isCompleted) {
      _pendingTurn = null;
      _pendingRequestId = null;
      _pendingActivityId = null;
      pending.completeError(StateError(_lastError!));
    }
    _notify();
  }

  @override
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    _sessionService.removeListener(_handleSessionServiceChanged);
    unawaited(_subscription?.cancel());
    final pending = _pendingTurn;
    if (pending != null && !pending.isCompleted) {
      pending.completeError(StateError('WorkflowController disposed.'));
    }
    super.dispose();
  }
}

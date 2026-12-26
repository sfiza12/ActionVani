import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';

import '../widgets/summary_card.dart';
import '../widgets/microphone_button.dart';
import '../widgets/recording_indicator.dart';
import '../widgets/backend_test_panel.dart';
import '../widgets/activity_feed.dart';
import '../../l10n/app_strings.dart';
import '../../main.dart';
import '../../services/backend_config.dart';
import '../../services/language_service.dart';
import '../../services/media_services.dart';
import '../../services/session_service.dart';
import '../../services/workflow_controller.dart';
import '../overlays/bank_details_dialog.dart';
import '../overlays/captcha_dialog.dart';
import '../overlays/password_dialog.dart';

/// ActionVani home screen.
/// All sample conversations are DEMO DATA.
///
/// Replace demoMode with false and provide callbacks/state
/// from Member 2 when the service interfaces are ready.

enum VoiceUiState { idle, listening, processing, responseReceived, error }

class VoiceMessage {
  const VoiceMessage({
    required this.text,
    required this.fromAssistant,
    this.audioPath,
  });

  final String text;
  final bool fromAssistant;
  final String? audioPath;
}

class CapturedField {
  const CapturedField({required this.label, required this.value});

  final String label;
  final String value;
}

class ActionVaniHomeScreen extends StatefulWidget {
  const ActionVaniHomeScreen({
    super.key,
    this.demoMode = true,
    this.voiceState = VoiceUiState.idle,
    this.messages = const [],
    this.capturedFields = const [],
    this.onStartRecording,
    this.onStopRecording,
    this.onNewApplication,
    this.onReceipts,
    this.onHelp,
    this.onLanguageChanged,
    this.onApplicationJourney,
    this.backendSessionService,
    this.workflowController,
    this.ttsService,
    this.voiceInputService,
    this.documentOcrService,
  });

  /// Set to false when connecting Member 2's service interfaces.
  final bool demoMode;

  final VoiceUiState voiceState;
  final List<VoiceMessage> messages;
  final List<CapturedField> capturedFields;

  final VoidCallback? onStartRecording;
  final VoidCallback? onStopRecording;
  final VoidCallback? onNewApplication;
  final VoidCallback? onReceipts;
  final VoidCallback? onHelp;
  final VoidCallback? onApplicationJourney;

  final ValueChanged<String>? onLanguageChanged;
  final SessionService? backendSessionService;
  final WorkflowController? workflowController;
  final TtsService? ttsService;
  final VoiceInputService? voiceInputService;
  final DocumentOcrService? documentOcrService;

  @override
  State<ActionVaniHomeScreen> createState() => _ActionVaniHomeScreenState();
}

class _ActionVaniHomeScreenState extends State<ActionVaniHomeScreen> {
  static const _navy = Color(0xFF34495E);
  static const _dustyBlue = Color(0xFF66869A);
  static const _canvas = Color(0xFFEFF2F2);
  static const _ink = Color(0xFF1F2A37);
  static const _muted = Color(0xFF5F6B7A);
  static const _border = Color(0xFFD8DEE3);

  late VoiceUiState _demoState;

  String _language = 'English';
  LanguagePreferencesService? _languageService;

  static String _labelForAppLanguage(AppLanguage lang) {
    switch (lang) {
      case AppLanguage.hindi:
        return 'हिन्दी';
      case AppLanguage.kannada:
        return 'ಕನ್ನಡ';
      case AppLanguage.english:
        return 'English';
    }
  }

  void _syncLanguageFromService() {
    final svc = _languageService;
    if (svc == null || !mounted) return;
    final nextLabel = _labelForAppLanguage(svc.current);
    if (_language != nextLabel) {
      setState(() => _language = nextLabel);
    }
    widget.workflowController?.setLanguageCode(svc.code);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final svc = ActionVaniSessionScope.maybeLanguageServiceOf(context);
    if (!identical(svc, _languageService)) {
      _languageService?.removeListener(_syncLanguageFromService);
      _languageService = svc;
      _languageService?.addListener(_syncLanguageFromService);
      _syncLanguageFromService();
    }
  }
  int _demoRequest = 0;
  VoiceUiState _liveVoiceState = VoiceUiState.idle;
  bool _isExtractingDocument = false;
  bool _portalLoginDialogOpen = false;
  bool _consentChecked = false;
  String? _playingAudioPath;
  int _lastMessageCount = 0;
  final TextEditingController _requestController = TextEditingController();
  final ScrollController _scrollController = ScrollController();

  final List<VoiceMessage> _demoMessages = [
    const VoiceMessage(
      text: 'Hello! I can help you fill out an application. Tap the microphone to begin.',
      fromAssistant: true,
    ),
  ];

  final List<CapturedField> _demoFields = [];

  VoiceUiState get _state => widget.demoMode ? _demoState : widget.voiceState;

  List<VoiceMessage> get _messages {
    if (widget.demoMode) return _demoMessages;
    final controller = widget.workflowController;
    if (controller != null) {
      return controller.messages
          .map(
            (m) => VoiceMessage(
              text: m.text,
              fromAssistant: m.fromAssistant,
              audioPath: m.audioPath,
            ),
          )
          .toList(growable: false);
    }
    return widget.messages;
  }

  List<CapturedField> get _fields {
    if (widget.demoMode) return _demoFields;
    final controller = widget.workflowController;
    if (controller != null) {
      return controller.draftFields.entries
          .map((e) => CapturedField(label: e.key, value: e.value))
          .toList(growable: false);
    }
    return widget.capturedFields;
  }

  Future<void> _submitTextRequest() async {
    final controller = widget.workflowController;
    if (controller == null) return;
    final text = _requestController.text.trim();
    if (text.isEmpty || controller.isBusy) return;
    final parsed = WorkflowController.parseAndSanitizeText(text);
    if (parsed.fields.isNotEmpty || parsed.hasSensitiveData || !text.contains(':')) {
      _requestController.clear();
    }
    await controller.submitNaturalOrStructuredInput(text);
  }

  Future<void> _uploadDocumentForSlot(
    WorkflowController controller, {
    required String slotKey,
    String accept = '.pdf,.jpg,.jpeg,.png',
    int maxSizeKb = 2048,
  }) async {
    final ocr = widget.documentOcrService;
    if (ocr == null || _isExtractingDocument || controller.isBusy) return;
    final picked = await ocr.pickDocument();
    if (picked == null || !mounted) return;

    final file = File(picked.path);
    final inMemoryBytes = picked.bytes;
    if (inMemoryBytes == null && !await file.exists()) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('This document could not be read. Please select another file.'),
        ),
      );
      return;
    }

    final ext = '.${picked.name.split('.').last.toLowerCase()}';
    final allowed = accept
        .split(',')
        .map((e) => e.trim().toLowerCase())
        .where((e) => e.isNotEmpty)
        .toList();
    if (allowed.isNotEmpty && !allowed.contains(ext)) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Please upload a PDF, JPG or PNG file.'),
        ),
      );
      return;
    }

    final len = inMemoryBytes != null ? inMemoryBytes.length : await file.length();
    if (len <= 0) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('This document could not be read. Please select another file.'),
        ),
      );
      return;
    }
    if (len > maxSizeKb * 1024) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('This file exceeds the permitted size ($maxSizeKb KB).'),
        ),
      );
      return;
    }

    final token = controller.authToken;
    if (token == null || token.isEmpty) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Please sign in to upload documents.')),
      );
      return;
    }

    setState(() => _isExtractingDocument = true);
    try {
      if (inMemoryBytes != null) {
        await AuthProfileService().uploadDocumentBytes(
          authToken: token,
          bytes: inMemoryBytes,
          filename: picked.name,
          category: slotKey,
        );
      } else {
        await AuthProfileService().uploadDocument(
          authToken: token,
          file: file,
          category: slotKey,
          filename: picked.name,
        );
      }
      if (!mounted) return;
      await controller.executeDocumentUploads();
    } catch (e) {
      if (!mounted) return;
      final msg = e.toString().replaceFirst(RegExp(r'^Bad state:\s*'), '');
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            msg.isNotEmpty
                ? msg
                : 'Could not upload document. Please select another file.',
          ),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _isExtractingDocument = false);
      }
    }
  }

  Future<void> _pickAndExtractDocument(
    WorkflowController controller, {
    required bool useCamera,
  }) async {
    final ocr = widget.documentOcrService;
    if (ocr == null || _isExtractingDocument) return;

    final picked = useCamera ? await ocr.capturePhoto() : await ocr.pickDocument();
    if (picked == null || !mounted) return;

    await _extractAndReviewFile(
      controller,
      File(picked.path),
      displayName: picked.name,
      rawBytes: picked.bytes,
    );
  }

  Future<void> _extractAndReviewFile(
    WorkflowController controller,
    File file, {
    String? displayName,
    Uint8List? rawBytes,
  }) async {
    final ocr = widget.documentOcrService;
    if (ocr == null) return;
    setState(() => _isExtractingDocument = true);

    try {
      final result = await ocr.extractDocument(
        file,
        authToken: controller.authToken,
        rawBytes: rawBytes,
      );
      if (!mounted) return;
      if (result.fields.isEmpty) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('No non-sensitive fields could be extracted.'),
          ),
        );
        return;
      }

      final editedPatch = await showDialog<Map<String, dynamic>>(
        context: context,
        builder: (_) => _OcrReviewDialog(
          documentLabel: displayName ?? result.documentType,
          result: result,
        ),
      );
      if (controller.pendingDocumentSlot != null &&
          controller.authToken != null &&
          controller.authToken!.isNotEmpty) {
        try {
          if (rawBytes != null) {
            await AuthProfileService().uploadDocumentBytes(
              authToken: controller.authToken!,
              bytes: rawBytes,
              filename: displayName ?? 'document',
            );
          } else {
            await AuthProfileService().uploadDocument(
              authToken: controller.authToken!,
              file: file,
            );
          }
        } catch (_) {
          // Proceed to executeDocumentUploads even if upload fails so slot feedback surfaces.
        }
      }
      if (editedPatch != null && editedPatch.isNotEmpty && mounted) {
        if (controller.pendingDocumentSlot != null) {
          await controller.executeDocumentUploads();
        } else {
          await controller.submitTextRequest(
            editedPatch,
            userDisplayText:
                'Applied reviewed document details (${displayName ?? result.documentType}).',
          );
        }
      } else if (controller.pendingDocumentSlot != null && mounted) {
        await controller.executeDocumentUploads();
      }
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Could not extract document details. Check format and size (max 20 MB).'),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _isExtractingDocument = false);
      }
    }
  }

  Future<void> _toggleVoicePlayback(String audioPath) async {
    final voice = widget.voiceInputService;
    if (voice == null) return;
    if (_playingAudioPath == audioPath) {
      await voice.stopPlayback();
      if (mounted) setState(() => _playingAudioPath = null);
      return;
    }
    final started = await voice.playAudio(audioPath);
    if (mounted) {
      setState(() => _playingAudioPath = started ? audioPath : null);
    }
  }

  @override
  void initState() {
    super.initState();
    _demoState = widget.voiceState;
  }

  @override
  void didUpdateWidget(covariant ActionVaniHomeScreen oldWidget) {
    super.didUpdateWidget(oldWidget);

    if (oldWidget.voiceState != widget.voiceState && !widget.demoMode) {
      // The live state is supplied by the parent when integrated.
    }
  }

  @override
  void dispose() {
    _languageService?.removeListener(_syncLanguageFromService);
    _requestController.dispose();
    _scrollController.dispose();
    _demoRequest++;
    super.dispose();
  }

  void _setDemoState(VoiceUiState state) {
    if (!mounted) return;

    setState(() {
      _demoState = state;
    });
  }

  Future<void> _handleMicrophone() async {
    // Live mode: use VoiceInputService when provided, otherwise external callbacks.
    if (!widget.demoMode) {
      final voice = widget.voiceInputService;
      final controller = widget.workflowController;
      if (voice != null && controller != null) {
        if (_liveVoiceState == VoiceUiState.processing || controller.isBusy) {
          return;
        }
        if (_liveVoiceState != VoiceUiState.listening) {
          final granted = await voice.ensureMicrophonePermission();
          if (!granted) {
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text('Microphone permission is required for voice input.'),
                ),
              );
            }
            return;
          }
          final path = await voice.startRecording();
          if (path == null) {
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text('Voice recording is unavailable on this device.'),
                ),
              );
            }
            return;
          }
          if (mounted) {
            setState(() => _liveVoiceState = VoiceUiState.listening);
          }
          return;
        }

        if (mounted) {
          setState(() => _liveVoiceState = VoiceUiState.processing);
        }
        try {
          final path = await voice.stopRecording();
          if (path == null || path.isEmpty) {
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text('Could not capture audio recording. Please try again.'),
                ),
              );
            }
            return;
          }
          final result = await voice.uploadAudioFile(
            File(path),
            languageCode: controller.languageCode,
            authToken: controller.authToken,
          );
          if (result.transcript.trim().isEmpty) {
            if (mounted) {
              ScaffoldMessenger.of(context).showSnackBar(
                const SnackBar(
                  content: Text('No speech was detected in that recording. Please try speaking again.'),
                ),
              );
            }
            return;
          }
          await controller.handleVoiceTranscript(result, audioPath: path);
        } catch (_) {
          if (mounted) {
            ScaffoldMessenger.of(context).showSnackBar(
              const SnackBar(
                content: Text('Could not transcribe voice input. Please try typing.'),
              ),
            );
          }
        } finally {
          if (mounted) {
            setState(() => _liveVoiceState = VoiceUiState.idle);
          }
        }
        return;
      }

      if (_state == VoiceUiState.listening) {
        widget.onStopRecording?.call();
      } else if (_state != VoiceUiState.processing) {
        widget.onStartRecording?.call();
      }

      return;
    }

    // Do not allow another action while processing.
    if (_state == VoiceUiState.processing) return;

    // First tap: enter listening state.
    if (_state != VoiceUiState.listening) {
      _demoRequest++;
      _setDemoState(VoiceUiState.listening);
      return;
    }

    // Second tap: simulate processing.
    final request = ++_demoRequest;

    _setDemoState(VoiceUiState.processing);

    // Simulate voice processing.
    await Future<void>.delayed(const Duration(milliseconds: 900));

    if (!mounted || request != _demoRequest) return;

    // Add demo conversation and captured information.
    setState(() {
      _demoMessages.addAll(const [
        VoiceMessage(
          text: 'My district is Bengaluru Urban.',
          fromAssistant: false,
        ),
        VoiceMessage(
          text: 'Thanks! I understood your district as Bengaluru Urban. Is that correct?',
          fromAssistant: true,
        ),
      ]);

      _demoFields.removeWhere((field) => field.label == 'District');

      _demoFields.add(
        const CapturedField(label: 'District', value: 'Bengaluru Urban'),
      );
    });

    // Display the green success tick.
    _setDemoState(VoiceUiState.responseReceived);

    // Keep the success tick visible for 1.5 seconds.
    await Future<void>.delayed(const Duration(milliseconds: 1500));

    // Avoid resetting if the widget was disposed or a new request started.
    if (!mounted || request != _demoRequest) return;

    // Return to the idle microphone.
    if (_demoState == VoiceUiState.responseReceived) {
      _setDemoState(VoiceUiState.idle);
    }
  }

  void _showDemoNotice(String feature) {
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text('$feature will open when navigation is connected.'),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final controller = widget.workflowController;
    if (controller == null) {
      return _buildScaffold(context);
    }
    return AnimatedBuilder(
      animation: controller,
      builder: (context, _) => _buildScaffold(context),
    );
  }

  Widget _buildScaffold(BuildContext context) {
    final controller = widget.workflowController;
    final effectiveState = (!widget.demoMode && controller != null)
        ? (_liveVoiceState != VoiceUiState.idle
            ? _liveVoiceState
            : (controller.isBusy
                ? VoiceUiState.processing
                : (controller.lastError != null
                    ? VoiceUiState.error
                    : _state)))
        : _state;

    final status = switch (effectiveState) {
      VoiceUiState.idle => 'Tap to speak',
      VoiceUiState.listening => 'Listening to you…',
      VoiceUiState.processing => 'Understanding your answer…',
      VoiceUiState.responseReceived => 'Answer received',
      VoiceUiState.error => 'Something went wrong',
    };

    final hint = switch (effectiveState) {
      VoiceUiState.idle => 'Speak naturally. We’ll guide you step by step.',
      VoiceUiState.listening => 'Tap again when you are finished speaking.',
      VoiceUiState.processing => 'Please wait a moment.',
      VoiceUiState.responseReceived =>
        'Review the information below or speak again.',
      VoiceUiState.error => 'Please try again.',
    };

    final currentCount = _messages.length;
    if (currentCount > _lastMessageCount) {
      _lastMessageCount = currentCount;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (_scrollController.hasClients) {
          _scrollController.animateTo(
            _scrollController.position.maxScrollExtent,
            duration: const Duration(milliseconds: 150),
            curve: Curves.easeOut,
          );
        }
      });
    }

    if (!widget.demoMode &&
        controller != null &&
        controller.requiresPortalLogin &&
        !controller.isBusy &&
        !_portalLoginDialogOpen) {
      _portalLoginDialogOpen = true;
      WidgetsBinding.instance.addPostFrameCallback((_) async {
        if (!mounted) {
          _portalLoginDialogOpen = false;
          return;
        }
        final creds = await showActionVaniPortalLoginDialog(
          context,
          isPlaintextConnection: BackendConfig.websocketUrl.startsWith('ws://'),
          initialRegisterMode: controller.portalRegisterMode,
          linkedUsername: controller.linkedPortalUsername,
        );
        _portalLoginDialogOpen = false;
        if (!mounted) return;
        if (creds != null) {
          if (creds.isRegister) {
            await controller.submitPortalRegister(
              fullName: creds.fullName,
              username: creds.username,
              email: creds.email,
              mobile: creds.mobile,
              password: creds.password,
            );
          } else {
            await controller.submitPortalLogin(
              username: creds.username,
              password: creds.password,
            );
          }
        } else {
          controller.dismissPortalLoginPrompt();
        }
      });
    }

    return Scaffold(
      backgroundColor: _canvas,
      appBar: AppBar(
        backgroundColor: _canvas,
        surfaceTintColor: Colors.transparent,
        elevation: 0,
        titleSpacing: 20,
        title: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.graphic_eq_rounded, color: _navy, size: 30),
            SizedBox(width: 8),
            Text(
              'Action',
              style: TextStyle(fontWeight: FontWeight.w800, color: _ink),
            ),
            Text(
              'Vani',
              style: TextStyle(fontWeight: FontWeight.w800, color: _dustyBlue),
            ),
          ],
        ),
        actions: [
          if (widget.ttsService != null)
            AnimatedBuilder(
              animation: widget.ttsService!,
              builder: (context, _) {
                final muted = widget.ttsService!.isMuted;
                return IconButton(
                  tooltip: muted ? 'Unmute spoken replies' : 'Mute spoken replies',
                  onPressed: widget.ttsService!.toggleMute,
                  icon: Icon(
                    muted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
                    color: _navy,
                  ),
                );
              },
            ),
          PopupMenuButton<String>(
            tooltip: 'Choose language',
            initialValue: _language,
            onSelected: (value) {
              setState(() {
                _language = value;
              });
              final lang = AppLanguage.fromCodeOrName(value);
              ActionVaniSessionScope.maybeLanguageServiceOf(context)?.setLanguage(lang);
              widget.workflowController?.setLanguageCode(lang.code);
              widget.onLanguageChanged?.call(value);
            },
            itemBuilder: (_) => const [
              PopupMenuItem(value: 'English', child: Text('English')),
              PopupMenuItem(value: 'हिन्दी', child: Text('हिन्दी')),
              PopupMenuItem(value: 'ಕನ್ನಡ', child: Text('ಕನ್ನಡ')),
            ],
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 8),
              child: Row(
                children: [
                  const Icon(Icons.language_rounded, color: _navy),
                  const SizedBox(width: 5),
                  Text(
                    _language,
                    style: const TextStyle(color: _navy, fontSize: 13),
                  ),
                  const Icon(Icons.arrow_drop_down, color: _navy),
                ],
              ),
            ),
          ),
          if (!widget.demoMode && controller != null)
            PopupMenuButton<String>(
              key: const Key('conversation_options_menu'),
              tooltip: 'Conversation options',
              icon: const Icon(Icons.more_vert_rounded, color: _navy),
              onSelected: (value) async {
                if (value == 'restart_application' ||
                    value == 'cancel_application') {
                  final confirmed = await showDialog<bool>(
                    context: context,
                    builder: (ctx) => AlertDialog(
                      title: Text(
                        value == 'restart_application'
                            ? 'Restart application?'
                            : 'Cancel application?',
                      ),
                      content: const Text(
                        'Your uploaded documents, saved profile, login, and receipts will stay safe.',
                      ),
                      actions: [
                        TextButton(
                          onPressed: () => Navigator.of(ctx).pop(false),
                          child: const Text('Keep current'),
                        ),
                        FilledButton(
                          onPressed: () => Navigator.of(ctx).pop(true),
                          child: const Text('Confirm'),
                        ),
                      ],
                    ),
                  );
                  if (confirmed == true) {
                    await controller.executeWorkflowControl(
                      value,
                      confirm: true,
                    );
                  }
                } else {
                  await controller.executeWorkflowControl(value);
                }
              },
              itemBuilder: (_) => const [
                PopupMenuItem(
                  value: 'new_conversation',
                  child: Text('New conversation'),
                ),
                PopupMenuItem(
                  value: 'refresh_status',
                  child: Text('Refresh status'),
                ),
                PopupMenuItem(
                  value: 'pause_workflow',
                  child: Text('Pause'),
                ),
                PopupMenuItem(
                  value: 'resume_workflow',
                  child: Text('Resume'),
                ),
                PopupMenuDivider(),
                PopupMenuItem(
                  value: 'restart_application',
                  child: Text('Restart application'),
                ),
                PopupMenuItem(
                  value: 'cancel_application',
                  child: Text('Cancel application'),
                ),
              ],
            ),
        ],
      ),
      body: SafeArea(
        child: Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: (!widget.demoMode && controller != null)
                ? _buildLiveChatLayout(
                    context,
                    controller,
                    effectiveState,
                    status,
                    hint,
                  )
                : ListView(
                    controller: _scrollController,
                    padding: const EdgeInsets.fromLTRB(20, 12, 20, 32),
                    children: [
                if (widget.demoMode)
                  const Padding(
                    padding: EdgeInsets.only(bottom: 12),
                    child: Text(
                      'DEMO PREVIEW · Sample data only',
                      style: TextStyle(
                        color: _muted,
                        fontSize: 11,
                        letterSpacing: 1.2,
                      ),
                    ),
                  ),

                // Welcome heading
                const Text(
                  'Forms made simple.',
                  style: TextStyle(
                    color: _ink,
                    fontSize: 30,
                    fontWeight: FontWeight.w800,
                    height: 1.12,
                    letterSpacing: -0.7,
                  ),
                ),

                const SizedBox(height: 8),

                const Text(
                  'Just speak, and ActionVani will help you complete your application.',
                  style: TextStyle(color: _muted, fontSize: 16, height: 1.5),
                ),

                const SizedBox(height: 22),

                // Voice assistant card
                Container(
                  padding: const EdgeInsets.symmetric(
                    vertical: 30,
                    horizontal: 18,
                  ),
                  decoration: BoxDecoration(
                    color: Colors.white,
                    borderRadius: BorderRadius.circular(26),
                    border: Border.all(color: _border),
                  ),
                  child: Column(
                    children: [
                      const Text(
                        'YOUR VOICE ASSISTANT',
                        style: TextStyle(
                          color: _muted,
                          fontSize: 12,
                          fontWeight: FontWeight.w700,
                          letterSpacing: 1.3,
                        ),
                      ),

                      const SizedBox(height: 26),

                      // Reusable microphone widget
                      MicrophoneButton(
                        isListening: effectiveState == VoiceUiState.listening,
                        isProcessing: effectiveState == VoiceUiState.processing,
                        hasError: effectiveState == VoiceUiState.error,
                        isResponseReceived:
                            effectiveState == VoiceUiState.responseReceived,
                        onTap: _handleMicrophone,
                      ),

                      const SizedBox(height: 16),

                      Text(
                        status,
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          color: _ink,
                          fontSize: 21,
                          fontWeight: FontWeight.w700,
                        ),
                      ),

                      const SizedBox(height: 6),

                      Text(
                        hint,
                        textAlign: TextAlign.center,
                        style: const TextStyle(
                          color: _muted,
                          fontSize: 14,
                          height: 1.4,
                        ),
                      ),

                      if (effectiveState == VoiceUiState.listening) ...[
                        const SizedBox(height: 16),
                        const RecordingIndicator(),
                      ],
                    ], // Close voice assistant Column children
                  ), // Close voice assistant Column
                ), // Close voice assistant Container

                if (widget.demoMode) ...[
                  const SizedBox(height: 22),

                  // Government service categories
                  _sectionTitle('Explore services', Icons.grid_view_rounded),

                  const SizedBox(height: 12),

                  GridView.count(
                  crossAxisCount: 2,
                  shrinkWrap: true,
                  physics: const NeverScrollableScrollPhysics(),
                  crossAxisSpacing: 12,
                  mainAxisSpacing: 12,
                  childAspectRatio: 1.45,
                  children: const [
                    _ServiceCategoryTile(
                      icon: Icons.school_outlined,
                      title: 'Education',
                      subtitle: 'Scholarships & student services',
                    ),
                    _ServiceCategoryTile(
                      icon: Icons.description_outlined,
                      title: 'Certificates',
                      subtitle: 'Income, caste & residence',
                    ),
                    _ServiceCategoryTile(
                      icon: Icons.volunteer_activism_outlined,
                      title: 'Social Welfare',
                      subtitle: 'Support & welfare services',
                    ),
                    _ServiceCategoryTile(
                      icon: Icons.work_outline_rounded,
                      title: 'Employment',
                      subtitle: 'Employment-related services',
                    ),
                  ],
                ),

                const SizedBox(height: 22),

                // Shortcut buttons
                Row(
                  children: [
                    Expanded(
                      child: _ShortcutTile(
                        icon: Icons.description_outlined,
                        label: 'New Application',
                        onTap: () {
                          if (widget.onNewApplication != null) {
                            widget.onNewApplication!();
                          } else {
                            _showDemoNotice('New Application');
                          }
                        },
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: _ShortcutTile(
                        icon: Icons.receipt_long_outlined,
                        label: 'Receipts',
                        onTap: () {
                          if (widget.onReceipts != null) {
                            widget.onReceipts!();
                          } else {
                            _showDemoNotice('Receipts');
                          }
                        },
                      ),
                    ),
                    const SizedBox(width: 12),
                    Expanded(
                      child: _ShortcutTile(
                        icon: Icons.help_outline_rounded,
                        label: 'Help',
                        onTap: () {
                          if (widget.onHelp != null) {
                            widget.onHelp!();
                          } else {
                            _showDemoNotice('Help');
                          }
                        },
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 12),

                _ShortcutTile(
                  icon: Icons.timeline_rounded,
                  label: 'Application Journey',
                  onTap: () {
                    if (widget.onApplicationJourney != null) {
                      widget.onApplicationJourney!();
                    } else {
                      _showDemoNotice('Application Journey');
                    }
                  },
                ),

                const SizedBox(height: 28),
                ],

                if (!widget.demoMode && controller != null) ...[
                  _buildTextWorkflowCard(controller),
                  const SizedBox(height: 18),
                  if (controller.activities.isNotEmpty) ...[
                    ActivityFeed(
                      steps: controller.activities,
                      progress: controller.automationProgress,
                    ),
                    const SizedBox(height: 22),
                  ],
                ] else if (widget.backendSessionService != null) ...[
                  BackendTestPanel(service: widget.backendSessionService!),
                  const SizedBox(height: 22),
                ],

                // Conversation section
                _sectionTitle('Conversation', Icons.forum_outlined),

                const SizedBox(height: 12),

                if (_messages.isEmpty)
                  const _EmptyPanel(
                    icon: Icons.chat_bubble_outline_rounded,
                    text: 'Your conversation will appear here.',
                  )
                else
                  ..._messages.map(
                    (message) => Padding(
                      padding: const EdgeInsets.only(bottom: 10),
                      child: Align(
                        alignment: message.fromAssistant
                            ? Alignment.centerLeft
                            : Alignment.centerRight,
                        child: Container(
                          constraints: const BoxConstraints(maxWidth: 440),
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: message.fromAssistant
                                ? Colors.white
                                : const Color(0xFFDDE8ED),
                            borderRadius: BorderRadius.circular(18),
                            border: Border.all(color: _border),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                message.fromAssistant ? 'ActionVani' : 'You',
                                style: const TextStyle(
                                  color: _navy,
                                  fontWeight: FontWeight.w700,
                                  fontSize: 12,
                                ),
                              ),
                              const SizedBox(height: 6),
                              Text(
                                message.text,
                                style: const TextStyle(
                                  color: _ink,
                                  fontSize: 15,
                                  height: 1.45,
                                ),
                              ),
                              if (!message.fromAssistant &&
                                  message.audioPath != null &&
                                  widget.voiceInputService != null) ...[
                                const SizedBox(height: 8),
                                TextButton.icon(
                                  style: TextButton.styleFrom(
                                    padding: EdgeInsets.zero,
                                    minimumSize: const Size(0, 30),
                                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                                  ),
                                  onPressed: () =>
                                      _toggleVoicePlayback(message.audioPath!),
                                  icon: Icon(
                                    _playingAudioPath == message.audioPath
                                        ? Icons.stop_circle_outlined
                                        : Icons.play_circle_outline,
                                    size: 18,
                                    color: _navy,
                                  ),
                                  label: Text(
                                    _playingAudioPath == message.audioPath
                                        ? 'Stop Voice Note'
                                        : 'Play Voice Note',
                                    style: const TextStyle(
                                      color: _navy,
                                      fontSize: 12,
                                      fontWeight: FontWeight.w600,
                                    ),
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),

                const SizedBox(height: 20),

                // Captured information section
                _sectionTitle(
                  'Information understood',
                  Icons.fact_check_outlined,
                ),

                const SizedBox(height: 12),

                if (!widget.demoMode && controller != null) ...[
                  if (!controller.showApplicationPreview)
                    _EmptyPanel(
                      icon: Icons.forum_outlined,
                      text: controller.draftFields.isEmpty
                          ? 'Information you share will be collected step by step here.'
                          : 'Collecting details (${controller.draftFields.length} saved). Complete remaining questions in chat before reviewing.',
                    )
                  else ...[
                    ..._fields.map(
                      (field) => SummaryCard(
                        label: field.label,
                        value: field.value,
                        isRecognised: true,
                      ),
                    ),
                    if (controller.manualReviewFields.isNotEmpty &&
                        !controller.readyForReview) ...[
                      const SizedBox(height: 12),
                      _buildInlineConsentCard(controller),
                    ],
                    const SizedBox(height: 14),
                    SizedBox(
                      width: double.infinity,
                      child: ElevatedButton.icon(
                        onPressed: widget.onNewApplication,
                        icon: const Icon(Icons.fact_check_outlined),
                        label: Text(
                          controller.readyForReview
                              ? 'Review & Confirm Application'
                              : 'Review Application Details',
                        ),
                      ),
                    ),
                  ],
                ] else if (_fields.isEmpty)
                  const _EmptyPanel(
                    icon: Icons.assignment_outlined,
                    text:
                        'Information you share will be shown here for review.',
                  )
                else
                  ..._fields.map(
                    (field) => SummaryCard(
                      label: field.label,
                      value: field.value,
                      isRecognised: true,
                    ),
                  ),

                const SizedBox(height: 20),

                // Password safety reminder
                const Row(
                  children: [
                    Icon(Icons.lock_outline, size: 17, color: _muted),
                    SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Never speak your password or OTP aloud.',
                        style: TextStyle(color: _muted, fontSize: 13),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildInlineConsentCard(WorkflowController controller) {
    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: _dustyBlue),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text(
            'Manual Consent Required',
            style: TextStyle(
              color: _navy,
              fontSize: 14,
              fontWeight: FontWeight.w700,
            ),
          ),
          Material(
            color: Colors.transparent,
            child: CheckboxListTile(
              contentPadding: EdgeInsets.zero,
              value: _consentChecked,
              onChanged: controller.isBusy
                  ? null
                  : (val) => setState(() => _consentChecked = val == true),
              title: const Text(
                'I confirm that the above details are accurate and I consent to submit this demonstration application.',
                style: TextStyle(color: _ink, fontSize: 13),
              ),
            ),
          ),
          SizedBox(
            width: double.infinity,
            child: ElevatedButton.icon(
              onPressed: (!_consentChecked || controller.isBusy)
                  ? null
                  : () => controller.submitConsent(confirmed: true),
              icon: const Icon(Icons.verified_user_outlined, size: 18),
              label: const Text('Confirm Consent'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTextWorkflowCard(WorkflowController controller) {
    final disabled = controller.isBusy || _isExtractingDocument;
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 6),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: _border),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Row(
            children: [
              Icon(Icons.edit_note_rounded, color: _navy, size: 18),
              SizedBox(width: 6),
              Text(
                'Type your application details',
                style: TextStyle(
                  color: _ink,
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                ),
              ),
            ],
          ),
          const SizedBox(height: 4),
          TextField(
            controller: _requestController,
            minLines: 1,
            maxLines: 3,
            enabled: !disabled,
            decoration: InputDecoration(
              hintText:
                  'Ask for a service or reply naturally (e.g. My name is Priyanka)',
              isDense: true,
              border: OutlineInputBorder(
                borderRadius: BorderRadius.circular(12),
              ),
              contentPadding: const EdgeInsets.symmetric(
                horizontal: 10,
                vertical: 6,
              ),
            ),
            onSubmitted: (_) => _submitTextRequest(),
          ),
          const SizedBox(height: 4),
          Row(
            children: [
              if (widget.voiceInputService != null)
                IconButton(
                  tooltip: _liveVoiceState == VoiceUiState.listening
                      ? 'Stop voice recording'
                      : 'Record voice message',
                  onPressed: disabled ? null : _handleMicrophone,
                  icon: Icon(
                    _liveVoiceState == VoiceUiState.listening
                        ? Icons.stop_circle_rounded
                        : Icons.mic_rounded,
                    color: _liveVoiceState == VoiceUiState.listening
                        ? const Color(0xFFD94B3D)
                        : _navy,
                  ),
                ),
              if (widget.documentOcrService != null) ...[
                IconButton(
                  tooltip: 'Attach PDF or Image',
                  onPressed: disabled
                      ? null
                      : () => _pickAndExtractDocument(controller, useCamera: false),
                  icon: const Icon(Icons.attach_file_rounded, color: _navy),
                ),
                IconButton(
                  tooltip: 'Scan Document with Camera',
                  onPressed: disabled
                      ? null
                      : () => _pickAndExtractDocument(controller, useCamera: true),
                  icon: const Icon(Icons.camera_alt_outlined, color: _navy),
                ),
              ],
              const SizedBox(width: 4),
              Expanded(
                child: ElevatedButton.icon(
                  onPressed: disabled ? null : _submitTextRequest,
                  icon: const Icon(Icons.send_rounded, size: 18),
                  label: Text(
                    _isExtractingDocument
                        ? 'Reading Document...'
                        : (controller.isBusy ? 'Processing...' : 'Submit Details'),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildVoiceAssistantCard(
    VoiceUiState effectiveState,
    String status,
    String hint, {
    bool compact = false,
  }) {
    return Container(
      padding: EdgeInsets.symmetric(
        vertical: compact ? 18 : 30,
        horizontal: 18,
      ),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(26),
        border: Border.all(color: _border),
      ),
      child: Column(
        children: [
          const Text(
            'YOUR VOICE ASSISTANT',
            style: TextStyle(
              color: _muted,
              fontSize: 12,
              fontWeight: FontWeight.w700,
              letterSpacing: 1.3,
            ),
          ),
          SizedBox(height: compact ? 14 : 26),
          MicrophoneButton(
            isListening: effectiveState == VoiceUiState.listening,
            isProcessing: effectiveState == VoiceUiState.processing,
            hasError: effectiveState == VoiceUiState.error,
            isResponseReceived: effectiveState == VoiceUiState.responseReceived,
            onTap: _handleMicrophone,
          ),
          SizedBox(height: compact ? 10 : 16),
          Text(
            status,
            textAlign: TextAlign.center,
            style: const TextStyle(
              color: _ink,
              fontSize: 21,
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 6),
          Text(
            hint,
            textAlign: TextAlign.center,
            style: const TextStyle(
              color: _muted,
              fontSize: 14,
              height: 1.4,
            ),
          ),
          if (effectiveState == VoiceUiState.listening) ...[
            const SizedBox(height: 12),
            const RecordingIndicator(),
          ],
        ],
      ),
    );
  }

  Widget _buildLiveChatLayout(
    BuildContext context,
    WorkflowController controller,
    VoiceUiState effectiveState,
    String status,
    String hint,
  ) {
    final keyboardOpen = MediaQuery.viewInsetsOf(context).bottom > 0;
    final quickReplies = controller.pendingQuickReplies;
    final canTapChips =
        quickReplies.isNotEmpty && !controller.isBusy && !_isExtractingDocument;

    return Column(
      children: [
        _buildLiveConnectionBanner(controller),
        Expanded(
          child: ListView(
            controller: _scrollController,
            padding: const EdgeInsets.fromLTRB(20, 4, 20, 12),
            children: [
              _buildVoiceAssistantCard(
                effectiveState,
                status,
                hint,
                compact: true,
              ),
              const SizedBox(height: 14),
              _sectionTitle('Conversation', Icons.forum_outlined),
              const SizedBox(height: 8),
              if (_messages.isEmpty)
                const _EmptyPanel(
                  icon: Icons.chat_bubble_outline_rounded,
                  text: 'Your conversation will appear here.',
                )
              else
                ..._messages.map(
                  (message) => Padding(
                    padding: const EdgeInsets.only(bottom: 8),
                    child: Align(
                      alignment: message.fromAssistant
                          ? Alignment.centerLeft
                          : Alignment.centerRight,
                      child: Container(
                        constraints: const BoxConstraints(maxWidth: 440),
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: message.fromAssistant
                              ? Colors.white
                              : const Color(0xFFDDE8ED),
                          borderRadius: BorderRadius.circular(18),
                          border: Border.all(color: _border),
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              message.fromAssistant ? 'ActionVani' : 'You',
                              style: const TextStyle(
                                color: _navy,
                                fontWeight: FontWeight.w700,
                                fontSize: 12,
                              ),
                            ),
                            const SizedBox(height: 4),
                            Text(
                              message.text,
                              style: const TextStyle(
                                color: _ink,
                                fontSize: 15,
                                height: 1.45,
                              ),
                            ),
                            if (!message.fromAssistant &&
                                message.audioPath != null &&
                                widget.voiceInputService != null) ...[
                              const SizedBox(height: 6),
                              TextButton.icon(
                                style: TextButton.styleFrom(
                                  padding: EdgeInsets.zero,
                                  minimumSize: const Size(0, 30),
                                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                                ),
                                onPressed: () =>
                                    _toggleVoicePlayback(message.audioPath!),
                                icon: Icon(
                                  _playingAudioPath == message.audioPath
                                      ? Icons.stop_circle_outlined
                                      : Icons.play_circle_outline,
                                  size: 18,
                                  color: _navy,
                                ),
                                label: Text(
                                  _playingAudioPath == message.audioPath
                                      ? 'Stop Voice Note'
                                      : 'Play Voice Note',
                                  style: const TextStyle(
                                    color: _navy,
                                    fontSize: 12,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
              if (quickReplies.isNotEmpty) ...[
                const SizedBox(height: 4),
                Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: quickReplies
                      .map(
                        (option) => ActionChip(
                          label: Text(option),
                          backgroundColor: Colors.white,
                          side: const BorderSide(color: _navy),
                          labelStyle: const TextStyle(
                            color: _navy,
                            fontWeight: FontWeight.w600,
                            fontSize: 13,
                          ),
                          onPressed: canTapChips
                              ? () => controller.submitSectionAnswer(option)
                              : null,
                        ),
                      )
                      .toList(growable: false),
                ),
                const SizedBox(height: 10),
              ],
              _buildPhase2fActionCard(context, controller),
              if (controller.showApplicationPreview) ...[
                const SizedBox(height: 12),
                _sectionTitle(
                  'Information understood',
                  Icons.fact_check_outlined,
                ),
                const SizedBox(height: 10),
                ..._fields.map(
                  (field) => SummaryCard(
                    label: field.label,
                    value: field.value,
                    isRecognised: true,
                  ),
                ),
                if (controller.manualReviewFields.isNotEmpty &&
                    !controller.readyForReview) ...[
                  const SizedBox(height: 12),
                  _buildInlineConsentCard(controller),
                ],
                const SizedBox(height: 12),
                SizedBox(
                  width: double.infinity,
                  child: ElevatedButton.icon(
                    onPressed: widget.onNewApplication,
                    icon: const Icon(Icons.fact_check_outlined),
                    label: Text(
                      controller.readyForReview
                          ? 'Review & Confirm Application'
                          : 'Review Application Details',
                    ),
                  ),
                ),
              ],
            ],
          ),
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 2, 16, 4),
          child: _buildTextWorkflowCard(controller),
        ),
        if (!keyboardOpen &&
            (controller.activities.isNotEmpty ||
                controller.automationProgress != null))
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 0, 16, 4),
            child: Material(
              color: Colors.white,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(16),
                side: const BorderSide(color: _border),
              ),
              clipBehavior: Clip.antiAlias,
              child: Theme(
                data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                child: ExpansionTile(
                  initiallyExpanded: false,
                  tilePadding: const EdgeInsets.symmetric(horizontal: 14),
                  childrenPadding: const EdgeInsets.fromLTRB(12, 0, 12, 10),
                  leading: const Icon(Icons.timeline_rounded, color: _navy, size: 20),
                  title: const Text(
                    'LIVE WORKFLOW ACTIVITY',
                    style: TextStyle(
                      color: _ink,
                      fontSize: 12,
                      fontWeight: FontWeight.w700,
                      letterSpacing: 1.0,
                    ),
                  ),
                  children: [
                    ConstrainedBox(
                      constraints: const BoxConstraints(maxHeight: 140),
                      child: SingleChildScrollView(
                        child: ActivityFeed(
                          steps: controller.activities,
                          progress: controller.automationProgress,
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildPhase2fActionCard(
    BuildContext context,
    WorkflowController controller,
  ) {
    final wfState = controller.sectionWorkflowState;
    if (wfState == null || wfState.isEmpty) {
      return const SizedBox.shrink();
    }

    if (wfState == 'WAIT_FOR_BANK_DETAILS') {
      final isEncrypted = BackendConfig.websocketUrl.startsWith('wss://');
      final canEnterOnPhone = isEncrypted ||
          controller.demoPortalBankingAllowed ||
          BackendConfig.allowPlaintextLocalDev;
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Bank Account Details (Section H)',
              style: TextStyle(
                color: _ink,
                fontSize: 15,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              !canEnterOnPhone
                  ? 'Encrypted wss:// transport is unavailable on this local connection. Enter your bank details directly in the NSSAP browser window, then tap below.'
                  : 'Enter fictional demonstration bank details securely on your phone (never enter real bank credentials).',
              style: const TextStyle(color: _muted, fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (canEnterOnPhone)
                  ElevatedButton.icon(
                    onPressed: controller.isBusy
                        ? null
                        : () async {
                            final bankData = await showActionVaniBankDetailsDialog(
                              context,
                              isDemoMode: !isEncrypted && canEnterOnPhone,
                              initialValues: controller.bankPrefill,
                            );
                            if (bankData != null) {
                              await controller.submitBankDetails(bankData);
                            }
                          },
                    icon: const Icon(Icons.account_balance_outlined, size: 18),
                    label: const Text('Enter Bank Details'),
                  ),
                OutlinedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.checkManualBankCompletion(),
                  icon: const Icon(Icons.check_circle_outline, size: 18),
                  label: const Text('I Entered Bank Details'),
                ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'WAIT_FOR_MISSING_DOCUMENT' &&
        (controller.pendingDocumentSlot != null ||
            controller.documentChecklist.isNotEmpty)) {
      final checklist = controller.documentChecklist;
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              checklist.isNotEmpty
                  ? 'Section I: Document Checklist'
                  : 'Missing Document: ${controller.pendingDocumentLabel ?? controller.pendingDocumentSlot}',
              style: const TextStyle(
                color: _ink,
                fontSize: 14,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            if (checklist.isNotEmpty)
              ...checklist.map((item) {
                final sk = (item['slot_key'] ?? '').toString();
                final lbl = (item['label'] ?? sk).toString();
                final st = (item['status'] ?? 'missing').toString();
                final reason = (item['reason'] ?? '').toString();
                final accept = (item['accept'] ?? '.pdf,.jpg,.jpeg,.png').toString();
                final maxKb = (item['max_size_kb'] is int)
                    ? item['max_size_kb'] as int
                    : 2048;
                final isDone = st == 'uploaded_verified';
                final isFailed = st == 'failed';
                return Padding(
                  padding: const EdgeInsets.only(bottom: 8),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Icon(
                        isDone
                            ? Icons.check_circle_rounded
                            : (isFailed
                                ? Icons.error_outline_rounded
                                : Icons.upload_file_rounded),
                        size: 18,
                        color: isDone
                            ? const Color(0xFF2D7A46)
                            : (isFailed
                                ? const Color(0xFFB33A3A)
                                : _navy),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              lbl,
                              style: const TextStyle(
                                color: _ink,
                                fontSize: 13,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            Text(
                              isDone
                                  ? 'Uploaded & verified'
                                  : (reason.isNotEmpty
                                      ? reason
                                      : (st == 'ambiguous'
                                          ? 'Multiple matches — select document'
                                          : 'Missing')),
                              style: TextStyle(
                                color: isFailed
                                    ? const Color(0xFFB33A3A)
                                    : _muted,
                                fontSize: 11,
                              ),
                            ),
                          ],
                        ),
                      ),
                      if (!isDone && widget.documentOcrService != null)
                        TextButton(
                          onPressed: controller.isBusy || _isExtractingDocument
                              ? null
                              : () => _uploadDocumentForSlot(
                                    controller,
                                    slotKey: sk,
                                    accept: accept,
                                    maxSizeKb: maxKb,
                                  ),
                          child: Text(isFailed ? 'Retry' : 'Upload'),
                        ),
                    ],
                  ),
                );
              }),
            const SizedBox(height: 4),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (widget.documentOcrService != null &&
                    controller.pendingDocumentSlot != null)
                  ElevatedButton.icon(
                    onPressed: controller.isBusy || _isExtractingDocument
                        ? null
                        : () => _uploadDocumentForSlot(
                              controller,
                              slotKey: controller.pendingDocumentSlot!,
                            ),
                    icon: const Icon(Icons.upload_file_rounded, size: 18),
                    label: const Text('Upload Missing Document'),
                  ),
                OutlinedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.executeDocumentUploads(),
                  icon: const Icon(Icons.refresh_rounded, size: 18),
                  label: const Text('Retry Document Check'),
                ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'DOCUMENTS_READY') {
      return Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: ElevatedButton.icon(
          onPressed: controller.isBusy
              ? null
              : () => controller.fetchApplicationPreview(),
          icon: const Icon(Icons.preview_outlined),
          label: const Text('Open Application Preview'),
        ),
      );
    }

    if (wfState == 'WAIT_FOR_REVIEW_CONFIRMATION') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Application Preview & Review',
              style: TextStyle(
                color: _ink,
                fontSize: 15,
                fontWeight: FontWeight.w700,
              ),
            ),
            if (controller.previewMissingWarnings.isNotEmpty) ...[
              const SizedBox(height: 8),
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF6E6),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: const Color(0xFFE6C88A)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Missing or Unverified Information:',
                      style: TextStyle(
                        color: Color(0xFF7A5300),
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    ...controller.previewMissingWarnings.take(5).map(
                          (w) => Text(
                            '• $w',
                            style: const TextStyle(
                              color: Color(0xFF7A5300),
                              fontSize: 11,
                            ),
                          ),
                        ),
                  ],
                ),
              ),
            ],
            const SizedBox(height: 8),
            ...controller.previewBlocks.map((block) {
              final title = (block['title'] as String?) ?? 'Section';
              final rows = (block['rows'] as List?) ?? const [];
              return ExpansionTile(
                tilePadding: EdgeInsets.zero,
                childrenPadding: const EdgeInsets.only(bottom: 8),
                initiallyExpanded: true,
                title: Text(
                  title,
                  style: const TextStyle(
                    color: _navy,
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                children: rows
                    .whereType<Map>()
                    .map(
                      (r) => Padding(
                        padding: const EdgeInsets.symmetric(vertical: 2),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(
                              flex: 4,
                              child: Text(
                                '${r['label'] ?? ''}',
                                style: const TextStyle(
                                  color: _muted,
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(
                              flex: 5,
                              child: Text(
                                '${r['value'] ?? ''}',
                                style: const TextStyle(color: _ink, fontSize: 12),
                              ),
                            ),
                          ],
                        ),
                      ),
                    )
                    .toList(growable: false),
              );
            }),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                OutlinedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.readPreviewSummaryAloud(),
                  icon: const Icon(Icons.volume_up_rounded, size: 18),
                  label: const Text('Read Summary Aloud'),
                ),
                ElevatedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.confirmApplicationReview(
                          confirmed: true,
                        ),
                  icon: const Icon(Icons.verified_outlined, size: 18),
                  label: const Text('Confirm & Proceed to CAPTCHA'),
                ),
                OutlinedButton(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.confirmApplicationReview(
                          confirmed: false,
                        ),
                  child: const Text('Pause Review'),
                ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'WAIT_FOR_MANUAL_CAPTCHA') {
      return Padding(
        padding: const EdgeInsets.only(bottom: 10),
        child: ElevatedButton.icon(
          onPressed: controller.isBusy
              ? null
              : () async {
                  await showActionVaniCaptchaDialog(
                    context,
                    controller: controller,
                  );
                },
          icon: const Icon(Icons.security_rounded),
          label: const Text('Complete CAPTCHA Verification'),
        ),
      );
    }

    if (wfState == 'READY_FOR_FINAL_DECLARATION') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _border),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Applicant Declaration (NSSAP Demonstration)',
              style: TextStyle(
                color: _ink,
                fontSize: 15,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              controller.declarationText ??
                  'I hereby declare that all details entered in this demonstration scholarship application are true.',
              style: const TextStyle(color: _muted, fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                ElevatedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.acceptFinalDeclaration(accepted: true),
                  icon: const Icon(Icons.check_box_outlined, size: 18),
                  label: const Text('Accept Declaration'),
                ),
                OutlinedButton(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.fetchApplicationPreview(),
                  child: const Text('Return to Preview'),
                ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'WAIT_FOR_FINAL_SUBMISSION_CONSENT') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: Colors.white,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: _navy),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Final Submission Confirmation',
              style: TextStyle(
                color: _ink,
                fontSize: 15,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            const Text(
              'Your application is ready on the NSSAP demonstration portal. Are you sure you want to submit it?',
              style: TextStyle(color: _muted, fontSize: 13, height: 1.4),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                ElevatedButton.icon(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.executeFinalSubmission(confirmed: true),
                  icon: const Icon(Icons.send_rounded, size: 18),
                  label: const Text('Submit Application'),
                ),
                OutlinedButton(
                  onPressed: controller.isBusy
                      ? null
                      : () => controller.fetchApplicationPreview(),
                  child: const Text('Review Again'),
                ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'SUBMISSION_SUCCESS') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: const Color(0xFFEAF5EE),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: const Color(0xFF9AC9AA)),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text(
              'Application Successfully Submitted',
              style: TextStyle(
                color: _ink,
                fontSize: 15,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              'Scheme: ${controller.submittedScholarshipName ?? 'NSSAP Scholarship Application'}',
              style: const TextStyle(color: _ink, fontSize: 13),
            ),
            Text(
              'Reference Number: ${controller.submittedReferenceNumber ?? 'Recorded'}',
              style: const TextStyle(
                color: _ink,
                fontSize: 13,
                fontWeight: FontWeight.w700,
              ),
            ),
            if (controller.submittedAt != null &&
                controller.submittedAt!.isNotEmpty)
              Text(
                'Submitted: ${controller.submittedAt}',
                style: const TextStyle(color: _muted, fontSize: 12),
              ),
            Text(
              'Status: ${controller.submittedPortalStatus ?? 'Submitted'}',
              style: const TextStyle(color: Color(0xFF2D7A46), fontSize: 12, fontWeight: FontWeight.w600),
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (widget.onReceipts != null)
                  ElevatedButton.icon(
                    onPressed: widget.onReceipts,
                    icon: const Icon(Icons.receipt_long_outlined, size: 18),
                    label: const Text('View Acknowledgement'),
                  ),
                if (!controller.acknowledgementAvailable)
                  OutlinedButton.icon(
                    onPressed: controller.isBusy
                        ? null
                        : () => controller.retryAcknowledgementDownload(),
                    icon: const Icon(Icons.download_rounded, size: 18),
                    label: const Text('Download Receipt'),
                  ),
              ],
            ),
          ],
        ),
      );
    }

    if (wfState == 'SUBMISSION_OUTCOME_UNKNOWN') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: const Color(0xFFFFF8E6),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: const Color(0xFFE0B45B)),
        ),
        child: const Text(
          'Submission outcome could not be confirmed. Duplicate submission is blocked until status is verified.',
          style: TextStyle(
            color: _ink,
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
      );
    }

    if (wfState == 'READY_FOR_FINAL_SUBMISSION') {
      return Container(
        margin: const EdgeInsets.only(bottom: 10),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: const Color(0xFFEAF5EE),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: const Color(0xFF9AC9AA)),
        ),
        child: const Text(
          'Application verified and ready for explicit final declaration and submission.',
          style: TextStyle(
            color: _ink,
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
      );
    }

    return const SizedBox.shrink();
  }

  Widget _buildLiveConnectionBanner(WorkflowController controller) {
    final sessionState = widget.backendSessionService?.state;
    final bool isConnected = sessionState == SessionConnectionState.connected;
    final bool isConnecting =
        sessionState == SessionConnectionState.connecting;
    final Color dotColor = isConnected
        ? const Color(0xFF1F8A5B)
        : (isConnecting ? const Color(0xFFD9822B) : const Color(0xFFD94B3D));
    final l10n = AppStrings.of(context);
    final String statusText = isConnected
        ? l10n.connected
        : (isConnecting ? l10n.connecting : l10n.disconnected);
    final section = controller.currentSectionTitle;

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 2, 20, 2),
      child: Row(
        children: [
          Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(
              color: dotColor,
              shape: BoxShape.circle,
            ),
          ),
          const SizedBox(width: 6),
          Text(
            statusText,
            style: const TextStyle(
              color: _muted,
              fontSize: 12,
              fontWeight: FontWeight.w600,
            ),
          ),
          if (section != null && section.isNotEmpty) ...[
            const Text(' · ', style: TextStyle(color: _muted, fontSize: 12)),
            Expanded(
              child: Text(
                section,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  color: _navy,
                  fontSize: 12,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
        ],
      ),
    );
  }

  Widget _sectionTitle(String text, IconData icon) {
    return Row(
      children: [
        Icon(icon, color: _navy, size: 21),
        const SizedBox(width: 9),
        Text(
          text,
          style: const TextStyle(
            color: _ink,
            fontSize: 18,
            fontWeight: FontWeight.w700,
          ),
        ),
      ],
    );
  }
}

class _ShortcutTile extends StatelessWidget {
  const _ShortcutTile({
    required this.icon,
    required this.label,
    required this.onTap,
  });

  final IconData icon;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Container(
          constraints: const BoxConstraints(minHeight: 112),
          padding: const EdgeInsets.symmetric(vertical: 16, horizontal: 5),
          decoration: BoxDecoration(
            border: Border.all(color: const Color(0xFFD8DEE3)),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 29, color: const Color(0xFF34495E)),
              const SizedBox(height: 10),
              Text(
                label,
                textAlign: TextAlign.center,
                style: const TextStyle(
                  color: Color(0xFF1F2A37),
                  fontSize: 13,
                  fontWeight: FontWeight.w600,
                  height: 1.2,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ServiceCategoryTile extends StatelessWidget {
  const _ServiceCategoryTile({
    required this.icon,
    required this.title,
    required this.subtitle,
  });

  final IconData icon;
  final String title;
  final String subtitle;

  @override
  Widget build(BuildContext context) {
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: () {
          ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(
              content: Text(
                '$title category will open when navigation is connected.',
              ),
            ),
          );
        },
        child: Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            border: Border.all(color: const Color(0xFFD8DEE3)),
            borderRadius: BorderRadius.circular(18),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 24, color: const Color(0xFF34495E)),
              const SizedBox(height: 8),
              Text(
                title,
                style: const TextStyle(
                  color: Color(0xFF1F2A37),
                  fontSize: 14,
                  fontWeight: FontWeight.w700,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
              const SizedBox(height: 2),
              Text(
                subtitle,
                style: const TextStyle(color: Color(0xFF5F6B7A), fontSize: 11),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _EmptyPanel extends StatelessWidget {
  const _EmptyPanel({required this.icon, required this.text});

  final IconData icon;
  final String text;

  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(22),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: const Color(0xFFD8DEE3)),
      ),
      child: Column(
        children: [
          Icon(icon, color: const Color(0xFF66869A), size: 30),
          const SizedBox(height: 9),
          Text(
            text,
            textAlign: TextAlign.center,
            style: const TextStyle(color: Color(0xFF5F6B7A), fontSize: 14),
          ),
        ],
      ),
    );
  }
}

class _OcrReviewDialog extends StatefulWidget {
  const _OcrReviewDialog({
    required this.documentLabel,
    required this.result,
  });

  final String documentLabel;
  final OcrExtractionResult result;

  @override
  State<_OcrReviewDialog> createState() => _OcrReviewDialogState();
}

class _OcrReviewDialogState extends State<_OcrReviewDialog> {
  late final Map<String, TextEditingController> _controllers = {
    for (final entry in widget.result.fields.entries)
      entry.key: TextEditingController(text: entry.value.value),
  };

  @override
  void dispose() {
    for (final c in _controllers.values) {
      c.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: Text('Review ${widget.documentLabel}'),
      content: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (widget.result.manualReviewRequired)
              const Text(
                'Verify or edit every extracted value before applying it to your application.',
                style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
              ),
            const SizedBox(height: 10),
            ...widget.result.fields.entries.map((entry) {
              final conf = entry.value.confidence;
              return Padding(
                padding: const EdgeInsets.only(bottom: 10),
                child: TextField(
                  controller: _controllers[entry.key],
                  decoration: InputDecoration(
                    labelText: conf != null
                        ? '${entry.key} (${(conf * 100).round()}%)'
                        : entry.key,
                    border: const OutlineInputBorder(),
                    isDense: true,
                  ),
                ),
              );
            }),
          ],
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Reject'),
        ),
        ElevatedButton(
          onPressed: () {
            final approved = <String, dynamic>{};
            _controllers.forEach((key, controller) {
              final v = controller.text.trim();
              if (v.isNotEmpty) {
                approved[key] = v;
              }
            });
            Navigator.pop(context, approved);
          },
          child: const Text('Approve & Apply'),
        ),
      ],
    );
  }
}

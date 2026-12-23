import 'package:flutter/material.dart';

import '../state/application_draft.dart';
import 'application_review_screen.dart';
import 'application_journey_screen.dart';
import 'auth_screen.dart';
import 'document_profile_screen.dart';
import 'home_screen.dart';
import 'receipts_screen.dart';
import 'application_status_screen.dart';
import 'profile_screen.dart';
import '../../l10n/app_strings.dart';
import '../../main.dart';
import '../../services/media_services.dart';
import '../../services/security/credential_vault.dart';
import '../../services/session_service.dart';
import '../../services/workflow_controller.dart';

class MainNavigationScreen extends StatefulWidget {
  const MainNavigationScreen({
    super.key,
    this.sessionService,
    this.authToken,
    this.userName,
    this.userEmail,
    this.authProfileService,
  });

  final SessionService? sessionService;
  final String? authToken;
  final String? userName;
  final String? userEmail;
  final AuthProfileService? authProfileService;

  @override
  State<MainNavigationScreen> createState() => _MainNavigationScreenState();
}

class _MainNavigationScreenState extends State<MainNavigationScreen> {
  int _selectedIndex = 0;
  SessionService? _ownedFallbackService;
  late final SessionService _sessionService = _resolveSessionService();
  final TtsService _ttsService = TtsService();
  final VoiceInputService _voiceInputService = VoiceInputService();
  final DocumentOcrService _documentOcrService = DocumentOcrService();
  late final WorkflowController _workflowController = WorkflowController(
    sessionService: _sessionService,
    ttsService: _ttsService,
  )..setAuthToken(widget.authToken);

  SessionService _resolveSessionService() {
    if (widget.sessionService != null) {
      return widget.sessionService!;
    }
    final appScoped = ActionVaniSessionScope.maybeOf(context);
    if (appScoped != null) {
      return appScoped;
    }
    return _ownedFallbackService = SessionService();
  }

  late final List<Widget> _screens = [
    ActionVaniHomeScreen(
      demoMode: false,
      backendSessionService: _sessionService,
      workflowController: _workflowController,
      ttsService: _ttsService,
      voiceInputService: _voiceInputService,
      documentOcrService: _documentOcrService,

      onReceipts: () {
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (context) => ReceiptsScreen(
              workflowController: _workflowController,
              authToken: widget.authToken,
              authProfileService: widget.authProfileService,
            ),
          ),
        );
      },

      onNewApplication: _openNewApplication,

      onApplicationJourney: () {
        if (widget.authToken != null && widget.authToken!.isNotEmpty) {
          Navigator.push(
            context,
            MaterialPageRoute(
              builder: (context) => DocumentProfileScreen(
                authToken: widget.authToken!,
                authProfileService: widget.authProfileService,
                documentOcrService: _documentOcrService,
              ),
            ),
          );
          return;
        }
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (context) => const ApplicationJourneyScreen(),
          ),
        );
      },
    ),

    if (widget.authToken != null && widget.authToken!.isNotEmpty)
      DocumentProfileScreen(
        authToken: widget.authToken!,
        authProfileService: widget.authProfileService,
        documentOcrService: _documentOcrService,
        onStartScholarshipWorkflow: () {
          setState(() {
            _selectedIndex = 0;
          });
        },
      )
    else
      ReceiptsScreen(
        workflowController: _workflowController,
        authToken: widget.authToken,
        authProfileService: widget.authProfileService,
      ),

    ApplicationStatusScreen(
      workflowController: _workflowController,
      authToken: widget.authToken,
      authProfileService: widget.authProfileService,
    ),

    ProfileScreen(
      userName: widget.userName ?? 'Demo User',
      email: widget.userEmail ?? 'demo@actionvani.app',
      authToken: widget.authToken,
      authProfileService: widget.authProfileService,
      biometricService: ActionVaniSessionScope.maybeBiometricServiceOf(context),
      credentialVault: ActionVaniSessionScope.maybeCredentialVaultOf(context),
      onLogout: _logout,
    ),
  ];

  // Resume the existing draft or intentionally start a new one.
  void _openNewApplication() async {
    final draft = ApplicationDraft.instance;

    if (_workflowController.draftFields.isNotEmpty ||
        _workflowController.fillResults.isNotEmpty ||
        _workflowController.extractedFields.isNotEmpty) {
      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (context) => ApplicationReviewScreen(
            workflowController: _workflowController,
          ),
        ),
      );
      return;
    }

    if (!draft.hasActiveDraft) {
      draft.hasActiveDraft = true;

      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (context) => ApplicationReviewScreen(
            workflowController: _workflowController,
          ),
        ),
      );

      return;
    }

    final choice = await showDialog<String>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Existing Draft Found'),
        content: const Text(
          'You have an application draft in progress. '
          'Would you like to resume it or start a new application?',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(dialogContext, 'cancel'),
            child: const Text('Cancel'),
          ),
          OutlinedButton(
            onPressed: () => Navigator.pop(dialogContext, 'resume'),
            child: const Text('Resume Draft'),
          ),
          ElevatedButton(
            onPressed: () => Navigator.pop(dialogContext, 'new'),
            style: ElevatedButton.styleFrom(
              backgroundColor: const Color(0xFF34495E),
              foregroundColor: Colors.white,
            ),
            child: const Text('Start New'),
          ),
        ],
      ),
    );

    if (!mounted || choice == null || choice == 'cancel') {
      return;
    }

    if (choice == 'new') {
      draft.startNewDraft();
    }

    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => ApplicationReviewScreen(
          workflowController: _workflowController,
        ),
      ),
    );
  }

  // Logout: revoke backend token, clear local session token, disconnect active
  // backend WebSocket session, and return to genuine LoginScreen.
  Future<void> _logout() async {
    final vault = ActionVaniSessionScope.maybeCredentialVaultOf(context);
    final bio = ActionVaniSessionScope.maybeBiometricServiceOf(context);
    final token = widget.authToken;
    final authService = widget.authProfileService;
    if (token != null && token.trim().isNotEmpty && authService != null) {
      try {
        await authService.logout(authToken: token);
      } catch (_) {
        // Proceed with local logout even if backend is unreachable.
      }
    }
    if (vault != null) {
      try {
        await vault.deleteCredential(key: kAuthTokenVaultKey);
        await vault.deleteCredential(key: 'actionvani.local_user_email');
      } catch (_) {}
    }
    try {
      await _sessionService.disconnect();
    } catch (_) {
      // Allow local logout navigation even if socket teardown fails.
    }
    if (!mounted) return;
    Navigator.pushAndRemoveUntil(
      context,
      MaterialPageRoute(
        builder: (context) => LoginScreen(
          authProfileService: authService ?? AuthProfileService(),
          credentialVault: vault,
          biometricService: bio,
        ),
      ),
      (route) => false,
    );
  }

  @override
  void dispose() {
    _ttsService.dispose();
    _workflowController.dispose();
    _ownedFallbackService?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: IndexedStack(index: _selectedIndex, children: _screens),

      bottomNavigationBar: NavigationBar(
        selectedIndex: _selectedIndex,
        onDestinationSelected: (index) {
          setState(() {
            _selectedIndex = index;
          });
        },
        backgroundColor: Colors.white,
        indicatorColor: const Color(0xFFA9C1CC),
        destinations: [
          NavigationDestination(
            icon: const Icon(Icons.chat_bubble_outline_rounded),
            selectedIcon: const Icon(Icons.chat_bubble_rounded),
            label: AppStrings.of(context).navChat,
          ),
          NavigationDestination(
            icon: const Icon(Icons.folder_outlined),
            selectedIcon: const Icon(Icons.folder_rounded),
            label: AppStrings.of(context).navDocuments,
          ),
          NavigationDestination(
            icon: const Icon(Icons.track_changes_outlined),
            selectedIcon: const Icon(Icons.track_changes_rounded),
            label: AppStrings.of(context).navActivity,
          ),
          NavigationDestination(
            icon: const Icon(Icons.person_outline_rounded),
            selectedIcon: const Icon(Icons.person_rounded),
            label: AppStrings.of(context).navProfile,
          ),
        ],
      ),
    );
  }
}

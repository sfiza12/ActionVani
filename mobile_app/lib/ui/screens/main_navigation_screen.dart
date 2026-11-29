import '../../config/app_config.dart';
import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../services/session/session_service.dart';
import '../../services/websocket/websocket_client.dart';

import 'application_review_screen.dart';
import 'home_screen.dart';
import 'receipts_screen.dart';
import 'application_status_screen.dart';

class MainNavigationScreen extends StatefulWidget {
  const MainNavigationScreen({super.key});

  @override
  State<MainNavigationScreen> createState() =>
      _MainNavigationScreenState();
}

class _MainNavigationScreenState
    extends State<MainNavigationScreen> {
  int _selectedIndex = 0;

  late final WebSocketClient _webSocketClient;
  late final SessionService _sessionService;

  late final List<Widget> _screens = [
    ActionVaniHomeScreen(
      demoMode: true,
      onReceipts: () {
        setState(() {
          _selectedIndex = 1;
        });
      },
      onNewApplication: () {
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (context) =>
                const ApplicationReviewScreen(),
          ),
        );
      },
    ),
    ReceiptsScreen(
      receipts: demoReceipts,
    ),
    const ApplicationStatusScreen(),
  ];

  @override
  void initState() {
    super.initState();

    _webSocketClient = WebSocketClient(
      serverUrl: AppConfig.websocketUrl,
    );

    _sessionService = SessionService(
      webSocketClient: _webSocketClient,
    );

    _startBackendSession();
  }

  Future<void> _startBackendSession() async {
    try {
      final sessionId =
          await _sessionService.startSession();

      debugPrint(
        'ActionVani WebSocket connected successfully.',
      );
      debugPrint('Session ID: $sessionId');
    } catch (error) {
      debugPrint(
        'ActionVani WebSocket connection failed: $error',
      );
    }
  }

  @override
  void dispose() {
    unawaited(_sessionService.dispose());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: IndexedStack(
        index: _selectedIndex,
        children: _screens,
      ),
      bottomNavigationBar: NavigationBar(
        selectedIndex: _selectedIndex,
        onDestinationSelected: (index) {
          setState(() {
            _selectedIndex = index;
          });
        },
        backgroundColor: Colors.white,
        indicatorColor: const Color(0xFFA9C1CC),
        destinations: const [
          NavigationDestination(
            icon: Icon(Icons.mic_none_rounded),
            selectedIcon: Icon(Icons.mic_rounded),
            label: 'Home',
          ),
          NavigationDestination(
            icon: Icon(Icons.receipt_long_outlined),
            selectedIcon: Icon(Icons.receipt_long_rounded),
            label: 'Receipts',
          ),
          NavigationDestination(
            icon: Icon(Icons.track_changes_outlined),
            selectedIcon: Icon(Icons.track_changes_rounded),
            label: 'Status',
          ),
        ],
      ),
    );
  }
}

import 'package:flutter/material.dart';

import '../state/application_draft.dart';
import 'application_review_screen.dart';
import 'application_journey_screen.dart';
import 'auth_screen.dart';
import 'home_screen.dart';
import 'receipts_screen.dart';
import 'application_status_screen.dart';
import 'profile_screen.dart';

class MainNavigationScreen extends StatefulWidget {
  const MainNavigationScreen({super.key});

  @override
  State<MainNavigationScreen> createState() =>
      _MainNavigationScreenState();
}

class _MainNavigationScreenState
    extends State<MainNavigationScreen> {
  int _selectedIndex = 0;

  late final List<Widget> _screens = [
    ActionVaniHomeScreen(
      demoMode: true,

      onReceipts: () {
        setState(() {
          _selectedIndex = 1;
        });
      },

      onNewApplication: _openNewApplication,

      onApplicationJourney: () {
        Navigator.push(
          context,
          MaterialPageRoute(
            builder: (context) =>
            const ApplicationJourneyScreen(),
          ),
        );
      },
    ),

    ReceiptsScreen(
      receipts: demoReceipts,
    ),

    const ApplicationStatusScreen(),

    ProfileScreen(
      userName: 'Demo User',
      email: 'demo@actionvani.app',
      onLogout: _logout,
    ),
  ];

  // Resume the existing draft or intentionally start a new one.
  void _openNewApplication() async {
    final draft = ApplicationDraft.instance;

    if (!draft.hasActiveDraft) {
      draft.hasActiveDraft = true;

      Navigator.push(
        context,
        MaterialPageRoute(
          builder: (context) =>
          const ApplicationReviewScreen(),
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
            onPressed: () =>
                Navigator.pop(dialogContext, 'cancel'),
            child: const Text('Cancel'),
          ),
          OutlinedButton(
            onPressed: () =>
                Navigator.pop(dialogContext, 'resume'),
            child: const Text('Resume Draft'),
          ),
          ElevatedButton(
            onPressed: () =>
                Navigator.pop(dialogContext, 'new'),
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
        builder: (context) =>
        const ApplicationReviewScreen(),
      ),
    );
  }

  // Logout and clear the navigation history.
  void _logout() {
    Navigator.pushAndRemoveUntil(
      context,
      MaterialPageRoute(
        builder: (context) => const LoginScreen(),
      ),
          (route) => false,
    );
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
          NavigationDestination(
            icon: Icon(Icons.person_outline_rounded),
            selectedIcon: Icon(Icons.person_rounded),
            label: 'Profile',
          ),
        ],
      ),
    );
  }
}
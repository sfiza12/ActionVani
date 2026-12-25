import 'dart:convert';
import 'dart:io';

import 'package:drift/native.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mobile_app/database/app_database.dart';
import 'package:mobile_app/database/session_dao.dart';
import 'package:mobile_app/main.dart';
import 'package:mobile_app/services/session_service.dart';
import 'package:mobile_app/ui/screens/main_navigation_screen.dart';

class _TrackingDatabase extends AppDatabase {
  _TrackingDatabase(this.events) : super(NativeDatabase.memory());

  final List<String> events;
  bool isClosed = false;

  @override
  Future<void> close() async {
    isClosed = true;
    events.add('database.close');
  }

  Future<void> realClose() => super.close();
}

void main() {
  testWidgets(
    'ActionVaniApp initializes database once, reuses service across rebuilds, and disposes service before database',
    (tester) async {
      final events = <String>[];
      var factoryCalls = 0;
      _TrackingDatabase? db;

      await tester.pumpWidget(
        ActionVaniApp(
          databaseFactory: () {
            factoryCalls++;
            events.add('database.create');
            return db = _TrackingDatabase(events);
          },
        ),
      );

      final scope1 = tester.widget<ActionVaniSessionScope>(
        find.byType(ActionVaniSessionScope),
      );
      final service1 = scope1.sessionService;
      expect(factoryCalls, 1);
      expect(db, isNotNull);
      expect(db!.isClosed, isFalse);

      // Trigger a widget rebuild of ActionVaniApp; database and service must be reused.
      await tester.pumpWidget(
        ActionVaniApp(
          databaseFactory: () {
            factoryCalls++;
            events.add('database.create');
            return db = _TrackingDatabase(events);
          },
        ),
      );

      final scope2 = tester.widget<ActionVaniSessionScope>(
        find.byType(ActionVaniSessionScope),
      );
      final service2 = scope2.sessionService;
      expect(factoryCalls, 1);
      expect(identical(service1, service2), isTrue);

      service1.messages.listen(
        (_) {},
        onDone: () => events.add('sessionService.dispose'),
      );

      // Unmount ActionVaniApp.
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      await tester.runAsync(() => db!.realClose());

      expect(db!.isClosed, isTrue);
      expect(events, [
        'database.create',
        'sessionService.dispose',
        'database.close',
      ]);
    },
  );

  testWidgets(
    'MainNavigationScreen reuses app-scoped SessionService without disposing it on unmount',
    (tester) async {
      final events = <String>[];
      final db = _TrackingDatabase(events);
      final appService = SessionService(sessionDao: SessionDao(db));
      final showNav = ValueNotifier<bool>(true);

      var serviceClosed = false;
      appService.messages.listen(
        (_) {},
        onDone: () => serviceClosed = true,
      );

      await tester.pumpWidget(
        ActionVaniSessionScope(
          sessionServiceResolver: () => appService,
          child: MaterialApp(
            home: ValueListenableBuilder<bool>(
              valueListenable: showNav,
              builder: (_, visible, _) => visible
                  ? const MainNavigationScreen()
                  : const SizedBox.shrink(),
            ),
          ),
        ),
      );

      showNav.value = false;
      await tester.pump();

      expect(serviceClosed, isFalse);
      expect(db.isClosed, isFalse);

      appService.dispose();
      await tester.runAsync(() => db.realClose());
      showNav.dispose();
    },
  );

  test(
    'SessionDao injected from AppDatabase persists server-issued session across handshake and disconnect',
    () async {
      final db = AppDatabase(NativeDatabase.memory());
      final dao = SessionDao(db);
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      final sub = server.listen((request) async {
        final socket = await WebSocketTransformer.upgrade(request);
        socket.listen((raw) {
          final msg = jsonDecode(raw as String) as Map<String, dynamic>;
          if (msg['event'] == 'session.start') {
            socket.add(
              jsonEncode({
                'event': 'session.ready',
                'session_id': 'stage5a-server-session',
                'request_id': msg['request_id'],
                'data': {'status': 'active', 'revision': 0},
              }),
            );
          }
        });
      });

      final service = SessionService(
        websocketUrl: 'ws://127.0.0.1:${server.port}/ws/session',
        sessionDao: dao,
      );

      try {
        await service.connect();
        await Future<void>.delayed(const Duration(milliseconds: 50));

        final active = await dao.getSessionById('stage5a-server-session');
        expect(active, isNotNull);
        expect(active!.status, 'active');

        await service.disconnect();
        final disconnected = await dao.getSessionById('stage5a-server-session');
        expect(disconnected, isNotNull);
        expect(disconnected!.status, 'disconnected');
      } finally {
        service.dispose();
        await db.close();
        await sub.cancel();
        await server.close(force: true);
      }
    },
  );
}
